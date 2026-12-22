"""Testy czytelnych nazw kolumn, które widać przy powodach szansy."""
import re

from src.features.feature_row import build_feature_row
from src.features.labels import LABELS, label


def model_columns() -> set[str]:
    """Nazwy kolumn z build_feature_row. Do samych nazw wystarczy mecz bez graczy."""
    lobby = {"f1_rating": None, "f2_rating": None, "started_at": 1_800_000_000}
    return set(build_feature_row(lobby, [], {}, {}, "de_mirage"))


def test_labels_only_for_existing_columns():
    """Testuje klucze słownika (literówka w nazwie kolumny znaczyłaby, że opis nigdy się nie pokaże)."""
    assert set(LABELS) <= model_columns()


def test_labels_are_unique():
    """Testuje, czy dwie różne kolumny nie mają tego samego opisu."""
    assert len(set(LABELS.values())) == len(LABELS)


def test_form_labels_name_their_window():
    """Testuje opisy formy (form30_kd_diff musi mówić o 30 grach, a nie np. o 20)."""
    windows = {column: re.match(r"form(\d+)_", column) for column in LABELS}
    for column, window in windows.items():
        if window:
            assert f"z {window.group(1)} ostatnich gier" in LABELS[column]


def test_label_known_and_unknown_column():
    """Testuje nazwę do pokazania (opis ze słownika, a bez opisu nazwa kolumny bez końcówki _diff)."""
    assert label("rating_diff") == "rating drużyny (ELO)"
    assert label("form20_kd_diff") == "form20_kd"
