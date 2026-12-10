from functools import lru_cache
from io import BytesIO
from math import exp, isfinite
from pathlib import Path

SEASHIPS_CLASSES = (
    "ore carrier",
    "bulk cargo carrier",
    "general cargo ship",
    "container ship",
    "fishing boat",
    "passenger ship",
)


class InvalidImage(ValueError):
    pass


@lru_cache(maxsize=1)
def _load_model(path: Path):
    import onnxruntime

    session = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    [image_input] = session.get_inputs()
    shape = image_input.shape
    if len(shape) != 4 or shape[1] != 3 or image_input.type != "tensor(float)":
        raise ValueError("SeaShips model must accept a float32 NCHW RGB image")
    height, width = (dimension if isinstance(dimension, int) else 224 for dimension in shape[2:])
    return session, image_input.name, width, height


def _preprocess(image: bytes, width: int, height: int):
    import numpy as np
    from PIL import Image, ImageOps

    try:
        with Image.open(BytesIO(image), formats=["JPEG", "PNG"]) as source:
            rgb = ImageOps.exif_transpose(source).convert("RGB")
            resized = rgb.resize((width, height), Image.Resampling.BILINEAR)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise InvalidImage("Could not decode JPEG or PNG") from exc
    return (np.asarray(resized, dtype=np.float32) / 255).transpose(2, 0, 1)[None]


def classify_image(path: Path, image: bytes) -> tuple[str, float]:
    session, input_name, width, height = _load_model(path)
    tensor = _preprocess(image, width, height)
    [output] = session.run(None, {input_name: tensor})
    [scores] = output
    logits = [float(score) for score in scores]
    if len(logits) != len(SEASHIPS_CLASSES) or not all(isfinite(logit) for logit in logits):
        raise ValueError("SeaShips model must return six finite logits per image")
    index = max(range(len(logits)), key=logits.__getitem__)
    confidence = 1 / sum(exp(logit - logits[index]) for logit in logits)
    return SEASHIPS_CLASSES[index], confidence
