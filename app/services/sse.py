
from __future__ import annotations

import asyncio
import json
import re
import threading
from collections.abc import AsyncIterator
from typing import Any


MAX_QUEUE_SIZE = 32
MAX_EVENT_BYTES = 16 * 1024
MAX_SUBSCRIBERS_PER_DEAL = 32
MAX_TOTAL_SUBSCRIBERS = 1024

EVENT_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class DealEventBus:
    def __init__(self) -> None:
        self._subscribers: dict[
            str, set[asyncio.Queue[str]]
        ] = {}

        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.RLock()
        self._subscriber_count = 0

    def set_loop(
        self,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        target = loop if loop is not None else asyncio.get_running_loop()

        if target.is_closed():
            raise RuntimeError(
                "Lacre: event loop no disponible."
            )

        with self._lock:
            if (
                self._loop is not None
                and self._loop is not target
                and self._subscribers
            ):
                raise RuntimeError(
                    "Lacre: existen suscripciones en otro event loop."
                )

            self._loop = target

    def subscribe(self, deal_id: str) -> asyncio.Queue[str]:
        if not isinstance(deal_id, str) or not 1 <= len(deal_id) <= 32:
            raise ValueError(
                "Lacre: identificador de trato invalido."
            )

        loop = asyncio.get_running_loop()

        with self._lock:
            self.set_loop(loop)

            subscribers = self._subscribers.get(deal_id)

            if (
                subscribers is not None
                and len(subscribers) >= MAX_SUBSCRIBERS_PER_DEAL
            ):
                raise RuntimeError(
                    "Lacre: limite de conexiones para este trato."
                )

            if self._subscriber_count >= MAX_TOTAL_SUBSCRIBERS:
                raise RuntimeError(
                    "Lacre: limite de conexiones en tiempo real."
                )

            queue: asyncio.Queue[str] = asyncio.Queue(
                maxsize=MAX_QUEUE_SIZE
            )

            self._subscribers.setdefault(deal_id, set()).add(queue)
            self._subscriber_count += 1

            return queue

    def unsubscribe(
        self,
        deal_id: str,
        queue: asyncio.Queue[str],
    ) -> None:
        with self._lock:
            subscribers = self._subscribers.get(deal_id)

            if not subscribers or queue not in subscribers:
                return

            subscribers.remove(queue)
            self._subscriber_count -= 1

            if not subscribers:
                self._subscribers.pop(deal_id, None)

    @staticmethod
    def _format_event(
        event: str,
        data: dict[str, Any],
    ) -> str:
        if not isinstance(event, str) or not EVENT_NAME_PATTERN.fullmatch(
            event
        ):
            raise ValueError(
                "Lacre: nombre de evento invalido."
            )

        if not isinstance(data, dict):
            raise ValueError(
                "Lacre: datos de evento invalidos."
            )

        try:
            payload = json.dumps(
                data,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )

            message = f"event: {event}\ndata: {payload}\n\n"

            if len(message.encode("utf-8")) > MAX_EVENT_BYTES:
                raise ValueError

            return message

        except (TypeError, ValueError, RecursionError):
            raise ValueError(
                "Lacre: evento no serializable o demasiado grande."
            ) from None

    def _publish_on_loop(
        self,
        deal_id: str,
        message: str,
    ) -> None:
        with self._lock:
            queues = tuple(self._subscribers.get(deal_id, ()))

            for queue in queues:
                if queue.full():
                    # Descartar notificaciones antiguas.
                    # La BD sigue siendo la fuente de verdad.
                    while not queue.empty():
                        try:
                            queue.get_nowait()
                            queue.task_done()
                        except asyncio.QueueEmpty:
                            break

                    queue.put_nowait(
                        'event: resync\ndata: {"refresh":true}\n\n'
                    )

                queue.put_nowait(message)

    def publish(
        self,
        deal_id: str,
        event: str,
        data: dict[str, Any],
    ) -> None:
        message = self._format_event(event, data)

        with self._lock:
            loop = self._loop

            if (
                loop is None
                or loop.is_closed()
                or not loop.is_running()
                or not self._subscribers.get(deal_id)
            ):
                return

        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        if current_loop is loop:
            self._publish_on_loop(deal_id, message)
            return

        try:
            loop.call_soon_threadsafe(
                self._publish_on_loop,
                deal_id,
                message,
            )
        except RuntimeError:
            # El servidor puede estar cerrando su event loop.
            return

    async def event_stream(
        self,
        deal_id: str,
        heartbeat_seconds: int = 15,
    ) -> AsyncIterator[str]:
        if not 1 <= heartbeat_seconds <= 300:
            raise ValueError(
                "Lacre: intervalo de heartbeat invalido."
            )

        queue = self.subscribe(deal_id)

        try:
            yield ": connected\nretry: 3000\n\n"

            while True:
                try:
                    message = await asyncio.wait_for(
                        queue.get(),
                        timeout=heartbeat_seconds,
                    )

                    queue.task_done()
                    yield message

                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"

        finally:
            self.unsubscribe(deal_id, queue)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return self._subscriber_count


deal_event_bus = DealEventBus()
