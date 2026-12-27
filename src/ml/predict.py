"""
Szanse dla jednego meczu z zapisanego modelu dla fazy banów (każda mapa z puli) i mapy po wyborze.

    python -m src.ml.predict 1-abcd...        mecz na żywo z FACEIT API (id albo cały link do pokoju)
    python -m src.ml.predict 1-abcd... --db   ten sam mecz z kopii bazy, do sprawdzenia zgodności
"""
import argparse
import time

import joblib
import pandas as pd

from src.db.db_manager import DBManager
from src.features.dataset_settings import ACTIVE_MAP_POOL
from src.features.db_inputs import load_lobbies, load_profiles, match_inputs
from src.features.feature_row import build_feature_row
from src.features.labels import label
from src.ml.live_inputs import collect_live_inputs, extract_match_id
from src.paths import APP_MODEL_PATH, FROZEN_DB_PATH

EVEN = 0.05   # szansa od 45% do 55% to mecz wyrównany


def favourite(p: float) -> str:
    """Faworyt według szansy faction1, a przy szansie od 45% do 55% 'wyrównany'."""
    if round(abs(p - 0.5), 3) <= EVEN:   # 55,0% to jeszcze remis
        return "wyrównany"
    return "faction1" if p > 0.5 else "faction2"


def verdict(p: float, names: dict | None = None) -> str:
    """To samo w zdaniu: 'faworyt: faction1' albo 'mecz wyrównany'. names zamienia faction1/2 na nazwy."""
    who = favourite(p)
    return "mecz wyrównany" if who == "wyrównany" else f"faworyt: {(names or {}).get(who, who)}"


class Predictor:
    def __init__(self, path=APP_MODEL_PATH):
        saved = joblib.load(path)
        self.model = saved.pop("model")
        self.info = saved   # z jakiej bazy, do kiedy trening, wynik na holdoucie (albo None)

    def rows(self, inputs: dict, maps: list[str]) -> pd.DataFrame:
        """Wiersze cech tego samego meczu, po jednym na mapę. Różnią się tylko kolumnami mapy."""
        return pd.DataFrame([build_feature_row(**inputs, map_name=m) for m in maps], index=maps)

    def chance(self, inputs: dict, map_name: str) -> float:
        """Szansa wygranej faction1 na jednej mapie."""
        return float(self.model.predict(self.rows(inputs, [map_name]))[0])

    def ban_phase(self, inputs: dict) -> pd.Series:
        """Szansa faction1 na każdej mapie z puli, od najlepszej dla faction1."""
        chances = self.model.predict(self.rows(inputs, ACTIVE_MAP_POOL))
        return pd.Series(chances, index=ACTIVE_MAP_POOL).sort_values(ascending=False)

    def reasons(self, inputs: dict, map_name: str, top: int = 5) -> pd.Series:
        """Kolumny, które najmocniej przesunęły szansę: plus pomaga faction1, minus faction2."""
        contributions = self.model.contributions(self.rows(inputs, [map_name])).iloc[0]
        return contributions[contributions.abs().sort_values(ascending=False).index[:top]]


def inputs_from_db(match_id: str) -> tuple[dict, str]:
    """Ten sam mecz z kopii bazy, w tym samym kształcie co z API."""
    con = DBManager(FROZEN_DB_PATH).connect_read_only()
    found = load_lobbies(con, match_id)
    if not found:
        raise SystemExit(f"Nie ma meczu {match_id} w kopii bazy.")
    lobby, players = found[0]
    profiles = load_profiles(con, [p["player_id"] for p in players])
    inputs, _ = match_inputs(con, lobby, players, profiles)
    con.close()
    return inputs, lobby["map"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Szanse dla meczu: faza banów i mapa po wyborze.")
    parser.add_argument("match_id", help="link do pokoju FACEIT albo samo id meczu, np. 1-abcd...")
    parser.add_argument("--db", action="store_true", help="weź mecz z kopii bazy zamiast z API")
    args = parser.parse_args()

    predictor = Predictor()
    start = time.perf_counter()
    try:
        match_id = extract_match_id(args.match_id)
        if args.db:
            inputs, picked = inputs_from_db(match_id)
        else:
            inputs, picked = collect_live_inputs(match_id)
    except ValueError as error:   # zły link, mecz zakończony, BO3 itp.: wystarczy sam powód, bez tracebacku
        raise SystemExit(str(error))
    loaded = time.perf_counter() - start
    start = time.perf_counter()
    chances = predictor.ban_phase(inputs)
    counted = time.perf_counter() - start

    lobby = inputs["lobby"]
    names = {"faction1": lobby.get("f1_name") or "faction1", "faction2": lobby.get("f2_name") or "faction2"}
    w = max(len(name) for name in names.values())   # szerokość kolumn pod dłuższą nazwę

    holdout = predictor.info["holdout"]
    score = f"LogLoss na holdoucie {holdout['model']['LogLoss']}" if holdout else "holdout nie liczony"
    print(f"Model: {type(predictor.model).__name__}, trening do {predictor.info['trained_until']}, {score}")
    print(f"Rating: {names['faction1']} {lobby['f1_rating']}, {names['faction2']} {lobby['f2_rating']}")
    print(f"\n{'Faza banów':<14}{names['faction1']:>{w}}  {names['faction2']:>{w}}  faworyt")
    for map_name, p in chances.items():
        print(f"  {map_name:<12}{p:>{w}.1%}  {1 - p:>{w}.1%}  {names.get(favourite(p), favourite(p))}")
    times = f"dane meczu {loaded:.2f} s, szanse dla {len(chances)} map {counted:.3f} s"
    if picked:
        chance = predictor.chance(inputs, picked)
        start = time.perf_counter()
        reasons = predictor.reasons(inputs, picked)
        times += f", wyjaśnienie {time.perf_counter() - start:.3f} s"
        print(f"\nPo wyborze mapy ({picked}): {names['faction1']} {chance:.1%}, {verdict(chance, names)}")
        print(f"Co najbardziej przesunęło szansę (plus = za {names['faction1']}):")
        for column, value in reasons.items():
            print(f"  {value:+.2f}  {label(column)}")
    print(f"\nCzas: {times}")


if __name__ == "__main__":
    main()
