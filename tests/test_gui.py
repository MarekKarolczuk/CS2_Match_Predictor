"""Testy GUI bez otwierania okna, sieci i bazy."""
import json
import re
from pathlib import Path

import pandas as pd
import pytest
import requests
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel

from src.db.parsers import parse_roster
from src.gui import main_window, map_images
from src.gui.main_window import STYLE, MatchLoader, describe_players, load_match
from src.gui.map_images import map_image, map_links
from src.gui.match_view import MatchResult, MatchView, Player, percents, reasons_chart

LINK = "https://www.faceit.com/pl/cs2/room/1-01234567-89ab-cdef-0123-456789abcdef"
MATCH_ID = LINK.rsplit("/", 1)[1]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def details() -> dict:
    """Prawdziwa odpowiedź API: 8 map w głosowaniu, wybrane Vertigo, jeden ukryty poziom."""
    path = Path(__file__).parent / "test_data" / "5_match_details.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def players(details) -> list[dict]:
    return [{"player_id": p.player_id, "team": p.team, "skill_level": p.skill_level, "lifetime": None}
            for p in parse_roster(details)]


class FakePredictor:
    def ban_phase(self, inputs):
        return pd.Series({"de_mirage": 0.61, "de_dust2": 0.52, "de_nuke": 0.42})

    def chance(self, inputs, map_name):
        return 0.55

    def reasons(self, inputs, map_name):
        return pd.Series({"form30_kd_diff": 0.3, "rating_diff": -0.1, "kd_std_diff": 0.0})


@pytest.fixture
def live_match(monkeypatch, details, players):
    """Podstawia dane meczu zamiast API i zapisuje zapytania o jego szczegóły."""
    asked = []
    inputs = {"lobby": {"f1_name": "lobby_a", "f2_name": None}, "players": players}

    def pick(map_name, answer=details):
        def get_match_details(match_id):
            asked.append(match_id)
            return answer
        monkeypatch.setattr(main_window, "collect_live_inputs", lambda match_id: (inputs, map_name))
        monkeypatch.setattr(main_window.api, "get_match_details", get_match_details)

    monkeypatch.setattr(main_window, "load_predictor", FakePredictor)
    return asked, pick


def image_response(status: int = 200, kind: str = "image/jpeg") -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.headers["Content-Type"] = kind
    response._content = b"obrazek"
    return response


def crowded_result() -> MatchResult:
    """Najdłuższe nazwy i nicki z bazy, długie opisy powodów i gracz z trzema rolami."""
    roles = ["Snajper", "Entry fragger", "Support"]
    team = [Player("MMMMWWWWMMMM", 10, roles, ["K/R", "ADR"], ["skuteczność otwarć"])] * 4
    team.append(Player("<b>nick</b>", None, [], [], []))
    maps = ["ancient", "anubis", "cache", "dust2", "inferno", "mirage", "nuke", "overpass"]
    return MatchResult(names=["ydinjateremastered", "plus20-min300kampe"], players=[team, team],
                       chances={f"de_{name}": 0.5 for name in maps}, picked="de_dust2",
                       reasons=[("procent ich meczów na tej mapie (cała kariera)", 0.4),
                                ("mecze na tej mapie (najmniej obyty gracz)", -0.2)],
                       links={}, times="Czas: dane meczu 9,51 s")


def test_map_links_from_match_details(details):
    # Act
    links = map_links(details)

    # Assert
    assert sorted(links) == ["de_ancient", "de_anubis", "de_cache", "de_dust2", "de_inferno", "de_mirage",
                             "de_nuke", "de_vertigo"]
    large = {e["class_name"]: e["image_lg"] for e in details["voting"]["map"]["entities"]}
    assert links == large


@pytest.mark.parametrize("missing", [{}, {"voting": None}, {"voting": {"map": None}},
                                     {"voting": {"map": {}}}])
def test_map_links_without_voting(missing):
    assert map_links(missing) == {}


def test_map_links_skip_name_with_path(details):
    """Bez sprawdzania nazwy obrazek zapisałby się poza data/cache/maps."""
    # Arrange
    details["voting"]["map"]["entities"][0]["class_name"] = "../../model"

    # Act
    links = map_links(details)

    # Assert
    assert len(links) == 7
    assert not any("/" in name for name in links)


def test_map_image_downloaded_only_once(monkeypatch, tmp_path):
    # Arrange
    asked = []

    def get(link, timeout):
        asked.append(link)
        return image_response()
    monkeypatch.setattr(map_images.requests, "get", get)

    # Act
    first = map_image("de_mirage", "https://obrazki/mirage.jpeg", tmp_path / "maps")
    second = map_image("de_mirage", "https://obrazki/mirage.jpeg", tmp_path / "maps")

    # Assert
    assert first == second == tmp_path / "maps" / "de_mirage.jpg"
    assert first.read_bytes() == b"obrazek"
    assert asked == ["https://obrazki/mirage.jpeg"]


@pytest.mark.parametrize("response", [image_response(status=404), image_response(kind="text/html"),
                                      requests.ConnectionError("brak internetu"),
                                      PermissionError("brak zapisu")])
def test_failed_image_leaves_no_file(monkeypatch, tmp_path, response):
    """Brak pliku oznacza nową próbę przy następnym meczu."""
    # Arrange
    def get(link, timeout):
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(map_images.requests, "get", get)

    # Act & Assert
    assert map_image("de_mirage", "https://obrazki/mirage.jpeg", tmp_path) is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("p, shown", [(0.617, (62, 38)), (0.5, (50, 50)), (0.504, (50, 50)),
                                      (0.345, (34, 66)), (0.999, (100, 0))])
def test_percents_always_add_up_to_100(p, shown):
    assert percents(p) == shown


def test_nicks_and_levels_from_match_details(details, players):
    # Act
    first, second = describe_players(players, details)

    # Assert
    assert [p.nick for p in first] == ["stav0s", "EzLoSe1", "JuljeT", "Rocceroo", "Marazo"]
    assert [p.level for p in first] == [8, 10, 7, 10, None]
    assert len(second) == 5


def test_load_match_after_map_pick(live_match):
    """Wybrana mapa spoza puli trafia na listę map w kolejności szans."""
    # Arrange
    asked, pick = live_match
    pick("de_vertigo")

    # Act
    result = load_match(LINK)

    # Assert
    assert result.picked == "de_vertigo"
    assert list(result.chances) == ["de_mirage", "de_vertigo", "de_dust2", "de_nuke"]
    assert result.reasons == [("K/D z 30 ostatnich gier", 0.3), ("rating drużyny (ELO)", -0.1)]
    assert re.fullmatch(r"Czas: dane meczu \d+,\d\d s, szanse dla 4 map \d+,\d{3} s, wyjaśnienie \d+,\d{3} s",
                        result.times)
    assert asked == [MATCH_ID]


def test_load_match_in_ban_phase(live_match):
    """Powody zależą od mapy, więc przed jej wyborem ich nie ma."""
    # Arrange
    _, pick = live_match
    pick(None)

    # Act
    result = load_match(LINK)

    # Assert
    assert result.picked is None
    assert list(result.chances) == ["de_mirage", "de_dust2", "de_nuke"]
    assert result.reasons == []
    assert "wyjaśnienie" not in result.times


def test_load_match_without_details_still_has_chances(live_match):
    """Nieudane drugie zapytanie zabiera tylko nicki i obrazki."""
    # Arrange
    _, pick = live_match
    pick("de_mirage", answer=None)

    # Act
    result = load_match(LINK)

    # Assert
    assert result.chances["de_mirage"] == 0.55
    assert result.names == ["lobby_a", "Drużyna 2"]
    assert result.links == {}
    assert [p.nick for p in result.players[0]] == ["nick nieznany"] * 5


@pytest.mark.parametrize("error, shown", [
    (ValueError("Mecz jest już zakończony"), "Mecz jest już zakończony"),
    (KeyError("teams"), "Nieoczekiwany błąd programu. Szczegóły są w konsoli."),
])
def test_loader_turns_error_into_message(monkeypatch, error, shown):
    """Wyjątek, który wyszedłby z wątku, zamknąłby cały program."""
    # Arrange
    def broken(link):
        raise error
    monkeypatch.setattr(main_window, "load_match", broken)
    messages, results = [], []
    loader = MatchLoader(LINK)
    loader.failed.connect(messages.append)
    loader.done.connect(results.append)

    # Act
    loader.run()

    # Assert
    assert messages == [shown]
    assert results == []


def test_wrong_link_is_rejected_before_loading_model(monkeypatch):
    # Arrange
    monkeypatch.setattr(main_window, "load_predictor", lambda: pytest.fail("model nie był potrzebny"))

    # Act & Assert
    with pytest.raises(ValueError, match="Nie ma id meczu"):
        load_match("to nie link")


@pytest.mark.parametrize("p, bigger, percent, score", [(0.42, "druga", ("42%", "58%"), "42 : 58"),
                                                       (0.504, "pierwsza", ("50%", "50%"), "50 : 50")])
def test_view_names_team_with_bigger_chance(app, p, bigger, percent, score):
    # Arrange
    result = crowded_result()
    result.names, result.chances = ["pierwsza", "druga"], {"de_dust2": p}

    # Act
    view = MatchView(result)

    # Assert
    assert view.findChild(QLabel, "note").text() == f"większa szansa: {bigger}"
    assert tuple(label.text() for label in view.findChildren(QLabel, "percent")) == percent
    assert re.sub("<[^>]+>", "", view.findChild(QLabel, "score").text()) == score


def test_view_in_ban_phase_has_no_percent_and_no_reasons(app):
    # Arrange
    result = crowded_result()
    result.picked, result.reasons = None, []

    # Act
    view = MatchView(result)

    # Assert
    assert view.findChild(QLabel, "title").text() == "Faza banów"
    assert view.findChildren(QLabel, "percent") == view.findChildren(QLabel, "reason") == []
    assert len(view.findChildren(QLabel, "score")) == 8


def test_reason_bar_points_to_the_team_it_helps(app):
    # Act
    grid = reasons_chart([("pomaga pierwszej", 0.3), ("pomaga drugiej", -0.1)])

    # Assert: lewa kolumna to 1, prawa to 3, a opis stoi po drugiej stronie osi niż pasek
    assert grid.itemAtPosition(1, 1).layout() is not None
    assert grid.itemAtPosition(1, 3).widget().text() == "pomaga pierwszej"
    assert grid.itemAtPosition(2, 3).layout() is not None
    assert grid.itemAtPosition(2, 1).widget().text() == "pomaga drugiej"


def test_crowded_view_fits_in_smallest_window(app):
    """Za szeroki widok ucinał prawą kolumnę graczy."""
    # Arrange
    view = MatchView(crowded_result())
    view.setStyleSheet(STYLE)

    # Act & Assert
    assert view.minimumSizeHint().width() < 1000


def test_nick_with_html_is_shown_as_plain_text(app):
    # Act
    view = MatchView(crowded_result())

    # Assert
    labels = [label for label in view.findChildren(QLabel) if "<b>" in label.text()]
    assert len(labels) == 2
    assert all(label.textFormat() == Qt.TextFormat.PlainText for label in labels)
