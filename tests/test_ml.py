"""Testy modeli: podział po czasie, lustro, symetria szans obu modeli, wkłady kolumn, macierz pomyłek
i kontrakt 130 kolumn."""
import joblib
import numpy as np
import pandas as pd
import pytest

from src.ml.dataset import feature_columns, mirror, split_holdout
from src.ml.model import MirroredXGB, SymmetricLR
from src.ml import train
from src.ml.train import confusion, logloss_gap, scores
from src.paths import FEATURES_CSV


def small_table(n: int = 400) -> pd.DataFrame:
    """Mecze co 10 minut z trzema różnicami drużyn. Wynik zależy tylko od formy."""
    rng = np.random.default_rng(0)
    form = rng.normal(size=n)
    return pd.DataFrame({
        "match_id": [f"m{i}" for i in range(n)],
        "started_at": 1_800_000_000 + 600 * np.arange(n),
        "form10_kd_diff": form,
        "rating_diff": rng.normal(scale=20, size=n),
        "noise_diff": rng.normal(size=n),
        "rating_avg": rng.uniform(800, 2500, size=n),   # kolumna wspólna, model jej nie dostaje
        "y": (form + rng.normal(size=n) > 0).astype(int),
    })


def test_split_holdout_newest_20_percent():
    """Testuje podział po czasie (holdout to najnowsze 20% meczów, cały po treningu)."""
    # Arrange
    df = small_table()

    # Act
    train, holdout = split_holdout(df)

    # Assert
    assert len(holdout) == 80
    assert train["started_at"].max() < holdout["started_at"].min()


def test_mirror_flips_signs_and_result():
    """Testuje lustro (odwrócone znaki różnic i wynik, brak danych zostaje brakiem)."""
    # Arrange
    X = pd.DataFrame({"a_diff": [1.5, np.nan], "b_diff": [-2.0, 0.0]})
    y = [1, 0]

    # Act
    X_mirror, y_mirror = mirror(X, y)

    # Assert
    assert X_mirror["a_diff"].iloc[0] == -1.5
    assert np.isnan(X_mirror["a_diff"].iloc[1])
    assert list(y_mirror) == [0, 1]


def test_feature_columns_only_diff():
    """Testuje wybór kolumn (model dostaje tylko różnice drużyn, bez kolumn wspólnych)."""
    # Arrange
    df = small_table()

    # Act
    columns = feature_columns(df)

    # Assert
    assert columns == ["form10_kd_diff", "rating_diff", "noise_diff"]


def test_symmetric_lr_sides_add_up_to_one():
    """Testuje symetrię regresji (szanse obu stron dają razem 1, także przy braku danych)."""
    # Arrange
    df = small_table()
    X = df[feature_columns(df)].copy()
    X.iloc[0, 0] = np.nan                       # brak danych też musi działać tak samo z obu stron
    model = SymmetricLR().fit(X, df["y"])

    # Act
    p_faction1 = model.predict(X)
    p_faction2 = model.predict(-X)              # ten sam mecz od strony faction2

    # Assert
    assert np.allclose(p_faction1 + p_faction2, 1)


def test_mirrored_xgb_sides_add_up_to_one():
    """Testuje symetrię XGBoost (szanse obu stron dają razem 1, także przy braku danych)."""
    # Arrange
    df = small_table()
    X = df[feature_columns(df)].copy()
    X.iloc[0, 0] = np.nan
    model = MirroredXGB().fit(X, df["y"])

    # Act
    p_faction1 = model.predict(X)
    p_faction2 = model.predict(-X)

    # Assert
    assert np.allclose(p_faction1 + p_faction2, 1)


def test_contributions_add_up_to_logit():
    """Testuje, czy wkłady kolumn sumują się do logitu szansy."""
    # Arrange
    df = small_table()
    X = df[feature_columns(df)]
    model = SymmetricLR().fit(X, df["y"])
    p = model.predict(X)

    # Act
    contributions = model.contributions(X)

    # Assert
    assert np.allclose(contributions.sum(axis=1), np.log(p / (1 - p)))


def test_weights_l1_zeroes_noise():
    """Testuje karę L1 (kolumna z samym szumem dostaje wagę 0)."""
    # Arrange
    df = small_table(2000)
    model = SymmetricLR().fit(df[feature_columns(df)], df["y"])

    # Act
    weights = model.weights()

    # Assert
    assert weights["noise_diff"] == 0           # L2 dałoby małą, ale niezerową wagę
    assert weights["form10_kd_diff"] > 0


def test_confusion_rows_results_columns_picks():
    """Testuje układ macierzy pomyłek (wiersze to wyniki, kolumny to typy modelu)."""
    # Arrange
    y = [1, 0, 0]
    p = [0.7, 0.6, 0.2]                         # drugi mecz to pomyłka: model wskazał przegranych

    # Act
    matrix = confusion(y, p)

    # Assert
    assert matrix.loc["wygrała faction1", "model: faction1"] == 1
    assert matrix.loc["wygrała faction2", "model: faction1"] == 1
    assert matrix.loc["wygrała faction2", "model: faction2"] == 1


@pytest.mark.skipif(not FEATURES_CSV.exists(), reason="brak data/features.csv")
def test_feature_columns_contract_130():
    """Testuje kontrakt modelu (z data/features.csv wychodzi dokładnie 130 kolumn)."""
    # Arrange
    df = pd.read_csv(FEATURES_CSV, nrows=5)

    # Act
    columns = feature_columns(df)

    # Assert
    assert len(columns) == 130


def test_holdout_done_blocks_second_measurement(monkeypatch, tmp_path):
    monkeypatch.setattr(train, "MODEL_PATH", tmp_path / "model.joblib")

    joblib.dump({"holdout": None}, train.MODEL_PATH)
    assert train.holdout_done() is False

    joblib.dump({"holdout": {"AUC": 0.6}}, train.MODEL_PATH)
    assert train.holdout_done() is True


def test_scores_half_chance_is_half_hit():
    assert scores([1, 0], [0.5, 0.5])["Accuracy"] == 0.5


def test_logloss_gap_same_predictions_is_zero():
    p = [0.6, 0.3, 0.8]

    assert logloss_gap([1, 0, 1], p, p) == (0, 0, 0)
