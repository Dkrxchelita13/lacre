
from __future__ import annotations

import io
import re
import unicodedata
import warnings
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from app.config import settings
from app.models import Deal
from app.security.crypto import (
    VaultDecryptionError,
    constant_time_equals,
    decrypt_bytes,
    encrypt_bytes,
    sha256_hex,
)


Image.MAX_IMAGE_PIXELS = 25_000_000

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"
PDF_MAGIC = b"%PDF-"

MAX_PREVIEW_WIDTH = 1400


class FileValidationError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class SealedFileResult:
    file_uuid: str
    original_filename_display: str
    file_mime: str
    file_size_bytes: int
    original_file_sha256: str
    vault_nonce_b64: str
    preview_filename: str


def _safe_path(directory: Path, filename: str) -> Path:
    root = directory.resolve()

    if not filename or Path(filename).name != filename:
        raise FileValidationError("Lacre: nombre de archivo invalido.")

    path = root / filename

    if path.is_symlink() or path.resolve().parent != root:
        raise FileValidationError("Lacre: ruta de almacenamiento invalida.")

    return path


def _validate_uuid(value: str) -> str:
    try:
        if str(UUID(value)) != value:
            raise ValueError
        return value
    except (ValueError, TypeError, AttributeError):
        raise FileValidationError(
            "Lacre: identificador de archivo invalido."
        ) from None


def _sanitize_display_filename(filename: str) -> str:
    name = unicodedata.normalize("NFKC", filename)
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(
        char for char in name
        if not unicodedata.category(char).startswith("C")
    )
    name = re.sub(r'[<>:"|?*]', "_", name)
    return name.strip(" .")[:255] or "archivo"


def _detect_mime(raw_bytes: bytes) -> str:
    if not raw_bytes:
        raise FileValidationError("Lacre: el archivo esta vacio.")

    if len(raw_bytes) > settings.max_upload_bytes:
        raise FileValidationError(
            "Lacre: el archivo supera el tamano permitido."
        )

    if raw_bytes.startswith(PNG_MAGIC):
        return "image/png"

    if raw_bytes.startswith(JPEG_MAGIC):
        return "image/jpeg"

    if raw_bytes.startswith(PDF_MAGIC):
        return "application/pdf"

    raise FileValidationError(
        "Lacre: solo se permiten archivos PNG, JPG y PDF."
    )


def _load_image(raw_bytes: bytes, mime: str) -> Image.Image:
    expected_format = "PNG" if mime == "image/png" else "JPEG"

    try:
        with warnings.catch_warnings():
            warnings.simplefilter(
                "error", Image.DecompressionBombWarning
            )

            with Image.open(io.BytesIO(raw_bytes)) as source:
                if source.format != expected_format:
                    raise ValueError

                if getattr(source, "n_frames", 1) != 1:
                    raise ValueError

                source.verify()

            with Image.open(io.BytesIO(raw_bytes)) as source:
                source.load()
                oriented = ImageOps.exif_transpose(source)
                clean = Image.new("RGB", oriented.size, "white")
                rgba = oriented.convert("RGBA")
                clean.paste(rgba, mask=rgba.getchannel("A"))
                return clean

    except Exception:
        raise FileValidationError(
            "Lacre: imagen corrupta, peligrosa o no compatible."
        ) from None


def _load_pdf(raw_bytes: bytes) -> PdfReader:
    try:
        reader = PdfReader(io.BytesIO(raw_bytes), strict=True)

        if reader.is_encrypted:
            raise FileValidationError(
                "Lacre: no se permiten PDF protegidos con contrasena."
            )

        if not 1 <= len(reader.pages) <= settings.MAX_PDF_PAGES:
            raise FileValidationError(
                "Lacre: cantidad de paginas PDF no permitida."
            )

        return reader

    except FileValidationError:
        raise
    except Exception:
        raise FileValidationError(
            "Lacre: documento PDF corrupto o invalido."
        ) from None


def _image_preview(image: Image.Image) -> bytes:
    image.thumbnail((MAX_PREVIEW_WIDTH, 2000), Image.Resampling.LANCZOS)
    width, height = image.size

    font_size = max(14, min(32, width // 35))

    try:
        font = ImageFont.truetype("DejaVuSans.ttf", font_size)
    except OSError:
        font = ImageFont.load_default(size=font_size)

    text = settings.WATERMARK_TEXT
    left, top, right, bottom = font.getbbox(text)

    tile = Image.new(
        "RGBA",
        (right - left + 24, bottom - top + 24),
        (0, 0, 0, 0),
    )

    draw = ImageDraw.Draw(tile)
    draw.text(
        (12 - left, 12 - top),
        text,
        font=font,
        fill=(150, 20, 30, 150),
        stroke_width=1,
        stroke_fill=(255, 255, 255, 130),
    )

    tile = tile.rotate(
        32, expand=True, resample=Image.Resampling.BICUBIC
    )

    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))

    step_x = max(1, tile.width + 35)
    step_y = max(1, tile.height // 2 + 35)

    for row, y in enumerate(range(-tile.height // 2, height, step_y)):
        offset = step_x // 2 if row % 2 else 0
        for x in range(-tile.width + offset, width, step_x):
            overlay.paste(tile, (x, y))

    preview = Image.alpha_composite(
        image.convert("RGBA"), overlay
    ).convert("RGB")

    output = io.BytesIO()
    preview.save(output, format="PNG", optimize=True)
    return output.getvalue()


def _pdf_preview(reader: PdfReader) -> bytes:
    writer = PdfWriter()

    for page in reader.pages:
        page.transfer_rotation_to_content()

        width = float(page.mediabox.width)
        height = float(page.mediabox.height)

        if not (1 <= width <= 5000 and 1 <= height <= 5000):
            raise FileValidationError(
                "Lacre: dimensiones PDF no permitidas."
            )

        # No conservar anotaciones, formularios ni acciones de pagina.
        for key in ("/Annots", "/AA", "/Metadata", "/AF", "/PresSteps"):
            page.pop(key, None)

        watermark_buffer = io.BytesIO()
        watermark = canvas.Canvas(
            watermark_buffer, pagesize=(width, height)
        )

        watermark.setFont("Helvetica-Bold", 18)
        watermark.setFillColorRGB(0.65, 0.08, 0.12)
        watermark.setFillAlpha(0.28)

        for y in range(-int(height), int(height * 2), 150):
            watermark.saveState()
            watermark.translate(width / 2, y)
            watermark.rotate(35)
            watermark.drawCentredString(
                0, 0, settings.WATERMARK_TEXT
            )
            watermark.restoreState()

        watermark.showPage()
        watermark.save()
        watermark_buffer.seek(0)

        overlay = PdfReader(watermark_buffer).pages[0]
        overlay.add_transformation(
            (
                1, 0, 0, 1,
                float(page.mediabox.left),
                float(page.mediabox.bottom),
            )
        )

        page.merge_page(overlay, expand=False)
        writer.add_page(page)

    writer.add_metadata({
        "/Title": "Lacre - Vista previa sellada",
        "/Author": "Lacre",
        "/Subject": "Pendiente de pago verificado",
    })

    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def build_file_aad(deal_id: str, file_uuid: str) -> bytes:
    return f"lacre:vault:file:v1:{deal_id}:{file_uuid}".encode("utf-8")


def seal_uploaded_file(
    deal_id: str,
    raw_bytes: bytes,
    original_filename: str,
) -> SealedFileResult:
    mime = _detect_mime(raw_bytes)
    file_uuid = str(uuid4())

    extension = "pdf" if mime == "application/pdf" else "png"
    preview_filename = f"{file_uuid}_preview.{extension}"

    vault_path = _safe_path(
        settings.STORAGE_VAULT_DIR, f"{file_uuid}.enc"
    )
    preview_path = _safe_path(
        settings.STORAGE_PREVIEWS_DIR, preview_filename
    )

    created_paths: list[Path] = []

    try:
        if mime == "application/pdf":
            preview_bytes = _pdf_preview(_load_pdf(raw_bytes))
        else:
            preview_bytes = _image_preview(_load_image(raw_bytes, mime))

        ciphertext, nonce = encrypt_bytes(
            raw_bytes, build_file_aad(deal_id, file_uuid)
        )

        for path, content in (
            (vault_path, ciphertext),
            (preview_path, preview_bytes),
        ):
            with path.open("xb") as output:
                created_paths.append(path)
                output.write(content)

        return SealedFileResult(
            file_uuid=file_uuid,
            original_filename_display=_sanitize_display_filename(
                original_filename
            ),
            file_mime=mime,
            file_size_bytes=len(raw_bytes),
            original_file_sha256=sha256_hex(raw_bytes),
            vault_nonce_b64=nonce,
            preview_filename=preview_filename,
        )

    except Exception as exc:
        for path in created_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

        if isinstance(exc, FileValidationError):
            raise

        raise FileValidationError(
            "Lacre: no fue posible sellar el archivo."
        ) from None


def unseal_vault_file(deal: Deal) -> bytes:
    if not deal.file_uuid or not deal.vault_nonce_b64 or deal.files_purged:
        raise FileValidationError(
            "Lacre: archivo sellado no disponible."
        )

    file_uuid = _validate_uuid(deal.file_uuid)
    path = _safe_path(settings.STORAGE_VAULT_DIR, f"{file_uuid}.enc")

    try:
        ciphertext = path.read_bytes()

        plaintext = decrypt_bytes(
            ciphertext,
            deal.vault_nonce_b64,
            build_file_aad(deal.id, file_uuid),
        )

        if not deal.original_file_sha256 or not constant_time_equals(
            sha256_hex(plaintext), deal.original_file_sha256
        ):
            raise VaultDecryptionError(
                "Lacre: integridad del archivo comprometida."
            )

        return plaintext

    except (OSError, VaultDecryptionError):
        raise FileValidationError(
            "Lacre: archivo no disponible o integridad comprometida."
        ) from None


def purge_deal_files(deal: Deal) -> bool:
    paths: list[Path] = []

    try:
        if deal.file_uuid:
            file_uuid = _validate_uuid(deal.file_uuid)
            paths.append(_safe_path(
                settings.STORAGE_VAULT_DIR, f"{file_uuid}.enc"
            ))

        if deal.preview_filename:
            if not deal.file_uuid or deal.preview_filename not in {
                f"{deal.file_uuid}_preview.png",
                f"{deal.file_uuid}_preview.pdf",
            }:
                return False

            paths.append(_safe_path(
                settings.STORAGE_PREVIEWS_DIR, deal.preview_filename
            ))

        for path in paths:
            path.unlink(missing_ok=True)

        return True

    except (OSError, FileValidationError):
        return False
