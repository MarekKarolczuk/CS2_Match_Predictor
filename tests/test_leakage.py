"""Granica czasu: do cech wchodzi tylko to, co skończyło się przed startem meczu."""
from src.features.build_features import out_of_scope_reason
from src.features.context_features import context_before
from src.features.history_features import games_before
from src.features.lifetime_features import lifetime_before_match

START = 1_800_000_000


def game(match_id: str, seconds_from_start: int) -> dict:
    return {"match_id": match_id, "finished_at": START + seconds_from_start}


def snapshot_after(won: int) -> dict:
    """Migawka lifetime zrobiona po meczu. API podaje liczby jako tekst."""
    return {"lifetime": {"Matches": "101", "Current Win Streak": str(won),
                         "Total Rounds with extended stats": "2022",
                         "Total Kills with extended stats": "1520"},
            "maps": {"Mirage": {"Matches": "21", "Wins": str(10 + won), "Rounds": "422",
                                "Kills": "320", "Total Rounds with extended stats": "422"}}}


def test_games_before_strict_boundary():
    """Testuje ostrą granicę czasu (gra zakończona w chwili startu już nie wchodzi)."""
    # Arrange
    games = [game("t-1", -1), game("t", 0), game("t+1", 1)]

    # Act
    kept = games_before(games, START)

    # Assert
    assert [g["match_id"] for g in kept] == ["t-1"]


def test_games_before_keeps_30_newest():
    """Testuje limit historii (z 40 gier zostaje 30 najnowszych)."""
    # Arrange
    games = [game(f"g{i}", -60 * i) for i in range(1, 41)]   # g1 to najnowsza gra

    # Act
    kept = games_before(games, START)

    # Assert
    assert len(kept) == 30
    assert kept[0]["match_id"] == "g1"


def test_context_before_28_day_window():
    """Testuje okno kontekstu (bez tego meczu, bez gier późniejszych i starszych niż 28 dni)."""
    # Arrange
    games = [game("this", -1), game("fresh", -3600), game("old", -29 * 86400), game("later", 3600)]

    # Act
    kept = context_before(games, START, match_id="this")

    # Assert
    assert [g["match_id"] for g in kept] == ["fresh"]


def test_lifetime_before_match_same_for_win_and_loss():
    """Testuje, czy lifetime sprzed meczu wychodzi taki sam po wygranej i po przegranej."""
    # Arrange
    win = {"result": 1, "rounds": 22, "kills": 20}
    loss = {"result": 0, "rounds": 22, "kills": 20}

    # Act
    before_win, reason_win = lifetime_before_match(snapshot_after(1), win, "de_mirage")
    before_loss, reason_loss = lifetime_before_match(snapshot_after(0), loss, "de_mirage")

    # Assert
    assert reason_win == "ok"
    assert reason_loss == "ok"
    assert before_win == before_loss
    assert before_win["maps"]["mirage"]["Wins"] == 10


def test_snapshot_without_match_is_rejected():
    """Po wygranej seria 0 znaczy, że migawka jest sprzed meczu."""
    win = {"result": 1, "rounds": 22, "kills": 20}

    before, reason = lifetime_before_match(snapshot_after(0), win, "de_mirage")

    assert before is None
    assert reason == "migawka bez tego meczu"


def test_out_of_scope_reason():
    """O wejściu do zbioru decydują tylko kolejka i mapa, nigdy wynik."""
    assert out_of_scope_reason("Europe 5v5 Queue", "de_vertigo") is None
    assert out_of_scope_reason("Europe 5v5 Queue", "de_train") == "mapa: de_train"
    assert out_of_scope_reason("Super Match", "de_mirage") == "kolejka: Super Match"
