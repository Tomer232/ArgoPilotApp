"""Plot photos: one per plot, stored in S3. The database keeps only its key and content type.

The bytes go to S3 first and the row is written after, so if S3 fails (503) the
stored row still points at the previous photo, or there is no row at all.
"""

import logging

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Response, UploadFile
from sqlalchemy import Connection, delete, insert, select
from sqlalchemy.exc import IntegrityError

from config import settings
from db import connect
from errors import ConflictError, NotFoundError, UnavailableError, ValidationFailedError
from models import PlotPhoto, parse_id
from plots import find_plot
from tables import plot_photos, plots

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_BYTES = 5 * 1024 * 1024  # 5 MB
CHUNK_BYTES = 64 * 1024
UPLOAD_RACE = "Another upload for this plot finished first, try again"

logger = logging.getLogger("registry")

router = APIRouter()


def lock_plot(conn: Connection, plot_id: str) -> None:
    """404 if the plot is gone now (deleted during the upload); otherwise lock it (FOR SHARE)
    until the row is written, so a concurrent plot delete waits, like check_references in plots.py.
    SQLite ignores the lock; it is only for local work (O63)."""
    query = select(plots.c.id).where(plots.c.id == plot_id).with_for_update(read=True)
    if conn.execute(query).first() is None:
        raise NotFoundError("Unknown plot")


def s3_client():
    """A new S3 client for this request. No credentials in code: boto3 finds them itself."""
    return boto3.client("s3", region_name=settings.aws_region)


def read_photo(upload: UploadFile) -> bytes:
    """The uploaded bytes, or 422 if the type is not allowed, the file is empty or over 5 MB.

    Read in chunks and stop as soon as the file is too big, so a huge upload is
    never held in memory in full.
    """
    if upload.content_type not in ALLOWED_TYPES:
        raise ValidationFailedError("file: must be image/jpeg, image/png or image/webp")
    data = bytearray()
    while chunk := upload.file.read(CHUNK_BYTES):
        data += chunk
        if len(data) > MAX_BYTES:
            raise ValidationFailedError("file: must be at most 5 MB")
    if not data:
        raise ValidationFailedError("file: must not be empty")
    return bytes(data)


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
    data = read_photo(file)
    with connect() as conn:
        plot = find_plot(conn, plot_id)
    photo = {"plot_id": plot_id, "key": f"{plot['farm_id']}/{plot_id}/photo", "content_type": file.content_type}
    put_in_s3(photo["key"], data, photo["content_type"])
    with connect() as conn:
        lock_plot(conn, plot_id)
        conn.execute(delete(plot_photos).where(plot_photos.c.plot_id == plot_id))
        try:
            conn.execute(insert(plot_photos).values(photo))
        except IntegrityError:
            # The plot is locked, so this is UNIQUE (plot_id): a parallel first upload won.
            raise ConflictError(UPLOAD_RACE) from None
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
