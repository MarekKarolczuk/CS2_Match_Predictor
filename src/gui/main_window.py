"""Okno programu: pole na link do pokoju meczu, a pod nim wynik analizy."""
import logging
import time
from functools import cache

from PyQt6.QtCore import QObject, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton, QScrollArea,
                             QStackedWidget, QVBoxLayout, QWidget)

from src.collect import faceit_api_client as api
from src.db.parsers import parse_roster
from src.features.labels import label
from src.gui.map_images import ImageLoader, map_links
from src.gui.match_view import MatchResult, MatchView, Player
from src.ml.live_inputs import collect_live_inputs, extract_match_id
from src.ml.player_roles import player_roles, strong_and_weak
from src.ml.predict import Predictor
from src.paths import APP_MODEL_PATH, short_path

logger = logging.getLogger(__name__)

STYLE = """
* { font-family: "Segoe UI"; font-size: 13px; color: #E4E5E9; }
QMainWindow { background: #17181C; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QLineEdit { background: #1F2126; border: 1px solid #3A3C45; border-radius: 4px; padding: 8px 10px; }
QLineEdit:focus { border-color: #8E919C; }
QPushButton { background: #C9CBD1; color: #17181C; border: none; border-radius: 4px; padding: 9px 24px; }
QPushButton:hover { background: #DCDEE3; }
QPushButton:disabled { background: #3A3C45; color: #8E919C; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle { background: #3A3C45; border-radius: 4px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
#message { font-size: 16px; }
#team { font-size: 16px; font-weight: bold; }
#percent { font-size: 50px; font-weight: bold; }
#title { font-size: 32px; }
#note { color: #9A9DA8; }
#warning { color: #FF5500; }
#tile { border: 2px solid transparent; border-radius: 4px; }
#tile[picked="true"] { border-color: #C9CBD1; }
#mapName { background: rgba(0, 0, 0, 150); padding: 2px; }
#score { font-size: 16px; font-weight: bold; color: #8E919C; }
#reason { padding: 0 10px; }
#nick { font-size: 14px; font-weight: bold; }
#level { background: #2A2C34; border-radius: 4px; }
#skills { font-size: 12px; }
#times { font-size: 11px; color: #8E919C; }
"""


@cache
def load_predictor() -> Predictor:
    if not APP_MODEL_PATH.exists():
        raise FileNotFoundError(f"Nie ma pliku modelu: {short_path(APP_MODEL_PATH)}")
    return Predictor()


def describe_players(players: list[dict], details: dict) -> list[list[Player]]:
    nicks = {entry.player_id: entry.nickname for entry in parse_roster(details)}
    teams = {"faction1": [], "faction2": []}
    for p in players:
        level, lifetime = p["skill_level"], p["lifetime"]
        strong, weak = strong_and_weak(lifetime, level)
        nick = nicks.get(p["player_id"], "nick nieznany")
        teams[p["team"]].append(Player(nick, level, player_roles(lifetime, level), strong, weak))
    return list(teams.values())


def load_match(link: str) -> MatchResult:
    match_id = extract_match_id(link)
    predictor = load_predictor()

    start = time.perf_counter()
    inputs, picked = collect_live_inputs(match_id)
    # collect_live_inputs nie zwraca nicków ani linków do obrazków, stąd drugie zapytanie o ten sam mecz
    details = api.get_match_details(match_id) or {}
    times = [f"dane meczu {time.perf_counter() - start:.2f} s"]

    start = time.perf_counter()
    chances = predictor.ban_phase(inputs).to_dict()
    if picked:
        chances[picked] = predictor.chance(inputs, picked)  # mapa spoza puli też ma być na liście
    times.append(f"szanse dla {len(chances)} map {time.perf_counter() - start:.3f} s")

    reasons = []
    if picked:
        start = time.perf_counter()
        top = predictor.reasons(inputs, picked)
        reasons = [(label(column), value) for column, value in top.items() if value]
        times.append(f"wyjaśnienie {time.perf_counter() - start:.3f} s")

    lobby = inputs["lobby"]
    order = sorted(chances, key=chances.get, reverse=True)
    return MatchResult(names=[lobby["f1_name"] or "Drużyna 1", lobby["f2_name"] or "Drużyna 2"],
                       players=describe_players(inputs["players"], details),
                       chances={name: chances[name] for name in order},
                       missing=lobby.get("missing", 0),
                       picked=picked, reasons=reasons, links=map_links(details),
                       times="Czas: " + ", ".join(times).replace(".", ","))


class MatchLoader(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, link: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.link = link

    def run(self) -> None:
        try:
            self.done.emit(load_match(self.link))
        except (ValueError, FileNotFoundError) as error:
            self.failed.emit(str(error))
        except Exception:  # PyQt6 zamyka cały program, gdy wyjątek wyjdzie z wątku
            logger.exception("Błąd przy wczytywaniu meczu")
            self.failed.emit("Nieoczekiwany błąd programu. Szczegóły są w konsoli.")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CS2 Match Predictor")
        self.setStyleSheet(STYLE)
        # laptop 1080p ze skalą 150% ma na okno ok. 670 px wysokości, sztywne 700 ucięłoby dół
        screen = self.screen().availableSize() - QSize(0, 40)
        self.setMinimumSize(QSize(1100, 700).boundedTo(screen))
        self.resize(QSize(1160, 760).boundedTo(screen))

        self.link = QLineEdit()
        self.link.setPlaceholderText("Link do pokoju meczu na FACEIT albo id meczu")
        self.button = QPushButton("Szukaj")
        self.button.clicked.connect(self.start)
        self.link.returnPressed.connect(self.button.click)
        top = QHBoxLayout()
        top.setContentsMargins(9, 6, 9, 0)
        top.addWidget(self.link)
        top.addWidget(self.button)

        self.message = QLabel("Wklej link do pokoju meczu i naciśnij Szukaj.")
        self.message.setObjectName("message")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.message)
        self.pages.addWidget(self.area)

        central = QWidget()
        column = QVBoxLayout(central)
        column.addLayout(top)
        column.addWidget(self.pages, 1)
        self.setCentralWidget(central)

        self.started = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.show_progress)

    def start(self) -> None:
        self.button.setEnabled(False)
        self.started = time.monotonic()
        self.show_progress()
        self.timer.start(1000)
        loader = MatchLoader(self.link.text(), self)
        loader.done.connect(self.show_result)
        loader.failed.connect(self.show_error)
        loader.finished.connect(loader.deleteLater)
        loader.start()

    def show_message(self, content: str) -> None:
        self.message.setText(content)
        self.pages.setCurrentWidget(self.message)

    def show_progress(self) -> None:
        seconds = time.monotonic() - self.started
        self.show_message(f"Pobieranie danych (poczekaj 10 s): {seconds:.0f} s")

    def show_error(self, reason: str) -> None:
        self.timer.stop()
        self.button.setEnabled(True)
        self.show_message(f"Nie udało się przeanalizować meczu.\n\n{reason}")

    def show_result(self, result: MatchResult) -> None:
        if self.isHidden():  # po zamknięciu okna nikt już nie poczeka na wątek z obrazkami
            return
        self.timer.stop()
        self.button.setEnabled(True)
        view = MatchView(result)
        self.area.setWidget(view)
        self.pages.setCurrentWidget(self.area)
        images = ImageLoader(list(result.chances), result.links, self)
        images.loaded.connect(view.set_image)
        images.finished.connect(images.deleteLater)
        images.start()

    def closeEvent(self, event) -> None:
        # wątek zniszczony w trakcie pracy kończy program błędem, więc okno znika, a program na niego czeka
        self.hide()
        for thread in self.findChildren(QThread):
            thread.requestInterruption()
            thread.wait()
