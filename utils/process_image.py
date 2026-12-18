import os
import warnings
from typing import TypedDict

from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError
from pillow_heif import register_heif_opener

from clients.edream import edream_client
from infinidream.types.dream_types import DreamFileType, DreamMediaType

from .file_utils import (
    create_process_directory,
    get_file_size,
    processed_video_suffix,
    remove_process_directory,
)

ALLOWED_IMAGE_FORMATS = ("JPEG", "PNG", "GIF", "BMP", "WEBP", "TIFF", "ICO", "HEIF")
ANIMATED_IMAGE_FORMATS = frozenset({"GIF", "WEBP", "PNG"})
MAX_IMAGE_PIXELS = 128_000_000
WEBP_QUALITY = 90
WEBP_METHOD = 6

register_heif_opener()
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
warnings.simplefilter("error", Image.DecompressionBombWarning)


class ImageConversionError(Exception):
    pass


class AnimationOptions(TypedDict, total=False):
    save_all: bool
    duration: list[int]
    loop: int


def _is_animated(image: Image.Image) -> bool:
    return image.format in ANIMATED_IMAGE_FORMATS and bool(
        getattr(image, "is_animated", False)
    )


def _get_animation_options(image: Image.Image) -> AnimationOptions:
    durations: list[int] = []
    for frame in ImageSequence.Iterator(image):
        frame.load()
        durations.append(int(frame.info.get("duration", 0)))
    image.seek(0)

    return {
        "save_all": True,
        "duration": durations,
        "loop": int(image.info.get("loop", 1)),
    }


def convert_image_to_webp(input_file: str, output_file: str) -> tuple[int, int]:
    """Convert an image to WebP and return its `(width, height)` in pixels."""
    try:
        with Image.open(input_file, formats=ALLOWED_IMAGE_FORMATS) as source:
            if _is_animated(source):
                image: Image.Image = source
                animation = _get_animation_options(source)
            else:
                image = ImageOps.exif_transpose(source)
                animation = AnimationOptions()

            image.save(
                output_file,
                format="WEBP",
                quality=WEBP_QUALITY,
                method=WEBP_METHOD,
                icc_profile=source.info.get("icc_profile"),
                **animation,
            )
            return image.size
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ImageConversionError(f"Unsupported image: {exc}") from exc
    except (OSError, ValueError, SyntaxError) as exc:
        raise ImageConversionError(f"Image conversion failed: {exc}") from exc


def calculate_md5(file_path: str) -> str:
    """Calculate the MD5 hash for a file."""
    import hashlib

    hash_md5 = hashlib.md5()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            hash_md5.update(chunk)
    return hash_md5.hexdigest()


def process_image(dream_uuid: str, extension: str) -> dict:
    """Download, convert, upload, and summarize an image processing job."""
    dream = edream_client.get_dream(uuid=dream_uuid)
    dream_url = dream["original_video"]

    if not dream_url.startswith(("http://", "https://")):
        dream_url = f"https://{dream_url}"

    input_file_path = f"./assets/{dream_uuid}/{dream_uuid}.{extension}"
    output_file_path = (
        f"./assets/{dream_uuid}/{dream_uuid}_{processed_video_suffix}.webp"
    )

    print(f"Downloading image from: {dream_url}")

    try:
        result = edream_client.download_file(
            url=dream_url,
            file_path=input_file_path,
        )

        if result is False:
            raise Exception(
                f"Download failed - edream_client.download_file returned False"
            )

        if not os.path.exists(input_file_path):
            raise Exception(f"Downloaded file does not exist: {input_file_path}")

        file_size = os.path.getsize(input_file_path)
        print(f"Download completed - {file_size} bytes")

    except Exception as exc:
        print(f"Download failed: {exc}")
        raise

    print(f"Converting image to WebP: {input_file_path} -> {output_file_path}")
    processed_media_width, processed_media_height = convert_image_to_webp(
        input_file_path, output_file_path
    )

    md5 = calculate_md5(output_file_path)

    edream_client.upload_file(
        file_path=output_file_path,
        type=DreamFileType.DREAM,
        options={"uuid": dream_uuid, "processed": True},
    )

    edream_client.upload_file(
        file_path=output_file_path,
        type=DreamFileType.THUMBNAIL,
        options={"uuid": dream_uuid},
    )

    processed_file_size = get_file_size(output_file_path)

    return {
        "processedMediaWidth": processed_media_width,
        "processedMediaHeight": processed_media_height,
        "processedVideoSize": processed_file_size,
        "md5": md5,
    }


def run_image_ingestion(data: dict[str, str]) -> None:
    """Run the image ingestion workflow for a dream."""
    dream_uuid = data["dream_uuid"]
    extension = data["extension"]

    edream_client.set_dream_processing(uuid=dream_uuid)
    create_process_directory(dream_uuid=dream_uuid)

    try:
        metadata = process_image(dream_uuid, extension)
        if metadata is None:
            raise Exception("Image processing failed - no metadata returned")
        edream_client.set_dream_processed(
            uuid=dream_uuid,
            data={
                "processedVideoSize": metadata["processedVideoSize"],
                "processedMediaWidth": metadata["processedMediaWidth"],
                "processedMediaHeight": metadata["processedMediaHeight"],
                "md5": metadata["md5"],
                "mediaType": DreamMediaType.IMAGE,
                "filmstrip": None,
            },
        )
    except Exception as exc:
        error_message = str(exc)
        print(f"Image processing failed: {error_message}")
        edream_client.set_dream_failed(uuid=dream_uuid, error=error_message)
        raise
    finally:
        remove_process_directory(dream_uuid)
