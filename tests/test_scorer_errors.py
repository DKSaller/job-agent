from unittest.mock import MagicMock

import pytest
from anthropic import AuthenticationError

from src.scorer import score_one


def test_bad_api_key_stops_immediately_without_retrying(cfg):
    fake_response = MagicMock()
    fake_response.status_code = 401
    fake_response.headers = {}
    error = AuthenticationError("invalid x-api-key", response=fake_response, body=None)

    client = MagicMock()
    client.messages.create.side_effect = error

    job = {
        "title": "Data Analyst",
        "company": "Acme",
        "location": "Nashville",
        "description": "Analyze data.",
    }

    with pytest.raises(RuntimeError, match="rejected the request"):
        score_one(client, "some-model", "resume text", job, cfg)

    assert client.messages.create.call_count == 1