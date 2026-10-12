import pytest
from unittest.mock import patch, MagicMock
from src.collect.faceit_api_client import (
    _make_request,
    get_player_by_nickname,
    get_player_match_stats
)

@patch("src.collect.faceit_api_client.requests.get")
def test_make_request_success(mock_get):
    """Testuje poprawną odpowiedź z API (status 200)."""
    # ARRANGE: Tworzy sztuczną odpowiedź HTTP z kodem 200 i przykładowym słownikiem JSON
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"player_id": "07", "nickname": "james_bond"}
    mock_get.return_value = mock_response

    # Act
    result = _make_request("https://open.faceit.com/data/v4/test")

    # Assert
    assert result == {"player_id": "07", "nickname": "james_bond"}
    mock_get.assert_called_once()


@patch("src.collect.faceit_api_client.requests.get")
def test_make_request_not_found(mock_get):
    """Testuje obsługę błędu 404 (zwraca None)."""
    # Arrange
    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_get.return_value = mock_response

    # Act
    result = _make_request("https://open.faceit.com/data/v4/not-found")

    # Assert
    assert result is None


@patch("src.collect.faceit_api_client._make_request")
def test_get_player_by_nickname(mock_make_request):
    """Testuje, czy funkcja wrapper poprawnie buduje parametry zapytania."""
    # Act
    get_player_by_nickname("Marazo")

    # Assert
    mock_make_request.assert_called_once_with(
        "https://open.faceit.com/data/v4/players",
        params={"nickname": "Marazo", "game": "cs2"}
    )


def test_get_player_match_stats_validation_error():
    """Testuje walidację zakresu parametru 'limit' zgodnie z dokumentacją FACEIT."""
    # Act & Assert
    with pytest.raises(ValueError, match="Parametr 'limit' musi mieścić się w zakresie"):
        get_player_match_stats("some-id", limit=150)  # Za duża wartość (> 100)