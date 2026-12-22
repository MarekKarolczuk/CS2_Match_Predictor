"""
Zbiór dla modelu mecze z features.csv posortowane po kolei w czasie, podział na trening i holdout
oraz lustro meczu (ten sam mecz opisany od strony faction 2).
"""
import numpy as np
import pandas as pd

from src.features.dataset_settings import DROPPED_COLUMNS
from src.paths import FEATURES_CSV

HOLDOUT_SHARE = 0.2   # najnowsze 20% meczów, liczone raz, na samym końcu


def load_matches(path=FEATURES_CSV) -> pd.DataFrame:
    """Wszystkie mecze od najstarszego. Przy tej samej sekundzie startu kolejność ustala match_id."""
    df = pd.read_csv(path)
    return df.sort_values(["started_at", "match_id"]).reset_index(drop=True)


def split_holdout(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Trening to starsze 80% meczów, holdout to najnowsze 20%."""
    cut = int(len(df) * (1 - HOLDOUT_SHARE))
    return df.iloc[:cut], df.iloc[cut:]


def feature_columns(df: pd.DataFrame) -> list[str]:
    """Kolumny modelu czyli różnice drużyn (_diff) bez danych z DROPPED_COLUMNS."""
    return [c for c in df.columns if c.endswith("_diff") and c not in DROPPED_COLUMNS]


def mirror(X: pd.DataFrame, y) -> tuple[pd.DataFrame, np.ndarray]:
    """
    Lustro: drużyny zamienione miejscami, więc każda różnica zmienia znak, a wynik to 1 - y.
    Czyli jeśli faction1 wygrała, to w lustrze faction2 przegrała.
    """
    return -X, 1 - np.asarray(y)
