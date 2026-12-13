
from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import DateTime, create_engine, event
from sqlalchemy.engine import Dialect, make_url
from sqlalchemy.orm import (
    DeclarativeBase,
    Session,
    sessionmaker,
)
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

from app.config import PROJECT_ROOT, settings


# ============================================================
# Fechas UTC compatibles con SQLite y PostgreSQL
# ============================================================

class UTCDateTime(TypeDecorator):
    """
    Conserva la semantica UTC en todos los motores.

    SQLite no conserva de forma nativa la informacion
    de zona horaria de DateTime(timezone=True).

    Este tipo almacena las fechas normalizadas a UTC
    y devuelve siempre objetos datetime conscientes
    de su zona horaria.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self,
        value: datetime | None,
        dialect: Dialect,
    ) -> datetime | None:

        if value is None:
            return None

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(
                "Lacre: las fechas deben incluir "
                "informacion de zona horaria."
            )

        utc_value = value.astimezone(timezone.utc)

        if dialect.name == "sqlite":
            return utc_value.replace(tzinfo=None)

        return utc_value

    def process_result_value(
        self,
        value: datetime | None,
        dialect: Dialect,
    ) -> datetime | None:

        if value is None:
            return None

        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)

        return value.astimezone(timezone.utc)


# ============================================================
# Normalizacion de la conexion
# ============================================================

database_url = make_url(settings.DATABASE_URL)

# Utilizar psycopg 3 para PostgreSQL cuando no se
# especifique explicitamente otro controlador.
if database_url.drivername in {
    "postgresql",
    "postgres",
}:
    database_url = database_url.set(
        drivername="postgresql+psycopg"
    )

is_sqlite = database_url.get_backend_name() == "sqlite"

engine_options: dict[str, Any] = {
    "echo": False,
    "hide_parameters": True,
    "pool_pre_ping": True,
}


# ============================================================
# Configuracion especifica de SQLite
# ============================================================

if is_sqlite:
    engine_options["connect_args"] = {
        "check_same_thread": False,
        "timeout": 5.0,
    }

    database_name = database_url.database

    if database_name in {None, "", ":memory:"}:
        engine_options["poolclass"] = StaticPool

    else:
        # Evitar que la ubicacion de la base de datos dependa
        # del directorio de trabajo del proceso.
        database_path = Path(database_name)

        if not database_path.is_absolute():
            database_path = (
                PROJECT_ROOT / database_path
            ).resolve()

        database_url = database_url.set(
            database=str(database_path)
        )


engine = create_engine(
    database_url,
    **engine_options,
)


# ============================================================
# Politicas de conexion SQLite
# ============================================================

def _configure_sqlite_connection(
    dbapi_connection: Any,
    connection_record: Any,
) -> None:
    """
    Configura cada conexion SQLite.

    WAL mejora la convivencia entre lectores y escritores.
    busy_timeout reduce fallos por contencion temporal.
    foreign_keys garantiza integridad referencial.
    """

    cursor = dbapi_connection.cursor()

    try:
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")

    finally:
        cursor.close()


if is_sqlite:
    event.listen(
        engine,
        "connect",
        _configure_sqlite_connection,
    )


# ============================================================
# Base declarativa SQLAlchemy 2.0
# ============================================================

class Base(DeclarativeBase):
    """Base declarativa de los modelos de Lacre."""

    pass


# ============================================================
# Fabrica de sesiones
# ============================================================

SessionLocal = sessionmaker(
    bind=engine,
    class_=Session,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


# ============================================================
# Dependencia FastAPI
# ============================================================

def get_db() -> Generator[Session, None, None]:
    """
    Proporciona una sesion independiente por solicitud.

    Las operaciones de negocio deben confirmar sus
    transacciones explicitamente mediante commit().

    Ante cualquier excepcion se revierte la transaccion.
    """

    db = SessionLocal()

    try:
        yield db

    except BaseException:
        db.rollback()
        raise

    finally:
        db.close()


# ============================================================
# Inicializacion del esquema
# ============================================================

def init_db() -> None:
    """
    Registra todos los modelos y crea las tablas faltantes.

    Esta funcion es adecuada para la inicializacion del MVP.
    Las modificaciones posteriores del esquema requeriran
    migraciones de base de datos.
    """

    from app import models

    Base.metadata.create_all(bind=engine)
