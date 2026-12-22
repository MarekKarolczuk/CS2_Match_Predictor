"""Obrazki map na kafelki, pobierane raz i trzymane w data/cache/maps."""
import logging
import re
from pathlib import Path

import requests
from PyQt6.QtCore import QObject, QThread, pyqtSignal

from src.paths import DATA_DIR

CACHE_DIR = DATA_DIR / "cache" / "maps"
TIMEOUT = 10
# nazwa mapy z API staje się nazwą pliku, więc ukośnik albo .. zapisałyby obrazek poza CACHE_DIR
MAP_NAME = re.compile(r"[a-z0-9_]+")

logger = logging.getLogger(__name__)


def map_links(details: dict) -> dict[str, str]:
    voting = details.get("voting") or {}
    entities = (voting.get("map") or {}).get("entities") or []
    return {e["class_name"]: e["image_lg"] for e in entities
            if e.get("image_lg") and MAP_NAME.fullmatch(e.get("class_name") or "")}


def map_image(name: str, link: str | None, folder: Path = CACHE_DIR) -> Path | None:
    """Plik z dysku albo pobrany z linku, a przy None kafelek pokazuje samą nazwę mapy."""
    path = folder / f"{name}.jpg"
    if path.exists():
        return path
    if not link:
        return None
    try:
        response = requests.get(link, timeout=TIMEOUT)
        response.raise_for_status()
        # strona z komunikatem zapisana jako .jpg zastąpiłaby obrazek już na stałe
        if not response.headers.get("Content-Type", "").startswith("image/"):
            return None
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
    except OSError as error:  # wyjątki requests też po nim dziedziczą
        logger.warning(f"Nie udało się pobrać obrazka mapy {name}: {error}")
        return None
    return path


class ImageLoader(QThread):
    loaded = pyqtSignal(str, str)

    def __init__(self, names: list[str], links: dict[str, str], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.names = names
        self.links = links

    def run(self) -> None:
        for name in self.names:
            if self.isInterruptionRequested():
                return
            path = map_image(name, self.links.get(name))
            if path:
                self.loaded.emit(name, str(path))
