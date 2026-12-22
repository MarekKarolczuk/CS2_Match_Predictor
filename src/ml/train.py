"""
Walidacja krocząca na treningu i zapis modelu. Holdout liczy się osobno, jeden raz, na samym końcu.
Dwa modele: regresja L1  i XGBoost.

    python -m src.ml.train             5 foldów, porównanie modeli i FACEIT, wagi, zapis modelu
    python -m src.ml.train --holdout   to samo + jeden pomiar obu modeli na holdoucie, wynik w pliku modelu

Gdy plik modelu ma już wynik z holdoutu, skrypt nie liczy go drugi raz i nie nadpisuje modelu.
"""
import argparse
import sys
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, confusion_matrix, log_loss, roc_auc_score
from sklearn.model_selection import TimeSeriesSplit

from src.ml.dataset import feature_columns, load_matches, split_holdout
from src.ml.model import C, MirroredXGB, SymmetricLR
from src.paths import FROZEN_DB_PATH, MODEL_PATH, short_path

FOLDS = 5
MEASURES = ["LogLoss", "AUC", "Accuracy", "Brier"]
MODELS = {"model": SymmetricLR, "XGBoost": MirroredXGB}   # model to główny algorytm (regresja L1), którego używa aplikacja


def scores(y, p) -> dict:
    """LogLoss (główna miara), AUC, Accuracy i Brier. Szansa równo 50% liczy się jako 0,5."""
    y, p = np.asarray(y), np.asarray(p, dtype=float)
    hits = np.where(p == 0.5, 0.5, (p > 0.5) == y)
    return {"LogLoss": log_loss(y, p, labels=[0, 1]), "AUC": roc_auc_score(y, p),"Accuracy": hits.mean(), "Brier": brier_score_loss(y, p)}


def confusion(y, p) -> pd.DataFrame:
    """Macierz pomyłek: model wskazuje faction1, gdy daje jej ponad 50%."""
    matrix = confusion_matrix(y, (np.asarray(p) > 0.5).astype(int), labels=[0, 1])
    return pd.DataFrame(matrix, index=["wygrała faction2", "wygrała faction1"],columns=["model: faction2", "model: faction1"])


def out_of_fold(train: pd.DataFrame, columns: list[str], models=("model",)) -> pd.DataFrame:
    """
    Szansa dla każdego meczu walidacji, policzona za pomocą modeli uczonych tylko na starszych meczach.
    Obok szansa od FACEIT dla tych samych meczów. Z tej tabeli korzysta notatnik z wynikami.
    """
    parts = []
    for fold, (old, new) in enumerate(TimeSeriesSplit(n_splits=FOLDS).split(train), start=1):
        fit, val = train.iloc[old], train.iloc[new]
        part = pd.DataFrame({"fold": fold, "y": val["y"]}, index=val.index)
        for name in models:
            part[name] = MODELS[name]().fit(fit[columns], fit["y"]).predict(val[columns])
        part["FACEIT"] = val["f1_win_probability"]
        parts.append(part)
    return pd.concat(parts)


def fold_scores(oof: pd.DataFrame) -> pd.DataFrame:
    """
    Miary (LogLoss, AUC, Accuracy, Brier) każdej metody z tabeli w każdym foldzie.
    Jeden wiersz = jeden fold i jedna metoda (w train.py: model, XGBoost, FACEIT).
    """
    methods = [c for c in oof.columns if c not in ("fold", "y")]
    rows = []
    for fold, part in oof.groupby("fold"):
        for method in methods:
            row = {"fold": fold, "kto": method}
            row.update(scores(part["y"], part[method]))
            rows.append(row)
    return pd.DataFrame(rows)


def logloss_gap(y, p_model, p_other, rounds: int = 2000) -> tuple[float, float, float]:
    """
    Średnia różnica LogLoss (róznica = model - druga metoda) na tych samych meczach oraz 95% przedział ufności (bootstrap).
    Cały przedział poniżej zera potwierdza przewage wybranego modelu jako główny.
    """
    y = np.asarray(y)

    def match_loss(p):
        p = np.asarray(p, dtype=float)
        return -(y * np.log(p) + (1 - y) * np.log(1 - p))

    gap = match_loss(p_model) - match_loss(p_other)
    rng = np.random.default_rng(0)
    means = [rng.choice(gap, len(gap)).mean() for _ in range(rounds)]
    low, high = np.percentile(means, [2.5, 97.5])
    return gap.mean(), low, high


def holdout_done() -> bool:
    """Czy zapisany model ma już wynik z holdoutu."""
    return MODEL_PATH.exists() and joblib.load(MODEL_PATH).get("holdout") is not None


def measure_holdout(model: SymmetricLR, second: MirroredXGB, holdout: pd.DataFrame, columns: list[str]):
    """Jeden pomiar na holdoucie: miary obu modeli i FACEIT, przedziały różnic i macierz pomyłek."""
    p, p_xgb = model.predict(holdout[columns]), second.predict(holdout[columns])
    result = pd.DataFrame([scores(holdout["y"], p), scores(holdout["y"], p_xgb),
                           scores(holdout["y"], holdout["f1_win_probability"])],
                          index=["model", "XGBoost", "FACEIT"])
    print(f"\nWyniki z {len(holdout)} najnowszych meczów:")
    print(result.round(4))
    gap, low, high = logloss_gap(holdout["y"], p, holdout["f1_win_probability"])
    print(f"Różnica LogLoss (model - FACEIT) {gap:+.4f} (95% przedział od {low:+.4f} do {high:+.4f})")
    gap, low, high = logloss_gap(holdout["y"], p, p_xgb)
    print(f"Różnica LogLoss (model - XGBoost) {gap:+.4f} (95% przedział od {low:+.4f} do {high:+.4f})")
    matrix = confusion(holdout["y"], p)
    print(f"\nMacierz pomyłek\n{matrix.to_string()}")
    return result, matrix


def save(model: SymmetricLR, columns: list[str], train: pd.DataFrame, result=None, matrix=None) -> None:
    """Model razem z opisem: z jakiej bazy, do kiedy trening, wynik holdoutu (albo None)."""
    last = pd.to_datetime(train["started_at"].max(), unit="s", utc=True).tz_convert("Europe/Warsaw")
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": model, "columns": columns, "C": C, "database": FROZEN_DB_PATH.name,
                 "trained_until": f"{last:%Y-%m-%d %H:%M}",
                 "holdout": None if result is None else result.round(4).to_dict(orient="index"),
                 "confusion": matrix,
                 "created": f"{datetime.now():%Y-%m-%d %H:%M}"}, MODEL_PATH)
    print(f"\nZapisano {short_path(MODEL_PATH)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Walidacja krocząca i zapis modelu.")
    parser.add_argument("--holdout", action="store_true", help="policz holdout i zapisz wynik")
    args = parser.parse_args()
    if args.holdout and holdout_done():
        sys.exit(f"{short_path(MODEL_PATH)} ma już wynik z holdoutu. Drugi pomiar to nie holdout.")

    df = load_matches()
    train, holdout = split_holdout(df)
    columns = feature_columns(df)
    print(f"Mecze: trening {len(train)}, holdout {len(holdout)}. "
          f"Kolumny modelu: {len(columns)}, C = {C}")

    print("Walidacja krocząca obu modeli")
    oof = out_of_fold(train, columns, models=tuple(MODELS))
    per_fold = fold_scores(oof)
    print(f"\nWalidacja krocząca: {len(oof)} meczów w {FOLDS} foldach, średnia z foldów")
    print(per_fold.groupby("kto", sort=False)[MEASURES].mean().round(4))
    print("\nLogLoss w każdym foldzie:")
    by_fold = per_fold.pivot(index="fold", columns="kto", values="LogLoss")[["model", "XGBoost", "FACEIT"]]
    print(by_fold.rename_axis(columns=None).reset_index().round(4).to_string(index=False))
    gap, low, high = logloss_gap(oof["y"], oof["model"], oof["FACEIT"])
    print(f"Różnica LogLoss (model - FACEIT) {gap:+.4f} (95% przedział od {low:+.4f} do {high:+.4f})")
    gap, low, high = logloss_gap(oof["y"], oof["model"], oof["XGBoost"])
    wins = int((by_fold["model"] < by_fold["XGBoost"]).sum())
    print(f"Różnica LogLoss (model - XGBoost) {gap:+.4f} (95% przedział od {low:+.4f} do {high:+.4f}), "
          f"model lepszy w {wins} z {FOLDS} foldów")

    model = SymmetricLR().fit(train[columns], train["y"])
    weights = model.weights()
    print(f"\nModel na całym treningu: niezerowe wagi {(weights != 0).sum()} z {len(weights)}. "
          "Największe:")
    print(weights[weights.abs().sort_values(ascending=False).index[:10]].round(3).to_string())

    if args.holdout:
        second = MirroredXGB().fit(train[columns], train["y"])
        result, matrix = measure_holdout(model, second, holdout, columns)
        save(model, columns, train, result, matrix)
    elif holdout_done():
        print(f"\n{short_path(MODEL_PATH)} ma już wynik z holdoutu, więc zostaje bez zmian.")
    else:
        save(model, columns, train)
        print("Holdout nietknięty. Na samym końcu: python -m src.ml.train --holdout")


if __name__ == "__main__":
    main()
