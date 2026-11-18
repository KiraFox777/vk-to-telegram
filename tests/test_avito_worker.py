import os
from unittest.mock import patch

os.environ["RENDER_SERVICE_URL"] = "http://127.0.0.1:5050"
os.environ["LOCAL_SERVER_SECRET"] = "test-local-secret"

import avito_worker as worker


CIAN_URL = "https://www.cian.ru/rent/flat/123456/"
AVITO_URL = "https://www.avito.ru/moskva/kvartiry/123456"


def test_cian_listing_success():
    listing = {
        "access": "ok",
        "title": "Квартира в аренду",
        "price": "75000",
        "description": "После ремонта",
        "final_url": CIAN_URL,
        "image_urls": [],
        "rooms": "2",
        "area": "54.5",
        "floor": "5",
        "floors": "9",
        "deposit": "30000",
        "prepayment": "15000",
    }
    with (
        patch.object(worker, "fetch_cian_page", return_value=(
            "<html></html>", "Циан", CIAN_URL, 200, "text/html"
        )),
        patch.object(worker, "parse_cian_html", return_value=listing),
    ):
        result = worker.parse_cian_listing(CIAN_URL)

    assert result["source"] == "cian"
    assert result["title"] == "Квартира в аренду"
    assert result["diagnostic_only"] is False
    assert result["total_floors"] == "9"
    assert result["deposit"] == "30000"
    assert result["prepayment"] == "15000"


def test_captcha_returns_diagnostic_only_without_photo_download():
    listing = {
        "access": "challenge",
        "title": "",
        "reason": "CAPTCHA detected",
        "image_urls": ["https://example.com/photo.jpg"],
    }
    with (
        patch.object(worker, "fetch_cian_page", return_value=(
            "<html></html>", "CAPTCHA", CIAN_URL, 200, "text/html"
        )),
        patch.object(worker, "parse_cian_html", return_value=listing),
        patch.object(worker.requests, "get") as photo_request,
    ):
        result = worker.parse_cian_listing(CIAN_URL)

    assert result["diagnostic_only"] is True
    assert result["access"] == "challenge"
    assert result["photos"] == []
    photo_request.assert_not_called()


def test_cian_job_is_sent_to_completion_endpoint():
    parsed = {
        "source": "cian",
        "title": "Квартира",
        "photos": [],
        "diagnostic_only": False,
    }
    job = {"id": "local-test", "url": CIAN_URL}
    with (
        patch.object(worker, "parse_cian_listing", return_value=parsed),
        patch.object(worker, "post") as post_mock,
    ):
        worker.process_job(job)

    post_mock.assert_called_once_with(
        "/worker/complete/local-test",
        {"result": parsed},
    )


def test_avito_job_keeps_its_own_parser():
    parsed = {"source": "avito", "title": "Avito listing", "photos": []}
    job = {"id": "avito-test", "url": AVITO_URL}
    with (
        patch.object(worker, "parse_avito_listing", return_value=parsed) as parser,
        patch.object(worker, "post") as post_mock,
    ):
        worker.process_job(job)

    parser.assert_called_once_with(AVITO_URL)
    post_mock.assert_called_once_with(
        "/worker/complete/avito-test",
        {"result": parsed},
    )

def test_avito_listing_maps_deposit_and_prepayment_separately():
    listing = {
        "title": "Квартира",
        "photos": [],
        "characteristics": [],
        "rooms": "2",
        "area": "50",
        "deposit": "30000",
        "prepayment": "15000",
        "floor": "3",
        "total_floors": "9",
    }
    with patch.object(worker, "parse_avito", return_value=listing):
        result = worker.parse_avito_listing(AVITO_URL)

    assert result["deposit"] == "30000"
    assert result["prepayment"] == "15000"



def test_team_queue_job_uses_shared_worker_completion_endpoint():
    parsed = {"source": "avito", "title": "Team listing", "photos": []}
    job = {
        "id": "team-job-1",
        "source_url": AVITO_URL,
        "destination_platform": "vk",
        "destination_peer_id": "123456",
    }
    with (
        patch.object(worker, "TEAM_QUEUE_MODE", True),
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(worker, "post") as post_mock,
    ):
        worker.process_job(job)

    post_mock.assert_called_once_with(
        "/team-worker/complete/team-job-1",
        {"result": parsed},
        log_response=True,
    )
