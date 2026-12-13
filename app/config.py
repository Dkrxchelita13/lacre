
from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
APP_DIR: Path = PROJECT_ROOT / "app"
STATIC_DIR: Path = APP_DIR / "static"


class Settings(BaseSettings):
    """
    Configuracion central de Lacre.

    Las configuraciones inseguras provocan un fallo inmediato
    durante la inicializacion de la aplicacion.
    """

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        validate_default=True,
        hide_input_in_errors=True,
    )

    # ========================================================
    # Identidad comercial
    # ========================================================

    APP_NAME: Literal["Lacre"] = "Lacre"

    APP_TAGLINE: str = (
        "Bóveda criptográfica que rompe el sello "
        "solo con cobro verificado"
    )

    WATERMARK_TEXT: str = (
        "SELLADO POR LACRE · PENDIENTE DE PAGO"
    )

    SELLER_COOKIE_NAME: str = "lacre_seller_session"

    # ========================================================
    # Entorno y persistencia
    # ========================================================

    ENV: Literal["development", "production"] = "development"

    APP_BASE_URL: str = "http://localhost:8000"

    DATABASE_URL: str = "sqlite:///./clavetrato.db"

    # ========================================================
    # Secretos criptograficos
    # ========================================================

    VAULT_MASTER_KEY: str = Field(
        default="",
        repr=False,
    )

    SIGNING_SECRET_KEY: str = Field(
        default="",
        repr=False,
    )

    # ========================================================
    # Integracion del proveedor de pagos
    # ========================================================

    PEY_API_BASE_URL: str = "https://api.pey.mx"

    PEY_API_KEY: str = Field(
        default="",
        repr=False,
    )

    PEY_WEBHOOK_SECRET: str = Field(
        default="",
        repr=False,
    )

    PEY_CREATE_CHARGE_PATH: str = "/v1/charges"

    # ========================================================
    # Politicas operativas
    # ========================================================

    ALLOW_LOCAL_SIMULATOR: bool = False

    MAX_UPLOAD_MB: int = Field(
        default=10,
        ge=1,
        le=100,
    )

    MAX_PDF_PAGES: int = Field(
        default=20,
        ge=1,
        le=500,
    )

    DEFAULT_TTL_HOURS: int = Field(
        default=24,
        ge=1,
        le=168,
    )

    @property
    def is_production(self) -> bool:
        """Indica si Lacre opera en produccion."""
        return self.ENV == "production"

    @property
    def max_upload_bytes(self) -> int:
        """Limite de carga expresado en bytes."""
        return self.MAX_UPLOAD_MB * 1024 * 1024

    @property
    def STORAGE_VAULT_DIR(self) -> Path:
        """Directorio privado de archivos cifrados."""
        return (PROJECT_ROOT / "storage" / "vault").resolve()

    @property
    def STORAGE_PREVIEWS_DIR(self) -> Path:
        """Directorio privado de vistas previas."""
        return (PROJECT_ROOT / "storage" / "previews").resolve()

    def get_vault_key_bytes(self) -> bytes:
        """
        Decodifica la clave maestra desde hexadecimal,
        Base64 estandar o Base64 URL-safe.

        La clave resultante debe contener exactamente
        32 bytes para AES-256-GCM.
        """

        raw_key = self.VAULT_MASTER_KEY.strip()

        if not raw_key:
            raise ValueError(
                "Lacre: VAULT_MASTER_KEY es obligatoria."
            )

        if re.fullmatch(r"[0-9a-fA-F]{64}", raw_key):
            key_bytes = bytes.fromhex(raw_key)

        else:
            try:
                encoded_key = raw_key.encode("ascii")

                padding = b"=" * (-len(encoded_key) % 4)

                key_bytes = base64.b64decode(
                    encoded_key + padding,
                    altchars=b"-_",
                    validate=True,
                )

            except (
                UnicodeEncodeError,
                binascii.Error,
                ValueError,
            ):
                raise ValueError(
                    "Lacre: VAULT_MASTER_KEY debe utilizar "
                    "Base64 valido o hexadecimal de 64 caracteres."
                ) from None

        if len(key_bytes) != 32:
            raise ValueError(
                "Lacre: la clave AES-256-GCM debe contener "
                "exactamente 32 bytes."
            )

        return key_bytes

    @model_validator(mode="after")
    def validate_security_configuration(self) -> Settings:
        """
        Aplica las politicas de seguridad antes de permitir
        el arranque de Lacre.
        """

        # El simulador nunca puede operar en produccion.
        if self.is_production and self.ALLOW_LOCAL_SIMULATOR:
            raise ValueError(
                "Lacre: el simulador local esta prohibido "
                "en produccion."
            )

        # Validacion obligatoria de la clave AES-256-GCM.
        vault_key = self.get_vault_key_bytes()

        # El secreto de firma debe ser independiente y robusto.
        signing_secret = self.SIGNING_SECRET_KEY.strip()

        if len(signing_secret.encode("utf-8")) < 32:
            raise ValueError(
                "Lacre: SIGNING_SECRET_KEY debe contener "
                "al menos 32 bytes."
            )

        vault_key_representations = {
            self.VAULT_MASTER_KEY.strip(),
            vault_key.hex(),
            vault_key.hex().upper(),
            base64.b64encode(vault_key).decode("ascii"),
            base64.urlsafe_b64encode(vault_key).decode("ascii"),
            base64.b64encode(vault_key).decode("ascii").rstrip("="),
            base64.urlsafe_b64encode(
                vault_key
            ).decode("ascii").rstrip("="),
        }

        if signing_secret in vault_key_representations:
            raise ValueError(
                "Lacre: el secreto de firma debe ser "
                "independiente de la clave maestra."
            )

        # Validacion de la URL publica.
        app_url = urlsplit(self.APP_BASE_URL)

        if (
            app_url.scheme not in {"http", "https"}
            or not app_url.hostname
            or app_url.username is not None
            or app_url.password is not None
            or app_url.query
            or app_url.fragment
        ):
            raise ValueError(
                "Lacre: APP_BASE_URL no es una URL valida."
            )

        # Validacion de la URL del proveedor de pagos.
        provider_url = urlsplit(self.PEY_API_BASE_URL)

        if (
            provider_url.scheme != "https"
            or not provider_url.hostname
            or provider_url.username is not None
            or provider_url.password is not None
            or provider_url.query
            or provider_url.fragment
        ):
            raise ValueError(
                "Lacre: la API de pagos debe utilizar "
                "una URL HTTPS valida."
            )

        charge_path = self.PEY_CREATE_CHARGE_PATH

        if (
            not charge_path.startswith("/")
            or charge_path.startswith("//")
            or "\\" in charge_path
            or "?" in charge_path
            or "#" in charge_path
            or any(
                part in {".", ".."}
                for part in charge_path.split("/")
            )
            or any(character.isspace() for character in charge_path)
        ):
            raise ValueError(
                "Lacre: la ruta de creacion de cobros "
                "debe ser una ruta relativa valida."
            )

        # Requisitos adicionales de produccion.
        if self.is_production:
            if app_url.scheme != "https":
                raise ValueError(
                    "Lacre: HTTPS es obligatorio en produccion."
                )

            if app_url.hostname in {
                "localhost",
                "127.0.0.1",
                "::1",
                "0.0.0.0",
            }:
                raise ValueError(
                    "Lacre: se requiere una URL publica "
                    "en produccion."
                )

            if not self.PEY_API_KEY.strip():
                raise ValueError(
                    "Lacre: falta la credencial de la API de pagos."
                )

            if not self.PEY_WEBHOOK_SECRET.strip():
                raise ValueError(
                    "Lacre: falta el secreto de webhooks."
                )

        webhook_secret = self.PEY_WEBHOOK_SECRET.strip()

        if webhook_secret and (
            webhook_secret == signing_secret
            or webhook_secret in vault_key_representations
        ):
            raise ValueError(
                "Lacre: el secreto de webhooks debe ser "
                "independiente de los secretos internos."
            )

        # Normalizacion de URLs.
        self.APP_BASE_URL = self.APP_BASE_URL.rstrip("/")
        self.PEY_API_BASE_URL = self.PEY_API_BASE_URL.rstrip("/")

        # Los directorios privados deben permanecer fuera
        # de cualquier raiz de archivos estaticos.
        static_root = STATIC_DIR.resolve()
        storage_root = (PROJECT_ROOT / "storage").resolve()

        if not storage_root.is_relative_to(PROJECT_ROOT):
            raise ValueError(
                "Lacre: la raiz de almacenamiento debe "
                "permanecer dentro del proyecto."
            )

        private_directories = (
            self.STORAGE_VAULT_DIR,
            self.STORAGE_PREVIEWS_DIR,
        )

        if private_directories[0] == private_directories[1]:
            raise ValueError(
                "Lacre: la boveda y las vistas previas "
                "deben utilizar directorios independientes."
            )

        for directory in private_directories:
            if (
                directory == static_root
                or directory.is_relative_to(static_root)
                or static_root.is_relative_to(directory)
            ):
                raise ValueError(
                    "Lacre: el almacenamiento privado no puede "
                    "coincidir con el directorio estatico."
                )

            if (
                directory == storage_root
                or not directory.is_relative_to(storage_root)
            ):
                raise ValueError(
                    "Lacre: ruta de almacenamiento "
                    "privado no autorizada."
                )

            directory.mkdir(
                mode=0o700,
                parents=True,
                exist_ok=True,
            )

        return self


settings = Settings()
