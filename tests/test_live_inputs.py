"""Testy danych na żywo: id z linku, odrzucanie meczów innych niż w zbiorze, braki w odpowiedzi API i zgodność
z danymi z bazy. Bez sieci, odpowiedzi API są sztuczne."""
import pytest

from src.features.db_inputs import CONTEXT_COLUMNS, HISTORY_COLUMNS
from src.features.feature_row import build_feature_row
from src.ml import live_inputs
from src.ml.live_inputs import collect_live_inputs, extract_match_id

START = 1_800_000_000
DAY = 86400
MATCH_ID = "1-01234567-89ab-cdef-0123-456789abcdef"
F1 = [f"a{i}" for i in range(5)]
F2 = [f"b{i}" for i in range(5)]


def match_details(**changes) -> dict:
    """Odpowiedź /matches/{id} dla meczu w trakcie, po wyborze mapy. W changes są pola do podmiany."""
    def team(ids, rating):
        return {"name": f"team_{ids[0]}", "stats": {"rating": rating, "winProbability": 0.5},
                "roster": [{"player_id": pid, "nickname": pid, "membership": "premium", "game_skill_level": 7}
                           for pid in ids]}
    details = {"match_id": MATCH_ID, "game": "cs2", "status": "ONGOING", "best_of": 1,
               "competition_type": "matchmaking", "started_at": START,
               "competition_name": "Europe 5v5 Queue",
               "voting": {"map": {"pick": ["de_mirage"]}},
               "teams": {"faction1": team(F1, 2000), "faction2": team(F2, 1950)}}
    details.update(changes)
    return details


def stats_response(player_id: str) -> dict:
    """/players/{id}/games/cs2/stats: 6 gier sprzed meczu i jedna po starcie. Liczby jako tekst, czas w ms."""
    def game(number, finished_at):
        return {"stats": {"Match Id": f"g{number}", "Match Finished At": finished_at * 1000, "Game Mode": "5v5",
                          "Map": "de_mirage" if number % 2 else "de_nuke", "Rounds": "22", "Result": str(number % 2),
                          "Final Score": "13" if number % 2 else "9", "Kills": "18", "Deaths": "15", "Assists": "4",
                          "K/D Ratio": f"1.{number}", "K/R Ratio": "0.82", "ADR": f"8{number}.5",
                          "Headshots %": "45", "MVPs": "3", "Triple Kills": "1", "Quadro Kills": "0",
                          "Penta Kills": "0"}}
    return {"items": [game(9, START + 60)] + [game(n, START - n * 7200) for n in range(1, 7)]}


def history_response(player_id: str) -> dict:
    """/players/{id}/history: te same gry ze składami, ukryty poziom jako 0, czas w sekundach."""
    team, rivals = (F1, F2) if player_id in F1 else (F2, F1)
    def game(number, finished_at):
        return {"match_id": f"g{number}", "status": "finished", "game_mode": "5v5", "finished_at": finished_at,
                "results": {"winner": "faction1" if number % 2 else "faction2"},
                "teams": {"faction1": {"players": [{"player_id": pid, "skill_level": 7} for pid in team]},
                          "faction2": {"players": [{"player_id": pid, "skill_level": 8 if i else 0}
                                                   for i, pid in enumerate(rivals)]}}}
    return {"items": [game(9, START + 60)] + [game(n, START - n * 7200) for n in range(1, 7)]
                     + [game(40, START - 40 * DAY)]}


def lifetime_response(player_id: str) -> dict:
    """/players/{id}/stats/cs2: sumy z kariery jako tekst."""
    sums = {"Matches": "100", "Wins": "52", "Rounds": "2200", "Kills": "1700", "Total Damage": "176000",
            "Total Rounds with extended stats": "2200"}
    career = dict(sums, **{"Total Kills with extended stats": "1700", "Total 1v1 Count": "90", "Total 1v1 Wins": "34",
                           "Total 1v2 Count": "95", "Total 1v2 Wins": "20", "Total Entry Count": "430",
                           "Total Entry Wins": "215", "Total Utility Count": "740", "Total Utility Damage": "8300",
                           "Total Enemies Flashed": "560", "Total Sniper Kills": "170"})
    return {"lifetime": career, "segments": [{"type": "Map", "mode": "5v5", "label": "Mirage", "stats": sums}]}


def profile_response(player_id: str) -> dict:
    return {"player_id": player_id, "nickname": player_id, "country": "pl", "activated_at": "2020-03-31T17:45:26.664Z"}


@pytest.fixture
def fake_api(monkeypatch):
    """Podmienia klienta API na sztuczne odpowiedzi. Zwraca funkcję, która ustawia odpowiedź dla meczu."""
    monkeypatch.setattr(live_inputs.api, "get_player_match_stats", lambda pid, **_: stats_response(pid))
    monkeypatch.setattr(live_inputs.api, "get_player_history", lambda pid, **_: history_response(pid))
    monkeypatch.setattr(live_inputs.api, "get_player_by_player_id", profile_response)
    monkeypatch.setattr(live_inputs.api, "get_player_lifetime_stats", lifetime_response)

    def set_match(details):
        monkeypatch.setattr(live_inputs.api, "get_match_details", lambda match_id: details)
    return set_match


@pytest.mark.parametrize("text", [
    MATCH_ID,
    f"https://www.faceit.com/pl/cs2/room/{MATCH_ID}",
    f"https://www.faceit.com/en/cs2/room/{MATCH_ID}/scoreboard?ref=share",
    f"  {MATCH_ID}\n",
])
def test_extract_match_id_from_link_or_id(text):
    """Testuje wyciąganie id (z samego id, z linku, z linku z końcówką i ze spacjami wokół)."""
    assert extract_match_id(text) == MATCH_ID


@pytest.mark.parametrize("text", [
    "",
    "https://www.faceit.com/pl/players/Marazo",
    "1-abcd",                                       # ucięte id
    "01234567-89ab-cdef-0123-456789abcdef",         # id gracza, bez przedrostka meczu
])
def test_extract_match_id_rejects_other_text(text):
    """Testuje odrzucanie tekstu bez id meczu (ValueError zamiast zapytania do API o zły adres)."""
    with pytest.raises(ValueError, match="Nie ma id meczu"):
        extract_match_id(text)


def test_collect_live_inputs_active_match(fake_api):
    """Testuje mecz w trakcie (komplet danych 10 graczy, tylko gry sprzed startu i z okna 28 dni)."""
    # Arrange
    fake_api(match_details())

    # Act
    inputs, picked = collect_live_inputs(MATCH_ID)

    # Assert
    assert picked == "de_mirage"
    assert inputs["lobby"]["started_at"] == START
    assert [p["player_id"] for p in inputs["players"]] == F1 + F2
    assert all(p["lifetime"]["career"]["Matches"] == 100 for p in inputs["players"])
    newest_first = [f"g{n}" for n in range(1, 7)]   # bez g9 (po starcie), a w /history także bez g40 (40 dni temu)
    assert all([g["match_id"] for g in games] == newest_first for games in inputs["histories"].values())
    assert all([g["match_id"] for g in games] == newest_first for games in inputs["contexts"].values())


def test_collect_live_inputs_before_start_uses_current_time(fake_api, monkeypatch):
    """Testuje mecz przed startem (API nie podaje started_at, więc granicą czasu jest chwila pobrania)."""
    # Arrange
    details = match_details(status="READY")
    del details["started_at"]
    fake_api(details)
    monkeypatch.setattr(live_inputs.time, "time", lambda: START + 90.7)

    # Act
    inputs, _ = collect_live_inputs(MATCH_ID)

    # Assert
    assert inputs["lobby"]["started_at"] == START + 90
    assert inputs["histories"]["a0"][0]["match_id"] == "g9"   # skończyła się minutę po START, czyli przed pobraniem


@pytest.mark.parametrize("changes, reason", [
    ({"status": "FINISHED"}, "zakończony lub przerwany"),
    ({"status": "CANCELLED"}, "zakończony lub przerwany"),
    ({"status": "ABORTED"}, "zakończony lub przerwany"),
    ({"game": "csgo"}, "nie jest z CS2"),
    ({"competition_name": "SEA 5V5 Queue"}, "z kolejki"),
    ({"best_of": 3}, "nie jest BO1 z matchmakingu"),
    ({"competition_type": "championship"}, "nie jest BO1 z matchmakingu"),   # mecz ligowy rozgrywany jako BO1
])
def test_collect_live_inputs_rejects_match_outside_dataset(fake_api, changes, reason):
    """Testuje odrzucanie meczów, na jakich model się nie uczył (z powodem w komunikacie)."""
    fake_api(match_details(**changes))
    with pytest.raises(ValueError, match=reason):
        collect_live_inputs(MATCH_ID)


def test_collect_live_inputs_rejects_4v5(fake_api):
    """Testuje niepełny skład (średnie drużyny z 4 graczy nie odpowiadają temu, co widział model)."""
    # Arrange
    details = match_details()
    details["teams"]["faction1"]["roster"].pop()
    fake_api(details)

    # Act & Assert
    with pytest.raises(ValueError, match="5 na 5 \\(4 na 5\\)"):
        collect_live_inputs(MATCH_ID)


def test_collect_live_inputs_unknown_match(fake_api):
    """Testuje mecz, którego API nie zna (klient zwraca None przy 404)."""
    fake_api(None)
    with pytest.raises(ValueError, match="API nie zwróciło meczu"):
        collect_live_inputs(MATCH_ID)


@pytest.mark.parametrize("voting", ["brak pola", None, {}, {"map": None}, {"map": {"pick": None}}, {"map": {"pick": []}}])
def test_collect_live_inputs_without_picked_map(fake_api, voting):
    """Testuje fazę banów (brak wybranej mapy w każdej postaci daje None, a nie błąd)."""
    # Arrange
    details = match_details(voting=voting)
    if voting == "brak pola":
        del details["voting"]
    fake_api(details)

    # Act
    inputs, picked = collect_live_inputs(MATCH_ID)

    # Assert
    assert picked is None
    assert len(inputs["players"]) == 10


@pytest.mark.parametrize("stats", ["brak pola", None, {}])
def test_collect_live_inputs_without_team_stats(fake_api, stats):
    """Testuje brak statystyk drużyn (rating None, a różnica ratingu pusta zamiast zera)."""
    # Arrange
    details = match_details()
    for team in details["teams"].values():
        team["stats"] = stats
        if stats == "brak pola":
            del team["stats"]
    fake_api(details)

    # Act
    inputs, _ = collect_live_inputs(MATCH_ID)
    row = build_feature_row(**inputs, map_name="de_mirage")

    # Assert
    assert inputs["lobby"]["f1_rating"] is None and inputs["lobby"]["f2_rating"] is None
    assert row["rating_diff"] is None and row["rating_avg"] is None


def test_collect_live_inputs_new_player(fake_api, monkeypatch):
    """Testuje nowego gracza (pusta lista gier, a z pozostałych endpointów brak odpowiedzi to nie błąd)."""
    # Arrange
    fake_api(match_details())
    for name, answer, for_new in (("get_player_match_stats", stats_response, {"items": []}),
                                  ("get_player_history", history_response, None),
                                  ("get_player_by_player_id", profile_response, None),
                                  ("get_player_lifetime_stats", lifetime_response, None)):
        monkeypatch.setattr(live_inputs.api, name, lambda pid, answer=answer, for_new=for_new, **_:
                            for_new if pid == "a0" else answer(pid))

    # Act
    inputs, _ = collect_live_inputs(MATCH_ID)
    row = build_feature_row(**inputs, map_name="de_mirage")

    # Assert
    new = inputs["players"][0]
    assert inputs["histories"]["a0"] == [] and inputs["contexts"]["a0"] == []
    assert new["lifetime"] is None and new["country"] is None and new["activated_at"] is None
    assert row["hist_players_diff"] == -1


def test_collect_live_inputs_stats_error_is_not_a_new_player(fake_api, monkeypatch):
    """Testuje błąd API przy statystykach (None to nie nowy gracz, więc zamiast zaniżonej szansy jest komunikat)."""
    fake_api(match_details())
    monkeypatch.setattr(live_inputs.api, "get_player_match_stats",
                        lambda pid, **_: None if pid == "b3" else stats_response(pid))
    with pytest.raises(ValueError, match="statystyk gracza b3"):
        collect_live_inputs(MATCH_ID)


def test_live_games_have_all_database_columns(fake_api):
    """Testuje zgodność z bazą (gry z API mają wszystkie pola, które db_inputs.py czyta z tabel)."""
    # Arrange
    fake_api(match_details())

    # Act
    inputs, _ = collect_live_inputs(MATCH_ID)

    # Assert
    assert set(HISTORY_COLUMNS) <= set(inputs["histories"]["a0"][0])
    assert set(CONTEXT_COLUMNS) <= set(inputs["contexts"]["a0"][0])
    newest = inputs["histories"]["a0"][0]
    assert newest["finished_at"] == START - 7200          # sekundy jak w bazie, chociaż /stats podaje milisekundy
    assert newest["kd_ratio"] == 1.1 and newest["rounds"] == 22   # liczby, chociaż API podaje tekst


def test_time_limits_in_units_of_each_endpoint(fake_api, monkeypatch):
    """Testuje jednostki czasu w zapytaniach (/stats przyjmuje milisekundy, a /history sekundy i okno 28 dni)."""
    # Arrange
    fake_api(match_details())
    asked = {}
    def save(name, answer):
        def endpoint(pid, **params):
            asked[name] = params
            return answer(pid)
        return endpoint
    monkeypatch.setattr(live_inputs.api, "get_player_match_stats", save("stats", stats_response))
    monkeypatch.setattr(live_inputs.api, "get_player_history", save("history", history_response))

    # Act
    collect_live_inputs(MATCH_ID)

    # Assert
    assert asked["stats"] == {"limit": 30, "to_timestamp": START * 1000}
    assert asked["history"] == {"limit": 30, "from_timestamp": START - 28 * DAY, "to_timestamp": START}
