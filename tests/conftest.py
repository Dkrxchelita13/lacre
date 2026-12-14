from __future__ import annotations

import importlib
import io
import secrets
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image, PngImagePlugin


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def isolated_app(tmp_path, monkeypatch):
    # Evitar reutilizar configuraciones o conexiones reales.
    if any(
        name == "app" or name.startswith("app.")
        for name in sys.modules
    ):
        pytest.fail(
            "Lacre: app fue importada antes de configurar "
            "el entorno aislado."
        )

    root = tmp_path / "lacre"
    root.mkdir()

    shutil.copytree(
        PROJECT_ROOT / "app",
        root / "app",
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            ".env",
        ),
    )

    vault = root / "storage" / "vault"
    previews = root / "storage" / "previews"

    vault.mkdir(parents=True)
    previews.mkdir(parents=True)

    database_path = root / "test.db"

    environment = {
        "ENV": "development",
        "APP_BASE_URL": "http://testserver",
        "DATABASE_URL": (
            f"sqlite:///{database_path.as_posix()}"
        ),
        "ALLOW_LOCAL_SIMULATOR": "true",
        "LACRE_RATE_LIMIT_ENABLED": "0",
        "VAULT_MASTER_KEY": secrets.token_hex(32),
        "SIGNING_SECRET_KEY": secrets.token_urlsafe(48),
        "PEY_API_KEY": "",
        "PEY_WEBHOOK_SECRET": secrets.token_urlsafe(48),
        "PEY_API_BASE_URL": "https://api.pey.mx",
        "PEY_CREATE_CHARGE_PATH": "/v1/charges",
        "STORAGE_VAULT_DIR": str(vault),
        "STORAGE_PREVIEWS_DIR": str(previews),
        "MAX_UPLOAD_MB": "10",
        "MAX_PDF_PAGES": "20",
        "DEFAULT_TTL_HOURS": "24",
    }

    for key, value in environment.items():
        monkeypatch.setenv(key, value)

    monkeypatch.chdir(root)
    monkeypatch.syspath_prepend(str(root))

    importlib.invalidate_caches()

    try:
        from app.config import settings
        from app.main import app

        assert settings.ENV == "development"
        assert settings.ALLOW_LOCAL_SIMULATOR is True

        assert settings.STORAGE_VAULT_DIR.resolve() == vault.resolve()
        assert (
            settings.STORAGE_PREVIEWS_DIR.resolve()
            == previews.resolve()
        )

        assert settings.DATABASE_URL == environment["DATABASE_URL"]

        yield app

    finally:
        database = sys.modules.get("app.database")

        if database is not None:
            engine = getattr(database, "engine", None)

            if engine is not None:
                engine.dispose()

        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                sys.modules.pop(name, None)

        importlib.invalidate_caches()


@pytest.fixture
def client(isolated_app):
    from fastapi.testclient import TestClient

    with TestClient(
        isolated_app,
        base_url="http://testserver",
    ) as test_client:
        yield test_client


@pytest.fixture
def csrf_headers():
    return {
        "X-Lacre-CSRF": "1",
        "Origin": "http://testserver",
    }


@pytest.fixture
def sample_png_bytes():
    image = Image.new(
        "RGB",
        (1600, 900),
        color=(225, 235, 245),
    )

    metadata = PngImagePlugin.PngInfo()

    metadata.add_text(
        "Comment",
        "LACRE_TEST_CONFIDENTIAL_ORIGINAL",
    )

    buffer = io.BytesIO()

    image.save(
        buffer,
        format="PNG",
        pnginfo=metadata,
    )

    image.close()

    return buffer.getvalue()