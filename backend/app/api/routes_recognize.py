import logging
from pathlib import Path
from struct import unpack_from
from typing import Annotated, Literal
from zlib import crc32

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings

from app.config import Settings
from app.engines.cv_classifier import InvalidImage, classify_image

router = APIRouter(prefix="/api/recognize")
logger = logging.getLogger(__name__)
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class CVSettings(BaseSettings):
    model_config = Settings.model_config
    cv_model_path: str = ""


class ImageClassification(BaseModel):
    model_status: Literal["ready"] = "ready"
    ship_class: str
    confidence: float = Field(ge=0, le=1)


class WeightsNotConfigured(BaseModel):
    model_status: Literal["weights_not_configured"] = "weights_not_configured"
    message: str = (
        "Set CV_MODEL_PATH to a SeaShips ONNX classifier and install onnxruntime and Pillow."
    )


def _png_size(image: bytes) -> tuple[int, int] | None:
    if not image.startswith(PNG_SIGNATURE) or image[8:16] != b"\0\0\0\rIHDR":
        return None
    data = memoryview(image)
    offset = len(PNG_SIGNATURE)
    has_pixels = False
    while offset + 12 <= len(data):
        size, kind = unpack_from(">I4s", data, offset)
        end = offset + 8 + size
        if end + 4 > len(data):
            return None
        if crc32(data[offset + 4:end]) != unpack_from(">I", data, end)[0]:
            return None
        if kind == b"IDAT" and size > 0:
            has_pixels = True
        if kind == b"IEND":
            if size == 0 and has_pixels and end + 4 == len(data):
                return unpack_from(">II", data, 16)
            return None
        offset = end + 4
    return None


def _jpeg_size(image: bytes) -> tuple[int, int] | None:
    if not (image.startswith(b"\xff\xd8") and image.endswith(b"\xff\xd9")):
        return None
    offset = 2
    dimensions = None
    while offset + 4 <= len(image) and image[offset] == 0xFF:
        while offset < len(image) and image[offset] == 0xFF:
            offset += 1
        if offset + 3 > len(image):
            return None
        marker = image[offset]
        size = unpack_from(">H", image, offset + 1)[0]
        if size < 2 or offset + size >= len(image):
            return None
        if marker in {0xC0, 0xC1, 0xC2} and size >= 8:
            height, width = unpack_from(">HH", image, offset + 4)
            dimensions = (width, height)
        if marker == 0xDA:
            return dimensions if offset + 1 + size < len(image) - 2 else None
        offset += 1 + size
    return None


@router.post("/image")
def recognize_image(
    image: Annotated[UploadFile, File()],
) -> Annotated[ImageClassification | WeightsNotConfigured, Field(discriminator="model_status")]:
    if image.content_type not in {"image/jpeg", "image/png"}:
        raise HTTPException(415, "Upload a JPEG or PNG image")
    contents = image.file.read(MAX_IMAGE_BYTES + 1)
    if len(contents) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Image exceeds the 10 MiB limit")

    dimensions = _png_size(contents) if image.content_type == "image/png" else _jpeg_size(contents)
    if not dimensions or not all(dimensions):
        raise HTTPException(422, "Invalid JPEG or PNG image")
    if dimensions[0] * dimensions[1] > MAX_IMAGE_PIXELS:
        raise HTTPException(413, "Image exceeds the 25 megapixel limit")

    configured_path = CVSettings().cv_model_path.strip()
    if not configured_path:
        return WeightsNotConfigured()
    try:
        ship_class, confidence = classify_image(Path(configured_path), contents)
    except InvalidImage as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        logger.exception("SeaShips classification failed")
        raise HTTPException(
            503, "SeaShips model unavailable. Check CV_MODEL_PATH and setup."
        ) from exc
    return ImageClassification(ship_class=ship_class, confidence=confidence)
