"""Plot photos: one per plot, stored in S3. The database keeps only its key and content type.

One transaction per upload: it locks the plot (FOR UPDATE), puts the bytes in S3, then
writes the row. So uploads to one plot run one after another, and the photo in S3 is
always the one the row describes. If S3 fails (503) nothing was written to the database:
the stored row still describes the previous photo, or there is no row at all.
"""

import logging

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Response, UploadFile
from sqlalchemy import Connection, delete, insert, select

from config import settings
from db import connect
from errors import NotFoundError, UnavailableError, ValidationFailedError
from models import PlotPhoto, parse_id
from plots import find_plot
from tables import plot_photos, plots

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
TYPE_NAMES = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WebP"}
SIGNATURES = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}  # WebP: see matches_type
MAX_BYTES = 5 * 1024 * 1024  # 5 MB
CHUNK_BYTES = 64 * 1024

logger = logging.getLogger("registry")

router = APIRouter()


def lock_plot(conn: Connection, plot_id: str) -> dict:
    """The plot's id and farm_id, locked FOR UPDATE until the transaction ends, or 404.

    An exclusive lock: a second upload, a change or a delete of this plot waits until our
    photo is in S3 and its row is written. SQLite ignores the lock; it is only for local work (O63).
    """
    query = select(plots.c.id, plots.c.farm_id).where(plots.c.id == plot_id).with_for_update()
    row = conn.execute(query).mappings().first()
    if row is None:
        raise NotFoundError("Unknown plot")
    return dict(row)


# The frontend gives an upload 20 s. boto3's defaults (60 s per read, retries) are longer, so
# a slow S3 could store a photo the page already reported as failed (QA-2). With these, the
# worst case is 2 tries x (3 s connect + 5 s read) + under 1 s wait between them: a 503 before 20 s.
# total_max_attempts counts the first try; botocore's "max_attempts" would count only the retries.
S3_CONFIG = Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2, "mode": "standard"})


def s3_client():
    """A new S3 client for this request, with short timeouts (S3_CONFIG).
    No credentials in code: boto3 finds them itself."""
    return boto3.client("s3", region_name=settings.aws_region, config=S3_CONFIG)


def photo_type(upload: UploadFile) -> str:
    """The declared media type in lowercase, or 422 if it is not one of ALLOWED_TYPES.
    Media types ignore case (RFC 9110), so IMAGE/JPEG is image/jpeg (QA-9)."""
    content_type = (upload.content_type or "").lower()
    if content_type not in ALLOWED_TYPES:
        raise ValidationFailedError("file: must be image/jpeg, image/png or image/webp")
    return content_type


def read_photo(upload: UploadFile, content_type: str) -> bytes:
    """The uploaded bytes, or 422 if the file is empty or over 5 MB, or its first bytes
    are not those of `content_type` (the checked type from photo_type).

    Read in chunks and stop as soon as the file is too big, so a huge upload is
    never held in memory in full.
    """
    data = bytearray()
    while chunk := upload.file.read(CHUNK_BYTES):
        data += chunk
        if len(data) > MAX_BYTES:
            raise ValidationFailedError("file: must be at most 5 MB")
    if not data:
        raise ValidationFailedError("file: must not be empty")
    if not matches_type(data, content_type):
        raise ValidationFailedError(f"file: the content is not a {TYPE_NAMES[content_type]} image")
    return bytes(data)


def matches_type(data: bytearray, content_type: str) -> bool:
    """True if the file starts with the signature of its declared type (QA-4).

    JPEG starts FF D8 FF, PNG 89 50 4E 47 0D 0A 1A 0A, and WebP is "RIFF", a 4-byte size, "WEBP".
    """
    if content_type == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return data.startswith(SIGNATURES[content_type])


def bucket_name() -> str:
    """The photo bucket from AWS_S3_BUCKET. Not set: 503, before any call to S3."""
    if not settings.aws_s3_bucket:
        logger.error("AWS_S3_BUCKET is not set")
        raise UnavailableError("Photo storage is not configured")
    return settings.aws_s3_bucket


def put_in_s3(key: str, data: bytes, content_type: str) -> None:
    """Write the photo to the bucket (a second upload overwrites it). Any boto3 error: 503."""
    bucket = bucket_name()
    try:
        s3_client().put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)
    except (BotoCoreError, ClientError) as exc:
        logger.error("S3 upload of %s failed: %s", key, exc)
        raise UnavailableError("Photo storage unavailable") from exc


def get_from_s3(key: str) -> bytes:
    """Read the photo from the bucket. Any boto3 error: 503."""
    bucket = bucket_name()
    try:
        return s3_client().get_object(Bucket=bucket, Key=key)["Body"].read()
    except (BotoCoreError, ClientError) as exc:
        logger.error("S3 download of %s failed: %s", key, exc)
        raise UnavailableError("Photo storage unavailable") from exc


@router.post("/v1/plots/{plot_id}/photo", status_code=201, response_model=PlotPhoto)
def upload_photo(plot_id: str, file: UploadFile):
    """Store the plot's photo under {farm_id}/{plot_id}/photo, replacing any earlier one."""
    plot_id = parse_id(plot_id, "plot")
    content_type = photo_type(file)
    data = read_photo(file, content_type)
    with connect() as conn:
        plot = lock_plot(conn, plot_id)
        photo = {"plot_id": plot_id, "key": f"{plot['farm_id']}/{plot_id}/photo", "content_type": content_type}
        put_in_s3(photo["key"], data, photo["content_type"])  # a 503 here ends the transaction, nothing written
        conn.execute(delete(plot_photos).where(plot_photos.c.plot_id == plot_id))
        conn.execute(insert(plot_photos).values(photo))
    return photo


@router.get("/v1/plots/{plot_id}/photo")
def get_photo(plot_id: str) -> Response:
    """The plot's photo bytes with their content type, or 404 if the plot or its photo is unknown."""
    plot_id = parse_id(plot_id, "plot")
    with connect() as conn:
        find_plot(conn, plot_id)
        query = select(plot_photos.c.key, plot_photos.c.content_type).where(plot_photos.c.plot_id == plot_id)
        photo = conn.execute(query).mappings().first()
    if photo is None:
        raise NotFoundError("This plot has no photo")
    data = get_from_s3(photo["key"])
    return Response(data, media_type=photo["content_type"], headers={"Cache-Control": "no-store"})
