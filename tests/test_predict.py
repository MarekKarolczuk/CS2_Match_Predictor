"""Testy predykcji jednego meczu: szanse na mapach, powody, próg wyrównanego meczu i komunikaty w konsoli."""
import joblib
import numpy as np
import pandas as pd
import pytest

from src.features.dataset_settings import ACTIVE_MAP_POOL
from src.ml import predict
from src.ml.model import SymmetricLR
from src.ml.predict import Predictor, favourite, verdict

START = 1_800_000_000
LINK = "https://www.faceit.com/pl/cs2/room/1-01234567-89ab-cdef-0123-456789abcdef"


def match_inputs(f1_rating: int = 2000, f2_rating: int = 1900) -> dict:
    """Mecz w postaci z db_inputs.py i live_inputs.py. faction1 wygrywa na Mirage, faction2 na Nuke."""
    def lifetime(mirage_wins, nuke_wins):
        def on_map(wins):
            return {"Matches": 50.0, "Wins": float(wins), "Rounds": 1100.0, "Kills": 800.0, "Total Damage": 85000.0,
                    "Total Rounds with extended stats": 1100.0}
        career = dict.fromkeys(["Total 1v1 Count", "Total 1v1 Wins", "Total 1v2 Count", "Total 1v2 Wins",
                                "Total Entry Count", "Total Entry Wins", "Total Utility Count", "Total Utility Damage",
                                "Total Enemies Flashed", "Total Sniper Kills"], 100.0)
        career.update({"Matches": 100.0, "Total Rounds with extended stats": 2200.0,
                       "Total Kills with extended stats": 1600.0, "Total Damage": 170000.0})
        return {"career": career, "maps": {"mirage": on_map(mirage_wins), "nuke": on_map(nuke_wins)}}

    players = [{"player_id": f"{team}-{i}", "team": team, "skill_level": 8, "membership": "free", "country": "pl",
                "activated_at": START - 10**8, "lifetime": lifetime(*wins)}
               for team, wins in (("faction1", (40, 10)), ("faction2", (10, 40))) for i in range(5)]
    return {"lobby": {"f1_rating": f1_rating, "f2_rating": f2_rating, "started_at": START},
            "players": players, "histories": {}, "contexts": {}}


def swapped(inputs: dict) -> dict:
    """Ten sam mecz z drużynami zamienionymi miejscami."""
    other = {"faction1": "faction2", "faction2": "faction1"}
    lobby = inputs["lobby"]
    return dict(inputs, lobby=dict(lobby, f1_rating=lobby["f2_rating"], f2_rating=lobby["f1_rating"]),
                players=[dict(p, team=other[p["team"]]) for p in inputs["players"]])


@pytest.fixture
def predictor(tmp_path):
    """Predictor z małym modelem na 3 kolumnach, zapisanym w folderze testu (prawdziwy model zostaje nietknięty)."""
    rng = np.random.default_rng(0)
    X = pd.DataFrame({"rating_diff": rng.normal(scale=50, size=600), "map_life_winrate_diff": rng.normal(scale=0.1, size=600),
                      "form30_kd_diff": rng.normal(scale=0.2, size=600)})
    y = (X["rating_diff"] / 50 + X["map_life_winrate_diff"] / 0.1 + rng.normal(size=600) > 0).astype(int)
    path = tmp_path / "model.joblib"
    joblib.dump({"model": SymmetricLR(c=1).fit(X, y), "columns": list(X.columns), "holdout": None,
                 "trained_until": "2026-11-29 09:20"}, path)
    return Predictor(path)


def test_ban_phase_all_maps_from_best(predictor):
    """Testuje fazę banów (szansa na każdej z 7 map, od najlepszej dla faction1)."""
    # Act
    chances = predictor.ban_phase(match_inputs())

    # Assert
    assert sorted(chances.index) == sorted(ACTIVE_MAP_POOL)
    assert chances.is_monotonic_decreasing
    assert chances.index[0] == "de_mirage" and chances.index[-1] == "de_nuke"
    assert chances.between(0, 1).all()


def test_chance_equals_ban_phase_for_same_map(predictor):
    """Testuje zgodność (szansa po wyborze mapy jest ta sama, którą było widać przy niej w fazie banów)."""
    inputs = match_inputs()
    assert predictor.chance(inputs, "de_nuke") == pytest.approx(predictor.ban_phase(inputs)["de_nuke"])


def test_chance_after_swapping_teams_adds_up_to_one(predictor):
    """Testuje symetrię od danych meczu do szansy (zamiana drużyn miejscami daje 1 - p na każdej mapie)."""
    inputs = match_inputs()
    for map_name in ACTIVE_MAP_POOL:
        assert predictor.chance(inputs, map_name) + predictor.chance(swapped(inputs), map_name) == pytest.approx(1)


def test_reasons_strongest_first_with_sign(predictor):
    """Testuje powody (najmocniejszy pierwszy, plus za faction1, minus za faction2)."""
    # Act
    reasons = predictor.reasons(match_inputs(f1_rating=2000, f2_rating=1990), "de_nuke", top=2)

    # Assert
    assert list(reasons.index) == ["map_life_winrate_diff", "rating_diff"]
    assert reasons["map_life_winrate_diff"] < 0 < reasons["rating_diff"]


def test_predictor_missing_rating_is_not_an_error(predictor):
    """Testuje brak ratingu w odpowiedzi API (kolumna nie daje wtedy przewagi żadnej drużynie)."""
    # Arrange
    inputs = match_inputs(f1_rating=None, f2_rating=None)

    # Act
    reasons = predictor.reasons(inputs, "de_mirage", top=3)

    # Assert
    assert reasons["rating_diff"] == pytest.approx(0)
    assert 0.5 < predictor.chance(inputs, "de_mirage") < 1


def test_favourite_even_between_45_and_55_percent():
    """Testuje próg wyrównanego meczu (45% i 55% to jeszcze remis, dalej jest faworyt)."""
    assert [favourite(p) for p in (0.45, 0.5, 0.55)] == ["wyrównany"] * 3
    assert favourite(0.551) == "faction1"
    assert favourite(0.449) == "faction2"


def test_verdict_uses_team_names():
    """Testuje zdanie z faworytem (z nazwą drużyny, a bez nazw z faction1 lub faction2)."""
    names = {"faction1": "team_a", "faction2": "team_b"}
    assert verdict(0.62, names) == "faworyt: team_a"
    assert verdict(0.38) == "faworyt: faction2"
    assert verdict(0.5, names) == "mecz wyrównany"


def test_main_prints_labels_for_link(predictor, monkeypatch, capsys):
    """Testuje wydruk w konsoli (przyjmuje cały link, a powody mają czytelne nazwy zamiast nazw kolumn)."""
    # Arrange
    asked = []
    monkeypatch.setattr(predict, "Predictor", lambda: predictor)
    monkeypatch.setattr(predict, "collect_live_inputs", lambda match_id: (asked.append(match_id), (match_inputs(), "de_mirage"))[1])
    monkeypatch.setattr("sys.argv", ["predict", LINK])

    # Act
    predict.main()
    printed = capsys.readouterr().out

    # Assert
    assert asked == [LINK.rsplit("/", 1)[1]]
    assert "wygrane na tej mapie (kariera)" in printed
    assert "map_life_winrate_diff" not in printed


@pytest.mark.parametrize("argument, reason", [("to nie link", "Nie ma id meczu"), (LINK, "mecz zakończony")])
def test_main_shows_reason_instead_of_traceback(monkeypatch, argument, reason):
    """Testuje zły link i odrzucony mecz (program kończy się jednym zdaniem z powodem)."""
    # Arrange
    def rejected(match_id):
        raise ValueError("mecz zakończony")
    monkeypatch.setattr(predict, "Predictor", lambda: None)
    monkeypatch.setattr(predict, "collect_live_inputs", rejected)
    monkeypatch.setattr("sys.argv", ["predict", argument])

    # Act & Assert
    with pytest.raises(SystemExit, match=reason):
        predict.main()
