"""
Ścieżki do plików projektu w jednym miejscu. Są liczone od katalogu projektu (ROOT), a nie od katalogu,
z którego uruchomiono polecenie, więc tracker, skrypty i aplikacja zawsze trafiają w te same pliki.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # src/paths.py -> katalog projektu
DATA_DIR = ROOT / "data"
SCHEMA_PATH = ROOT / "src" / "db" / "schema.sql"

# Baza, do której zapisuje tracker. Rośnie z każdym meczem, dlatego zbiór do pracy nie powstaje z niej bezpośrednio, tylko z kopii poniżej.
DB_PATH = DATA_DIR / "cs2_database.sqlite"

# Zamrożona kopia bazy trackera (python -m src.db.freeze_db). Z niej powstaje zbiór, więc liczby w pracy
# da się odtworzyć, nawet kiedy tracker zbiera dalej. Data w nazwie to dzień zrobienia kopii. Nowa kopia
# to nowa data tutaj, potem nowa budowa zbioru i powtórzona analiza.
FROZEN_DB_PATH = DATA_DIR / "cs2_frozen_2026-11-30.sqlite"

FEATURES_CSV = DATA_DIR / "features.csv"                # zbiór (build_features.py)

MODEL_LR_PATH = DATA_DIR / "model_lr.joblib"            # regresja logistyczna L1, model bazowy           
MODEL_XGB_PATH = DATA_DIR / "model_xgb.joblib"          # XGBoost z lustrem
MODEL_TABPACK_PATH = DATA_DIR / "model_tabpack.joblib"  # TabPack nauczony przez Kumo
APP_MODEL_PATH = MODEL_LR_PATH                          # model w aplikacji i w konsoli, tu można go zmienić



def short_path(path: str | Path) -> str:
    """Ścieżka do wypisania w konsoli"""
    path = Path(path).resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)
