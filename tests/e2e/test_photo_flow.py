"""A plot photo through the whole system: the registry stores it in S3, and the frontend's
/plots/{id}/photo route serves it back to the browser.

Which test runs depends on the running registry: with AWS_S3_BUCKET set, the real upload flow;
without it, the 503 "not configured" answer. The other test skips itself. With a bucket, the
upload leaves one object under the e2e farm's prefix: deleting the plot keeps the S3 object
(the known gap in test_photo.py's test_deleting_the_plot_deletes_the_row).
"""

import httpx
import pytest

from conftest import FRONTEND, REGISTRY
from test_plot_flow import create_plot

NOT_CONFIGURED = "Photo storage is not configured"
PNG = b"\x89PNG\r\n\x1a\n e2e photo"
WEBP = b"RIFF\x00\x00\x00\x00WEBP e2e photo"


def upload(plot_id: str, data: bytes, content_type: str) -> httpx.Response:
    """POST one file as the plot's photo, the way the frontend's action does."""
    files = {"file": ("e2e-photo", data, content_type)}
    return httpx.post(f"{REGISTRY}/v1/plots/{plot_id}/photo", files=files, timeout=30)


@pytest.fixture
def first_upload(e2e_farm, e2e_name):
    """A new e2e plot and the registry's answer to its first photo upload."""
    plot = create_plot(e2e_farm["id"], e2e_name)
    return plot, upload(plot["id"], PNG, "image/png")


def is_not_configured(response: httpx.Response) -> bool:
    """True if the registry runs without AWS_S3_BUCKET (503 with that detail)."""
    return response.status_code == 503 and response.json().get("detail") == NOT_CONFIGURED


def test_photo_round_trip_through_the_frontend(first_upload):
    """With a bucket: the upload is 201, and both the registry and the frontend's photo route
    give back the same bytes and type, never cached; a second upload replaces it."""
    plot, response = first_upload
    if is_not_configured(response):
        pytest.skip("the running registry has no AWS_S3_BUCKET")
    assert response.status_code == 201, response.text
    assert response.json() == {
        "plot_id": plot["id"],
        "key": f"{plot['farm_id']}/{plot['id']}/photo",
        "content_type": "image/png",
    }
    page_photo = httpx.get(f"{FRONTEND}/plots/{plot['id']}/photo?v=1", timeout=30)
    assert page_photo.status_code == 200
    assert page_photo.content == PNG
    assert page_photo.headers["content-type"] == "image/png"
    assert page_photo.headers["cache-control"] == "no-store"

    assert upload(plot["id"], WEBP, "image/webp").status_code == 201
    stored = httpx.get(f"{REGISTRY}/v1/plots/{plot['id']}/photo", timeout=30)
    assert (stored.content, stored.headers["content-type"]) == (WEBP, "image/webp")


def test_photo_upload_without_a_bucket_is_503(first_upload):
    """Without a bucket: the upload is 503 "not configured" with Retry-After, nothing is stored,
    so the registry and the frontend's photo route both answer 404 (no photo)."""
    plot, response = first_upload
    if not is_not_configured(response):
        pytest.skip("the running registry has a bucket; the round trip test covers it")
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["retry-after"] == "5"
    assert httpx.get(f"{REGISTRY}/v1/plots/{plot['id']}/photo", timeout=30).status_code == 404
    page_photo = httpx.get(f"{FRONTEND}/plots/{plot['id']}/photo", timeout=30)
    assert page_photo.status_code == 404
    assert page_photo.headers["cache-control"] == "no-store"


def test_photo_of_an_unknown_plot_is_404_on_the_page_route():
    """The frontend's photo route passes the registry's 404 for an unknown plot on."""
    response = httpx.get(f"{FRONTEND}/plots/00000000-0000-0000-0000-000000000000/photo", timeout=30)
    assert response.status_code == 404
