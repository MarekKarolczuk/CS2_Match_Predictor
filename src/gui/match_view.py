"""Widok jednego meczu: pierwsza drużyna jest po lewej i na niebiesko, druga po prawej i na żółto."""
from dataclasses import dataclass

from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

COLORS = ("#5D79AE", "#DE9B35")
WEAK_COLOR = "#FF5500"
LINE_COLOR = "#060606"

LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
CENTER = Qt.AlignmentFlag.AlignCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
# bez wyrównania element o stałej wysokości nie pozwala siatce powiększyć całego wiersza
MIDDLE = Qt.AlignmentFlag.AlignVCenter


@dataclass
class Player:
    nick: str
    level: int | None
    roles: list[str]
    strong: list[str]
    weak: list[str]


@dataclass
class MatchResult:
    """Szanse i wkłady powodów są dla pierwszej drużyny, tak jak w klasie Predictor."""
    names: list[str]
    players: list[list[Player]]
    chances: dict[str, float]
    picked: str | None
    reasons: list[tuple[str, float]]
    links: dict[str, str]
    times: str
    missing: int = 0


def percents(p: float) -> tuple[int, int]:
    first = round(p * 100)
    return first, 100 - first  # dwie szanse zaokrąglone osobno mogłyby dać razem 101


def map_title(name: str) -> str:
    return name.removeprefix("de_").capitalize()


def text(content: str, style: str, align: Qt.AlignmentFlag = LEFT, rich: bool = False) -> QLabel:
    label = QLabel(content)
    # nicki i nazwy drużyn wpisują gracze, a QLabel domyślnie czyta w tekście HTML
    label.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    label.setObjectName(style)
    label.setAlignment(align)
    return label


def team_text(content: str, style: str, side: int, align: Qt.AlignmentFlag = LEFT) -> QLabel:
    label = text(content, style, align)
    label.setStyleSheet(f"color: {COLORS[side]};")
    return label


def strip(color: str, height: int) -> QFrame:
    frame = QFrame()
    frame.setFixedHeight(height)
    frame.setStyleSheet(f"background: {color};")
    return frame


class MapPicture(QWidget):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.image = QPixmap()
        self.setFixedHeight(76)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addStretch()
        column.addWidget(text(title, "mapName", CENTER))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#25272E"))
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        area = QRect(QPoint(0, 0), size)
        area.moveCenter(self.rect().center())
        painter.drawPixmap(area, self.image)


def header(result: MatchResult) -> QGridLayout:
    grid = QGridLayout()
    grid.addWidget(team_text(result.names[0], "team", 0), 0, 0)
    grid.addWidget(team_text(result.names[1], "team", 1, RIGHT), 0, 2)
    if result.picked:
        p = result.chances[result.picked]
        first, second = percents(p)
        grid.addWidget(team_text(f"{first}%", "percent", 0), 1, 0)
        grid.addWidget(team_text(f"{second}%", "percent", 1, RIGHT), 1, 2)
        bar = QHBoxLayout()
        bar.setSpacing(0)
        bar.addWidget(strip(COLORS[0], 4), first)
        bar.addWidget(strip(COLORS[1], 4), second)
        grid.addLayout(bar, 2, 0, 1, 3)
        title = map_title(result.picked)
        note = f"większa szansa: {result.names[0] if p > 0.5 else result.names[1]}"
    else:
        title, note = "Faza banów", "powody pojawią się po wyborze mapy"

    center = QVBoxLayout()
    center.setSpacing(2)
    center.addStretch()
    center.addWidget(text(title, "title", CENTER))
    center.addWidget(text(note, "note", CENTER))
    center.addStretch()
    grid.addLayout(center, 0, 1, 2, 1)
    for column in range(3):
        grid.setColumnStretch(column, 1)
    return grid


def reasons_chart(reasons: list[tuple[str, float]]) -> QGridLayout:
    """Zamiast liczb są paski, bo wkład jest w logitach, a nie w procentach."""
    grid = QGridLayout()
    grid.setHorizontalSpacing(0)
    grid.setVerticalSpacing(4)
    for column, stretch in enumerate((1, 3, 0, 3, 1)):
        grid.setColumnStretch(column, stretch)
    grid.addWidget(text("Dlaczego", "team", CENTER), 0, 0, 1, 5)
    axis = QFrame()
    axis.setFixedWidth(1)
    axis.setStyleSheet(f"background: {LINE_COLOR};")
    grid.addWidget(axis, 1, 2, len(reasons), 1)

    longest = max(abs(value) for _, value in reasons)
    for row, (description, value) in enumerate(reasons, start=1):
        length = round(1000 * abs(value) / longest)
        bar = QHBoxLayout()
        if value > 0:
            bar.addStretch(1000 - length)
            bar.addWidget(strip(COLORS[0], 14), length)
            reason = text(description, "reason", LEFT)
            grid.addLayout(bar, row, 1, MIDDLE)
            grid.addWidget(reason, row, 3)
        else:
            bar.addWidget(strip(COLORS[1], 14), length)
            bar.addStretch(1000 - length)
            reason = text(description, "reason", RIGHT)
            grid.addLayout(bar, row, 3, MIDDLE)
            grid.addWidget(reason, row, 1)
        reason.setWordWrap(True)
        grid.setRowStretch(row, 1)
    return grid


def player_table(name: str, side: int, players: list[Player]) -> QGridLayout:
    grid = QGridLayout()
    grid.setHorizontalSpacing(10)
    grid.setVerticalSpacing(4)
    grid.setColumnStretch(2, 2)
    grid.setColumnStretch(3, 3)
    grid.addWidget(team_text(name, "team", side), 0, 0, 1, 4)
    for row, player in enumerate(players, start=1):
        level = text(str(player.level or "?"), "level", CENTER)
        level.setFixedSize(24, 24)
        level.setToolTip("poziom FACEIT")
        roles = text(", ".join(player.roles), "note")
        roles.setWordWrap(True)

        parts = []
        if player.level is None:
            parts.append("poziom ukryty")
        if player.strong:
            parts.append("mocne: " + ", ".join(player.strong))
        if player.weak:
            parts.append(f'<span style="color: {WEAK_COLOR}">słabe: {", ".join(player.weak)}</span>')
        skills = text(", ".join(parts), "skills", rich=True)
        skills.setWordWrap(True)

        grid.addWidget(level, row, 0, MIDDLE)
        grid.addWidget(text(player.nick, "nick"), row, 1)
        grid.addWidget(roles, row, 2)
        grid.addWidget(skills, row, 3)
        grid.setRowStretch(row, 1)
    return grid


class MatchView(QWidget):
    def __init__(self, result: MatchResult) -> None:
        super().__init__()
        self.setMaximumWidth(1400)
        self.pictures: dict[str, MapPicture] = {}

        column = QVBoxLayout(self)
        column.setSpacing(12)
        column.addLayout(header(result))
        if result.missing:
              column.addWidget(text(f"Niepełne dane graczy: {result.missing} z 10. Szansa może być mniej dokładna.", "warning", CENTER))
        column.addLayout(self.map_tiles(result))
        column.addWidget(strip(LINE_COLOR, 1))
        if result.reasons:
            column.addLayout(reasons_chart(result.reasons), 1)
            column.addWidget(strip(LINE_COLOR, 1))
        teams = QHBoxLayout()
        teams.setSpacing(36)
        for side in (0, 1):
            teams.addLayout(player_table(result.names[side], side, result.players[side]), 1)
        if result.reasons:
            column.addLayout(teams, 1)
        else:
            # bez wykresu cała wolna wysokość rozsunęłaby graczy, więc zostaje pod nimi
            column.addLayout(teams)
            column.addStretch(1)
        column.addWidget(text(result.times, "times"))

    def map_tiles(self, result: MatchResult) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        for name, p in result.chances.items():
            first, second = percents(p)
            score = (f'<span style="color: {COLORS[0]}">{first}</span> : '
                     f'<span style="color: {COLORS[1]}">{second}</span>')
            self.pictures[name] = MapPicture(map_title(name))
            tile = QFrame()
            tile.setObjectName("tile")
            tile.setProperty("picked", name == result.picked)
            column = QVBoxLayout(tile)
            column.setContentsMargins(4, 4, 4, 4)
            column.setSpacing(4)
            column.addWidget(self.pictures[name])
            column.addWidget(text(score, "score", CENTER, rich=True))
            row.addWidget(tile, 1)
        return row

    def set_image(self, name: str, path: str) -> None:
        self.pictures[name].image = QPixmap(path)
        self.pictures[name].update()
