import json
from dataclasses import FrozenInstanceError
from pathlib import Path
import pytest
from src.etl.parsers import parse_roster, parse_match_details, MatchRoster

FIXTURES_DIR = Path(__file__).parent / "test_data"


@pytest.fixture
def match_details():
    """Wczytuje odpowiedź endpointu get_match_details(match_id)."""
    with open(FIXTURES_DIR / "5_match_details.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def player_history():
    """Wczytuje odpowiedź endpointu get_player_history(player_id)."""
    with open(FIXTURES_DIR / "4_player_history.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def match_stats():
    """Wczytuje odpowiedź endpointu get_match_stats(match_id)."""
    with open(FIXTURES_DIR / "6_match_stats.json", encoding="utf-8") as f:
        return json.load(f)


def test_immutability_of_dataclass():
    """Weryfikuje, czy dataclass z flagą frozen=True uniemożliwia mutację danych po utworzeniu."""
    # Arrange: Tworzy instancję rekordu z początkowymi parametrami
    entry = MatchRoster(
        match_id="14",
        player_id="12314",
        nickname="Malen",
        team="faction1",
        skill_level=10,
        membership="premium",
        is_leader=1,
    )

    # Act & Assert: Próba modyfikacji atrybutu musi natychmiast rzucić FrozenInstanceError
    with pytest.raises(FrozenInstanceError):
        entry.skill_level = 9


def test_parse_roster_extracts_all_players(match_details):
    """Testuje ekstrakcję obu 5-osobowych składów i wyznaczanie liderów drużyn."""
    # Act: Parsowanie składu z dostarczonego fixture'a
    roster = parse_roster(match_details)

    # Assert: Weryfikacja łącznej liczby graczy, równego podziału 5v5 i obecności 1 lidera na team
    assert len(roster) == 10
    f1_roster = [p for p in roster if p.team == "faction1"]
    f2_roster = [p for p in roster if p.team == "faction2"]

    assert len(f1_roster) == 5
    assert len(f2_roster) == 5
    assert sum(p.is_leader for p in f1_roster) == 1
    assert sum(p.is_leader for p in f2_roster) == 1


def test_parse_match_details_calculates_skills_correctly(match_details, player_history, match_stats):
    """Testuje agregację poziomów frakcji (obejście zer z API) oraz flagi premade."""
    # Arrange: Przygotowanie pojedynczego elementu historii gracza jako źródła trybu gry
    history_item = player_history["items"][0]

    # Act: Połączenie danych z trzech źródeł w jeden obiekt CollectedMatch
    match = parse_match_details(match_details, history_item, match_stats)

    # Assert: Sprawdzenie poprawności identyfikatorów, wyliczonych poziomów i flag premade
    assert match.match_id == match_details["match_id"]
    assert match.game_mode == "5v5"
    assert match.winner_team in ("faction1", "faction2")

    # Weryfikacja obejścia problemu zafałszowanych zer w API FACEIT
    assert match.f1_avg_skill_level is not None
    assert match.f1_avg_skill_level > 0
    assert match.f2_avg_skill_level is not None
    assert match.f2_avg_skill_level > 0

    # Sprawdzenie binarnego formatu flag premade (0 lub 1 pod bazę SQLite)
    assert match.f1_premade in (0, 1)
    assert match.f2_premade in (0, 1)