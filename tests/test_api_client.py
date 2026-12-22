"""Ponawianie zapytań w _make_request bez sieci i bez czekania."""
from unittest.mock import MagicMock, patch

from src.collect.faceit_api_client import _make_request

URL = "https://open.faceit.com/data/v4/test"


def response(status: int) -> MagicMock:
    mock = MagicMock(status_code=status)
    mock.json.return_value = {"ok": True}
    return mock


@patch("src.collect.faceit_api_client.time.sleep")
@patch("src.collect.faceit_api_client.requests.get")
def test_make_request_retries_after_429(mock_get, mock_sleep):
    mock_get.side_effect = [response(429), response(200)]

    assert _make_request(URL) == {"ok": True}
    assert mock_get.call_count == 2


@patch("src.collect.faceit_api_client.time.sleep")
@patch("src.collect.faceit_api_client.requests.get")
def test_make_request_gives_up_after_3_server_errors(mock_get, mock_sleep):
    mock_get.return_value = response(500)

    assert _make_request(URL) is None
    assert mock_get.call_count == 3
