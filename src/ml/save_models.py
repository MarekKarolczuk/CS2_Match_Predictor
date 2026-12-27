"""
Zapisuje trzy modele: regresję, XGBoost i TabPacka. Model, który ma już policzony holdout, zostaje bez zmian.

    python -m src.ml.save_models
"""
import joblib
import pandas as pd

from src.ml.dataset import feature_columns, load_matches, split_holdout
from src.ml.model import MirroredXGB, SymmetricLR, TabPackNet
from src.paths import DATA_DIR, FROZEN_DB_PATH, MODEL_LR_PATH, MODEL_TABPACK_PATH, MODEL_XGB_PATH, short_path


def save(model, path, train, holdout=None, confusion=None) -> None:
    """Zapisuje model z opisem. Plik z wynikiem holdoutu zostaje bez zmian."""
    if path.exists() and joblib.load(path)["holdout"]:
        print(f"{short_path(path)} ma już holdout, zostaje bez zmian")
        return
    last = pd.to_datetime(train["started_at"].max(), unit="s", utc=True).tz_convert("Europe/Warsaw")
    joblib.dump({"model": model, "columns": model.columns, "database": FROZEN_DB_PATH.name,
                 "trained_until": f"{last:%Y-%m-%d}", "holdout": holdout, "confusion": confusion}, path)
    print(f"Zapisano {short_path(path)}")


def main() -> None:
    train, _ = split_holdout(load_matches())
    X, y = train[feature_columns(train)], train["y"]
    save(SymmetricLR().fit(X, y), MODEL_LR_PATH, train)
    save(MirroredXGB().fit(X, y), MODEL_XGB_PATH, train)
    save(TabPackNet(DATA_DIR / "tabpack_kumo.npz"), MODEL_TABPACK_PATH, train)


if __name__ == "__main__":
    main()