"""POST and GET /v1/plots/{id}/photo, against moto's in-memory S3 (conftest's fake_aws).

No test here can reach the real bucket: conftest gives the whole run fake credentials,
/dev/null credential files and no AWS_PROFILE, and every test runs inside mock_aws.
"""

import boto3
import pytest
from botocore.exceptions import EndpointConnectionError, NoCredentialsError
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError

import db
import photos
from helpers import (
    DEMO_FARM,
    EAST_FARM,
    NORTH_BLOCK,
    UNKNOWN_ID,
    assert_problem,
    postgres_only,
    sqlite_only,
    use_database,
)
from tables import plot_photos, plots

BUCKET = "test-photos"  # the AWS_S3_BUCKET conftest sets
PHOTO_URL = f"/v1/plots/{NORTH_BLOCK}/photo"
NORTH_KEY = f"{DEMO_FARM}/{NORTH_BLOCK}/photo"
JPEG = b"\xff\xd8\xff\xe0 a small fake jpeg"
PNG = b"\x89PNG\r\n\x1a\n a small fake png"
WEBP = b"RIFF\x20\x00\x00\x00WEBP a small fake webp"
BY_TYPE = {"image/jpeg": JPEG, "image/png": PNG, "image/webp": WEBP}


@pytest.fixture
def s3():
    """A client for moto's fake S3, with the photo bucket created."""
    client = boto3.client("s3", region_name="us-east-1")
    client.create_bucket(Bucket=BUCKET)
    return client


def upload(client, data=JPEG, content_type="image/jpeg", url=PHOTO_URL):
    """POST one file in the multipart field `file`."""
    return client.post(url, files={"file": ("north.jpg", data, content_type)})


def stored_rows() -> list[dict]:
    """Every row of plot_photos, without seq."""
    query = select(plot_photos.c.plot_id, plot_photos.c.key, plot_photos.c.content_type)
    with db.connect() as conn:
        return [dict(row) for row in conn.execute(query).mappings()]


def bucket_keys(s3) -> list[str]:
    """Every key in the fake bucket."""
    return [item["Key"] for item in s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])]


def break_s3(monkeypatch, error: Exception) -> None:
    """Make every S3 call fail with `error`, like an unreachable S3 (the dead-database trick)."""

    class BrokenS3:
        """Stands in for the boto3 client; every call raises."""

        def put_object(self, **kwargs):
            """Fail like the real client would."""
            raise error

        def get_object(self, **kwargs):
            """Fail like the real client would."""
            raise error

    monkeypatch.setattr(photos, "s3_client", BrokenS3)


# --- Success -----------------------------------------------------------------


def test_upload_stores_the_object_and_the_row(client, s3):
    """201 with exactly the three fields; the bytes and type are in S3 under the key; the row is saved."""
    response = upload(client)
    assert response.status_code == 201
    assert response.json() == {"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/jpeg"}
    stored = s3.get_object(Bucket=BUCKET, Key=NORTH_KEY)
    assert stored["Body"].read() == JPEG
    assert stored["ContentType"] == "image/jpeg"
    assert bucket_keys(s3) == [NORTH_KEY]
    assert stored_rows() == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/jpeg"}]


def test_get_returns_the_same_bytes_and_type(client, s3):
    """GET gives back exactly what was uploaded, with its content type and no caching."""
    upload(client, PNG, "image/png")
    response = client.get(PHOTO_URL)
    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"


def test_second_upload_overwrites_object_and_row(client, s3):
    """A second upload replaces the bytes, the type and the row; still one object, one row."""
    upload(client, JPEG, "image/jpeg")
    response = upload(client, PNG, "image/png")
    assert response.status_code == 201
    assert bucket_keys(s3) == [NORTH_KEY]
    assert s3.get_object(Bucket=BUCKET, Key=NORTH_KEY)["Body"].read() == PNG
    assert stored_rows() == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/png"}]
    assert client.get(PHOTO_URL).content == PNG


@pytest.mark.parametrize("content_type", ["image/jpeg", "image/png", "image/webp"])
def test_every_allowed_type_is_accepted(client, s3, content_type):
    """The three image types the spec allows, stored and served back with that type."""
    assert upload(client, BY_TYPE[content_type], content_type).status_code == 201
    stored = s3.get_object(Bucket=BUCKET, Key=NORTH_KEY)
    assert stored["ContentType"] == content_type
    assert stored["Body"].read() == BY_TYPE[content_type]
    assert stored_rows() == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": content_type}]
    assert client.get(PHOTO_URL).headers["content-type"] == content_type


@pytest.mark.parametrize("declared", ["IMAGE/PNG", "Image/Png", "image/PNG"])
def test_media_type_ignores_case_and_is_stored_lowercase(client, s3, declared):
    """Media types ignore case (QA-9): accepted, and stored and served as image/png."""
    response = upload(client, PNG, declared)
    assert response.status_code == 201
    assert response.json()["content_type"] == "image/png"
    assert s3.get_object(Bucket=BUCKET, Key=NORTH_KEY)["ContentType"] == "image/png"
    assert stored_rows() == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/png"}]
    assert client.get(PHOTO_URL).headers["content-type"] == "image/png"


def test_exactly_5_mb_is_accepted(client, s3):
    """The limit itself is allowed: 5 * 1024 * 1024 bytes."""
    data = JPEG + b"x" * (photos.MAX_BYTES - len(JPEG))
    assert upload(client, data).status_code == 201
    assert s3.get_object(Bucket=BUCKET, Key=NORTH_KEY)["ContentLength"] == photos.MAX_BYTES


def test_key_uses_the_plots_current_farm(client, s3):
    """After the plot moves to another farm, the next upload goes under the new farm's prefix."""
    assert client.patch(f"/v1/plots/{NORTH_BLOCK}", json={"farm_id": EAST_FARM}).status_code == 200
    response = upload(client)
    assert response.json()["key"] == f"{EAST_FARM}/{NORTH_BLOCK}/photo"
    assert bucket_keys(s3) == [f"{EAST_FARM}/{NORTH_BLOCK}/photo"]


def test_uppercase_plot_id_is_normalized(client, s3):
    """Any UUID spelling finds the plot; the stored id and key are lowercase."""
    response = upload(client, url=f"/v1/plots/{NORTH_BLOCK.upper()}/photo")
    assert response.json()["plot_id"] == NORTH_BLOCK
    assert response.json()["key"] == NORTH_KEY


def test_plot_json_has_no_photo_fields(client, s3):
    """The photo is never added to the plot itself."""
    before = client.get(f"/v1/plots/{NORTH_BLOCK}").json()
    upload(client)
    assert client.get(f"/v1/plots/{NORTH_BLOCK}").json() == before
    listed = next(p for p in client.get("/v1/plots").json() if p["id"] == NORTH_BLOCK)
    assert listed == before


def test_deleting_the_plot_deletes_the_row(client, s3):
    """ON DELETE CASCADE: the photo row goes with the plot (the S3 object stays, known gap)."""
    upload(client)
    assert client.delete(f"/v1/plots/{NORTH_BLOCK}").status_code == 204
    assert stored_rows() == []
    assert bucket_keys(s3) == [NORTH_KEY]


def test_a_photo_belongs_to_its_plot_only(client, s3):
    """A photo uploaded for North block is not served for any other plot."""
    upload(client)
    other = next(p for p in client.get("/v1/plots").json() if p["id"] != NORTH_BLOCK)
    assert_problem(client.get(f"/v1/plots/{other['id']}/photo"), 404, "NOT_FOUND")


# --- 404 ---------------------------------------------------------------------


@pytest.mark.parametrize("plot_id", [UNKNOWN_ID, "not-a-uuid"])
def test_upload_to_unknown_plot_is_404_and_s3_untouched(client, s3, plot_id):
    """Unknown plot, or an id that is not a UUID: 404, nothing written anywhere."""
    assert_problem(upload(client, url=f"/v1/plots/{plot_id}/photo"), 404, "NOT_FOUND")
    assert bucket_keys(s3) == []
    assert stored_rows() == []


@pytest.mark.parametrize("plot_id", [UNKNOWN_ID, "not-a-uuid"])
def test_get_photo_of_unknown_plot_is_404(client, s3, plot_id):
    """Unknown plot, or an id that is not a UUID: 404."""
    assert_problem(client.get(f"/v1/plots/{plot_id}/photo"), 404, "NOT_FOUND")


def test_get_photo_before_any_upload_is_404_without_calling_s3(client, monkeypatch):
    """No row: 404, and S3 is never asked (a broken S3 would have given 503)."""
    break_s3(monkeypatch, EndpointConnectionError(endpoint_url="https://s3.amazonaws.com"))
    body = assert_problem(client.get(PHOTO_URL), 404, "NOT_FOUND")
    assert body["detail"] == "This plot has no photo"


# --- 422 ---------------------------------------------------------------------


FILE_FIELD = "file: send the photo as the multipart field `file`"


@pytest.mark.parametrize(
    "request_kwargs",
    [
        {"files": {"photo": ("north.jpg", JPEG, "image/jpeg")}},
        {},
        {"data": {"file": "hello"}},
        {"files": {"file": (None, "hello")}},
        {"content": b"abc", "headers": {"Content-Type": "multipart/form-data"}},
        {"content": b"abc", "headers": {"Content-Type": "multipart/form-data; boundary=xyz"}},
        {"json": {"file": "hello"}},
    ],
    ids=["wrong-field-name", "no-body", "form-text", "multipart-text", "no-boundary", "broken-multipart", "json"],
)
def test_missing_or_wrong_file_field_is_one_plain_422(client, s3, request_kwargs):
    """However the `file` field is missing or wrong, one plain message with no framework
    words in it (QA-7), and nothing is stored."""
    body = assert_problem(client.post(PHOTO_URL, **request_kwargs), 422, "VALIDATION")
    assert body["detail"] == FILE_FIELD
    assert bucket_keys(s3) == []
    assert stored_rows() == []


def test_other_routes_keep_their_own_422_messages(client):
    """The photo message is only for the photo routes: a bad plot body still names its fields,
    and an unreadable JSON body still says so."""
    body = assert_problem(client.post("/v1/plots", json={}), 422, "VALIDATION")
    assert "file" not in body["detail"]
    assert "name" in body["detail"]
    response = client.post("/v1/plots", content=b"\xff", headers={"Content-Type": "application/json"})
    assert assert_problem(response, 422, "VALIDATION")["detail"] == "body: could not be read as JSON"


def test_empty_file_is_422_and_s3_untouched(client, s3):
    """A file with no bytes."""
    body = assert_problem(upload(client, b""), 422, "VALIDATION")
    assert "empty" in body["detail"]
    assert bucket_keys(s3) == []
    assert stored_rows() == []


@pytest.mark.parametrize("content_type", ["image/gif", "text/plain", "application/octet-stream", "image/jpeg2"])
def test_other_content_type_is_422_and_s3_untouched(client, s3, content_type):
    """Only image/jpeg, image/png and image/webp."""
    body = assert_problem(upload(client, content_type=content_type), 422, "VALIDATION")
    assert "image/jpeg" in body["detail"]
    assert bucket_keys(s3) == []
    assert stored_rows() == []


def test_over_5_mb_is_422_and_s3_untouched(client, s3):
    """One byte over the limit."""
    body = assert_problem(upload(client, JPEG + b"x" * (photos.MAX_BYTES + 1 - len(JPEG))), 422, "VALIDATION")
    assert "5 MB" in body["detail"]
    assert bucket_keys(s3) == []
    assert stored_rows() == []


@pytest.mark.parametrize(
    ("data", "content_type", "name"),
    [
        (PNG, "image/jpeg", "JPEG"),
        (b"<html><script>alert(1)</script></html>", "image/png", "PNG"),
        (JPEG, "image/webp", "WebP"),
        (b"RIFF\x20\x00\x00\x00WAVE not a webp", "image/webp", "WebP"),
        (b"\xff\xd8", "image/jpeg", "JPEG"),
        (b"\x89PNG", "image/png", "PNG"),
    ],
    ids=["png-as-jpeg", "html-as-png", "jpeg-as-webp", "riff-wave", "short-jpeg", "short-png"],
)
def test_bytes_not_matching_the_type_are_422_and_s3_untouched(client, s3, data, content_type, name):
    """The first bytes must be the declared type's signature (QA-4); nothing is stored."""
    body = assert_problem(upload(client, data, content_type), 422, "VALIDATION")
    assert body["detail"] == f"file: the content is not a {name} image"
    assert bucket_keys(s3) == []
    assert stored_rows() == []


def test_wrong_bytes_on_replace_keep_the_old_photo(client, s3):
    """A bad second upload changes nothing: the first photo stays in S3 and in the row."""
    upload(client, JPEG, "image/jpeg")
    assert_problem(upload(client, b"not a png", "image/png"), 422, "VALIDATION")
    assert s3.get_object(Bucket=BUCKET, Key=NORTH_KEY)["Body"].read() == JPEG
    assert stored_rows() == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/jpeg"}]


def test_over_5_mb_stops_reading_early(client, s3, monkeypatch):
    """The size is checked while reading: a 20 MB upload is not read to the end."""
    sizes = []

    class CountingFile:
        """Wraps the uploaded file and records how much is read."""

        def __init__(self, inner):
            """Remember the real file."""
            self.inner = inner

        def read(self, size):
            """Read from the real file and remember the chunk size."""
            chunk = self.inner.read(size)
            sizes.append(len(chunk))
            return chunk

        def __getattr__(self, name):
            """Everything else (close, ...) goes to the real file."""
            return getattr(self.inner, name)

    original = photos.read_photo

    def counting_read_photo(upload_file, content_type):
        """Swap in the counting file, then run the real check."""
        upload_file.file = CountingFile(upload_file.file)
        return original(upload_file, content_type)

    monkeypatch.setattr(photos, "read_photo", counting_read_photo)
    assert_problem(upload(client, JPEG + b"x" * (20 * 1024 * 1024)), 422, "VALIDATION")
    assert sum(sizes) <= photos.MAX_BYTES + photos.CHUNK_BYTES


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_unknown_query_parameter_is_422(client, s3, method):
    """The photo URL takes no query parameters (main.py's global check), so the frontend's
    `?v=` cache-buster must never be passed on to the registry."""
    files = {"file": ("north.jpg", JPEG, "image/jpeg")} if method == "POST" else None
    body = assert_problem(client.request(method, f"{PHOTO_URL}?v=1", files=files), 422, "VALIDATION")
    assert body["detail"] == "Unknown query parameter: v"
    assert bucket_keys(s3) == []


# --- 503 ---------------------------------------------------------------------


@sqlite_only
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_database_gone_is_503_and_s3_untouched(client, s3, monkeypatch, tmp_path, method):
    """The database can't be opened (mode=rw on a missing file): 503 with Retry-After, and an
    upload never reaches S3, because the plot is looked up before the put."""
    use_database(monkeypatch, f"sqlite:///{tmp_path / 'missing.db'}")
    files = {"file": ("north.jpg", JPEG, "image/jpeg")} if method == "POST" else None
    response = client.request(method, PHOTO_URL, files=files)
    assert_problem(response, 503, "UNAVAILABLE")
    assert response.headers["retry-after"] == "5"
    assert bucket_keys(s3) == []


def test_bucket_missing_is_503_and_logged(client, caplog):
    """No bucket (moto's NoSuchBucket ClientError): 503 with Retry-After, logged, no row."""
    response = upload(client)
    assert_problem(response, 503, "UNAVAILABLE")
    assert response.headers["retry-after"] == "5"
    assert "S3 upload of" in caplog.text
    assert stored_rows() == []


def test_object_missing_on_get_is_503(client, s3, caplog):
    """A row whose object is gone from the bucket (NoSuchKey ClientError): 503, logged."""
    upload(client)
    s3.delete_object(Bucket=BUCKET, Key=NORTH_KEY)
    assert_problem(client.get(PHOTO_URL), 503, "UNAVAILABLE")
    assert "S3 download of" in caplog.text


@pytest.mark.parametrize(
    "error",
    [EndpointConnectionError(endpoint_url="https://s3.amazonaws.com"), NoCredentialsError()],
    ids=["unreachable", "no-credentials"],
)
def test_s3_failure_on_upload_is_503_and_row_unchanged(client, s3, monkeypatch, error):
    """S3 fails on a second upload: 503, and the row and object still hold the first photo."""
    upload(client, JPEG, "image/jpeg")
    break_s3(monkeypatch, error)
    assert_problem(upload(client, PNG, "image/png"), 503, "UNAVAILABLE")
    assert stored_rows() == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/jpeg"}]
    assert s3.get_object(Bucket=BUCKET, Key=NORTH_KEY)["Body"].read() == JPEG


@pytest.mark.parametrize(
    "error",
    [EndpointConnectionError(endpoint_url="https://s3.amazonaws.com"), NoCredentialsError()],
    ids=["unreachable", "no-credentials"],
)
def test_s3_failure_on_get_is_503(client, s3, monkeypatch, error):
    """S3 fails while reading a stored photo: 503 with Retry-After."""
    upload(client)
    break_s3(monkeypatch, error)
    response = client.get(PHOTO_URL)
    assert_problem(response, 503, "UNAVAILABLE")
    assert response.headers["retry-after"] == "5"


def test_bucket_not_set_is_503_without_calling_s3(client, s3, monkeypatch, caplog):
    """AWS_S3_BUCKET unset: POST and GET answer 503 and log it, and S3 is never asked."""
    upload(client)
    monkeypatch.setattr(photos.settings, "aws_s3_bucket", None)
    break_s3(monkeypatch, AssertionError("S3 must not be called"))
    response = upload(client, PNG, "image/png")
    assert_problem(response, 503, "UNAVAILABLE")
    assert response.json()["detail"] == "Photo storage is not configured"
    assert_problem(client.get(PHOTO_URL), 503, "UNAVAILABLE")
    assert "AWS_S3_BUCKET is not set" in caplog.text
    assert stored_rows() == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/jpeg"}]


def test_bucket_not_set_still_gives_404_and_422_first(client, monkeypatch):
    """The 404 and 422 checks come before the missing-bucket 503."""
    monkeypatch.setattr(photos.settings, "aws_s3_bucket", None)
    assert_problem(upload(client, url=f"/v1/plots/{UNKNOWN_ID}/photo"), 404, "NOT_FOUND")
    assert_problem(upload(client, b""), 422, "VALIDATION")
    assert_problem(client.get(PHOTO_URL), 404, "NOT_FOUND")


# --- A plot that changes during an upload ------------------------------------


def test_s3_is_written_before_the_row(client, s3, monkeypatch):
    """While the new photo goes to S3 the stored row still describes the old one; the new
    row is written only after the put succeeded."""
    upload(client, JPEG, "image/jpeg")
    real_put = photos.put_in_s3
    rows_during_put = []

    def put_and_look(key, data, content_type):
        """The real S3 put, then a look at the table from another connection."""
        real_put(key, data, content_type)
        rows_during_put.extend(stored_rows())

    monkeypatch.setattr(photos, "put_in_s3", put_and_look)
    assert upload(client, PNG, "image/png").status_code == 201
    assert rows_during_put == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/jpeg"}]
    assert stored_rows() == [{"plot_id": NORTH_BLOCK, "key": NORTH_KEY, "content_type": "image/png"}]


def test_lock_plot_returns_the_plot_or_404(client):
    """lock_plot gives the id and farm_id (for the key), and 404 for an unknown plot."""
    with db.connect() as conn:
        assert photos.lock_plot(conn, NORTH_BLOCK) == {"id": NORTH_BLOCK, "farm_id": DEMO_FARM}
        with pytest.raises(photos.NotFoundError):
            photos.lock_plot(conn, UNKNOWN_ID)


@postgres_only
def test_photo_upload_locks_its_plot(client):
    """Once an upload has locked its plot (lock_plot), deleting that plot must wait until the
    photo is in S3 and its row is written, like test_plot_write_locks_its_farm (O63)."""
    with db.engine.connect() as writer, db.engine.connect() as deleter:
        photos.lock_plot(writer, NORTH_BLOCK)  # the upload's transaction stays open
        deleter.exec_driver_sql("SET lock_timeout = '200ms'")
        with pytest.raises(OperationalError, match="lock"):
            deleter.execute(delete(plots).where(plots.c.id == NORTH_BLOCK))
        writer.rollback()


@postgres_only
def test_second_upload_waits_for_the_first(client):
    """FOR UPDATE, not FOR SHARE: a second upload of the same plot can't take the lock while
    the first holds it, so uploads to one plot run one after another (QA-1)."""
    with db.engine.connect() as first, db.engine.connect() as second:
        photos.lock_plot(first, NORTH_BLOCK)
        second.exec_driver_sql("SET lock_timeout = '200ms'")
        with pytest.raises(OperationalError, match="lock"):
            photos.lock_plot(second, NORTH_BLOCK)
        first.rollback()
        second.rollback()


@postgres_only
def test_upload_to_another_plot_does_not_wait(client):
    """The lock is on one plot row: an upload to another plot goes ahead at the same time."""
    other = "d9a4e2c1-5e3f-4b6a-9c33-2e7f4a803003"  # East block
    with db.engine.connect() as first, db.engine.connect() as second:
        photos.lock_plot(first, NORTH_BLOCK)
        second.exec_driver_sql("SET lock_timeout = '200ms'")
        assert photos.lock_plot(second, other)["id"] == other
        first.rollback()
        second.rollback()


# --- Other methods -----------------------------------------------------------


def test_other_methods_are_405(client):
    """The photo URL takes GET and POST only."""
    response = client.delete(PHOTO_URL)
    assert_problem(response, 405, None)
    assert response.headers["allow"] == "GET, POST"


def test_s3_client_uses_the_configured_region():
    """The factory builds a client for AWS_REGION; nothing is called yet."""
    assert photos.s3_client().meta.region_name == "us-east-1"


def test_s3_client_gives_up_before_the_frontend_does():
    """Short timeouts and one retry, so a slow S3 is a 503 well inside the frontend's 20 s (QA-2)."""
    config = photos.s3_client().meta.config
    assert config.connect_timeout == 3
    assert config.read_timeout == 5
    assert config.retries == {"total_max_attempts": 2, "mode": "standard"}
    worst_case = config.retries["total_max_attempts"] * (config.connect_timeout + config.read_timeout) + 1
    assert worst_case < 20
