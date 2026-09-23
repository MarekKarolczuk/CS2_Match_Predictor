from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import pytest
from src.etl.parsers import (
    MatchRoster,
    _parse_iso_to_unix,
    _safe_float,
    _safe_int,
    parse_match_details,
    parse_player_match_stats,
    parse_player_profile,
    parse_roster,
)

FIXTURES_DIR = Path(__file__).parent / "test_data"


# ==============================================================================
# 1. FIXTURE'Y (Odpowiedzi API FACEIT)
# ==============================================================================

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


# ==============================================================================
# 2. TESTY FUNKCJI POMOCNICZYCH (_safe_int, _safe_float, ISO)
# ==============================================================================

@pytest.mark.parametrize(
    ("val", "default", "expected"),
    [
        ("13", None, 13),
        ("13.0", None, 13),
        (13, None, 13),
        (None, None, None),
        ("abc", None, None),
        ("abc", 0, 0),
        (None, 0, 0),
    ],
)
def test_safe_int(val, default, expected):
    # Act & Assert
    assert _safe_int(val, default=default) == expected


@pytest.mark.parametrize(
    ("val", "expected"),
    [
        ("48.5%", 48.5),
        (" 1.25 ", 1.25),
        (10.5, 10.5),
        (None, None),
        ("invalid", None),
    ],
)
def test_safe_float(val, expected):
    # Act & Assert
    assert _safe_float(val) == expected


def test_parse_iso_to_unix():
    # Act & Assert
    assert _parse_iso_to_unix("2024-01-01T00:00:00.000Z") == 1704067200
    assert _parse_iso_to_unix(None) is None
    assert _parse_iso_to_unix("niepoprawna_data") is None


# ==============================================================================
# 3. TESTY STRUKTUR DANYCH I ROSTERA (parse_roster)
# ==============================================================================

def test_immutability_of_dataclass():
    """Weryfikuje niezmienność obiektów dataclass z flagą frozen=True."""
    # Arrange
    entry = MatchRoster(
        match_id="m1",
        player_id="p1",
        nickname="Player",
        team="faction1",
        skill_level=10,
        membership="premium",
        is_leader=1,
    )

    # Act & Assert
    with pytest.raises(FrozenInstanceError):
        entry.skill_level = 9


def test_parse_roster_extracts_all_players(match_details):
    """Testuje ekstrakcję 10 graczy, podział 5v5 i obecność dokładnie jednego lidera na frakcję."""
    # Act
    roster = parse_roster(match_details)

    # Assert
    assert len(roster) == 10
    f1_roster = [p for p in roster if p.team == "faction1"]
    f2_roster = [p for p in roster if p.team == "faction2"]

    assert len(f1_roster) == 5
    assert len(f2_roster) == 5
    assert sum(p.is_leader for p in f1_roster) == 1
    assert sum(p.is_leader for p in f2_roster) == 1


# ==============================================================================
# 4. TESTY METADANYCH MECZU (parse_match_details)
# ==============================================================================

def test_parse_match_details_fixture_contract(match_details, player_history, match_stats):
    """Weryfikuje konkretne wartości wyekstrahowane z rzeczywistego fixture'a meczu."""
    # Arrange
    history_item = player_history["items"][0]

    # Act
    match = parse_match_details(match_details, history_item, match_stats)

    # Assert: Ścisłe wartości z fixture'a zamiast luźnych asercji 'in (...)'
    assert match.match_id == match_details["match_id"]
    assert match.game_mode == "5v5"
    assert match.winner_team == "faction1"
    assert match.f1_premade == 0
    assert match.f2_premade == 0

    # Polisa ubezpieczeniowa: upewniamy się, że surowy JSON to wierna kopia
    assert json.loads(match.raw_json) == match_details
    assert match.raw_stats_json is not None


def test_parse_match_details_filters_uncalibrated_skill_zeros():
    """Weryfikuje eliminację zer i None: [10, 0, 8, None, 6] musi dać średnią 8.0, a nie 4.8."""
    # Arrange: Syntetyczny mecz z jednym graczem z poziomem 0 (nieskalibrowany) i jednym None
    synthetic_details = {
        "match_id": "synth_m1",
        "started_at": 1700000000,
        "finished_at": 1700002000,
        "voting": {"map": {"pick": ["de_mirage"]}},
        "results": {"winner": "faction1", "score": {"faction1": 13, "faction2": 8}},
        "teams": {
            "faction1": {
                "faction_id": "f1",
                "stats": {"winProbability": 0.6},
                "roster": [
                    {"player_id": "p1", "game_skill_level": 10},
                    {"player_id": "p2", "game_skill_level": 0},     # do odrzucenia
                    {"player_id": "p3", "game_skill_level": 8},
                    {"player_id": "p4", "game_skill_level": None},  # do odrzucenia
                    {"player_id": "p5", "game_skill_level": 6},
                ],
            },
            "faction2": {
                "faction_id": "f2",
                "stats": {"winProbability": 0.4},
                "roster": [{"player_id": "p6", "game_skill_level": 5}],
            },
        },
    }

    # Act
    match = parse_match_details(synthetic_details)

    # Assert: Średnia = (10 + 8 + 6) / 3 = 8.0
    assert match.f1_avg_skill_level == 8.0
    assert match.f1_min_skill_level == 6
    assert match.f1_max_skill_level == 10


@pytest.mark.parametrize("invalid_winner", ["unknown", "draw", None, ""])
def test_parse_match_details_rejects_invalid_winner(invalid_winner):
    """Weryfikuje fail-fast: parser odrzuca mecze bez jednoznacznego zwycięzcy zgodnego z CHECK."""
    # Arrange
    corrupted_details = {
        "match_id": "test_m1",
        "started_at": 1700000000,
        "finished_at": 1700002000,
        "results": {"winner": invalid_winner, "score": {"faction1": 13, "faction2": 10}},
        "teams": {},
    }

    # Act & Assert
    with pytest.raises(ValueError, match="nieprawidłowego zwycięzcę"):
        parse_match_details(corrupted_details)


def test_parse_match_details_rejects_missing_score():
    """Weryfikuje fail-fast: brak wyników rund rzuca błąd zamiast fałszować dane zerami."""
    # Arrange
    details_without_score = {
        "match_id": "test_m2",
        "started_at": 1700000000,
        "finished_at": 1700002000,
        "results": {"winner": "faction1"},
        "teams": {},
    }

    # Act & Assert
    with pytest.raises(ValueError, match="nie posiada kompletnej punktacji"):
        parse_match_details(details_without_score)


# ==============================================================================
# 5. TESTY STATYSTYK ZAWODNIKÓW (parse_player_match_stats)
# ==============================================================================

def test_parse_player_match_stats_full_fixture(match_stats, match_details):
    """Testuje wyliczenie score_diff (+3 / -3) oraz pobranie historycznego skill_level."""
    # Act
    players = parse_player_match_stats(match_stats, match_details)

    # Assert
    assert len(players) == 10
    f1_players = [p for p in players if p.team == "faction1"]
    f2_players = [p for p in players if p.team == "faction2"]

    assert len(f1_players) == 5
    assert len(f2_players) == 5
    assert all(p.player_id for p in players)

    # Konkretne różnice rund z fixture'a meczu 13:10
    assert all(p.score_diff == 3 for p in f1_players)
    assert all(p.score_diff == -3 for p in f2_players)

    # Point-in-Time: każdy z 10 graczy w poprawnym fixture musi mieć znany skill_level
    assert all(p.skill_level is not None for p in players)


def test_parse_player_match_stats_order_independence(match_stats, match_details):
    """Weryfikuje, że team_mapping mapuje po team_id, a nie po pozycji na liście."""
    # Arrange: Odwracamy kolejność drużyn w obiekcie stats
    stats_reversed = json.loads(json.dumps(match_stats))
    stats_reversed["rounds"][0]["teams"] = stats_reversed["rounds"][0]["teams"][::-1]

    # Act
    players = parse_player_match_stats(stats_reversed, match_details)

    # Assert: Mimo odwróconej listy, wygrani gracze nadal muszą być przypisani do faction1
    f1_players = [p for p in players if p.team == "faction1"]
    assert len(f1_players) == 5
    assert all(p.result == 1 for p in f1_players)
    assert all(p.score_diff == 3 for p in f1_players)


def test_parse_player_match_stats_fallback_without_details(match_stats):
    """Testuje awaryjne mapowanie drużyn po indeksach (0 -> faction1, 1 -> faction2) przy braku details."""
    # Act
    players = parse_player_match_stats(match_stats, details=None)

    # Assert
    assert len(players) == 10
    assert len([p for p in players if p.team == "faction1"]) == 5
    assert len([p for p in players if p.team == "faction2"]) == 5
    assert all(p.skill_level is None for p in players)


def test_parse_player_match_stats_empty_rounds():
    """Weryfikuje bezpieczne zwrócenie pustej listy przy meczach pozbawionych rund."""
    # Act & Assert
    assert parse_player_match_stats({"rounds": []}) == []
    assert parse_player_match_stats({}) == []


# ==============================================================================
# 6. TESTY PROFILU GRACZA (parse_player_profile)
# ==============================================================================

def test_parse_player_profile_success():
    """Testuje transformację danych profilowych, snapshotów ELO oraz liczników meczów CS2."""
    # Arrange
    player_data = {
        "player_id": "player_uuid_123",
        "nickname": "TestSniper",
        "country": "pl",
        "activated_at": "2022-01-15T10:00:00.000Z",
        "games": {"cs2": {"skill_level": 10, "faceit_elo": 2300}},
    }
    lifetime = {
        "lifetime": {
            "Total Matches": "650",
            "Matches": "1500",
        }
    }
    fixed_timestamp = 1700000000

    # Act
    profile = parse_player_profile(player_data, lifetime, first_seen=fixed_timestamp)

    # Assert
    assert profile.player_id == "player_uuid_123"
    assert profile.nickname == "TestSniper"
    assert profile.skill_level == 10
    assert profile.elo == 2300
    assert profile.cs2_matches_count == 650
    assert profile.all_matches_count == 1500
    assert profile.first_seen == fixed_timestamp
    assert json.loads(profile.raw_json) == player_data


def test_parse_player_profile_none_lifetime():
    """Testuje tworzenie rekordu profilu przy braku zagregowanych statystyk (np. nowy gracz)."""
    # Arrange
    player_data = {"player_id": "p_new", "nickname": "Rookie"}

    # Act
    profile = parse_player_profile(player_data, lifetime_stats=None)

    # Assert
    assert profile.cs2_matches_count == 0
    assert profile.all_matches_count == 0
    assert profile.stats_json is None


def test_parse_player_profile_rejects_missing_player_id():
    """Weryfikuje fail-fast: profil gracza bez player_id rzuca błąd zamiast łamać klucz w SQLite."""
    # Arrange
    corrupted_player = {"nickname": "NoIdPlayer"}

    # Act & Assert
    with pytest.raises(ValueError, match="nie zawierają wymaganego klucza player_id"):
        parse_player_profile(corrupted_player)