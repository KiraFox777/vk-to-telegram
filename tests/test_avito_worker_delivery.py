import importlib
import os
from unittest.mock import Mock, patch

import pytest


@pytest.fixture(scope="module")
def worker():
    # The worker deliberately refuses to default to production.
    with patch.dict(os.environ, {"RENDER_SERVICE_URL": "http://127.0.0.1:5000"}):
        return importlib.import_module("avito_worker")


def test_post_preserves_unknown_delivery_state(worker):
    response = Mock(status_code=200)
    response.json.return_value = {
        "status": "unknown",
        "delivery_state": "unknown",
    }

    with patch.object(worker.requests, "post", return_value=response):
        result = worker.post(
            "/worker/complete/job-1",
            {"result": {"title": "Listing"}},
            log_response=True,
        )

    assert result == {
        "status": "unknown",
        "delivery_state": "unknown",
    }


def test_process_job_does_not_report_unknown_delivery_as_failure_or_success(worker):
    job = {
        "id": "job-unknown",
        "url": "https://www.avito.ru/item/123",
    }
    parsed = {
        "source": "avito",
        "title": "Listing",
        "photos": [],
    }

    with (
        patch.object(worker, "parse_avito_listing", return_value=parsed),
        patch.object(
            worker,
            "post",
            return_value={
                "status": "unknown",
                "delivery_state": "unknown",
            },
        ) as post,
    ):
        worker.process_job(job)

    post.assert_called_once_with(
        "/worker/complete/job-unknown",
        {"result": parsed},
        log_response=True,
    )
