"""
build_features.py buduje zbiór danych: jeden wiersz = jeden mecz i wszystkie kolumny ze wszystkich źródeł.
Nic tu nie jest odrzucane, o tym, które kolumny zostają, decyduje dopiero analiza na części treningowej.

WYNIK: data/features.csv (data/ nie idzie do repo, bo plik ma identyfikatory meczów).
Zbiór kończy się na ostatnim meczu z pobraną historią, więc enrich nie musi nadążać za trackerem.
Budowa czyta zamrożoną kopię bazy (FROZEN_DB_PATH w src/paths.py), a nie bazę trackera, więc z tej samej
kopii zawsze wychodzi ten sam zbiór, a tracker może w tym czasie pracować.

URUCHOMIENIE (z głównego katalogu projektu):
  python -m src.features.build_features
"""
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime

import pandas as pd

from src.db.db_manager import DBManager
from src.features.dataset_settings import KNOWN_MAPS, MAIN_QUEUES
from src.features.db_inputs import load_lobbies, load_profiles, match_inputs
from src.features.feature_row import build_feature_row
from src.features.time_features import ZONE
from src.paths import FEATURES_CSV, FROZEN_DB_PATH, short_path

ID_COLUMNS = ["match_id", "started_at"]
AFTER_LAST_HISTORY = "start po ostatnim meczu z historią"
PROGRESS_EVERY = 1000           # co tyle meczów wypisuje postęp
MISSING_DIFF_TO_CHECK = 0.01    # różnica do 1 p.p. w pustych wartościach to zwykle przypadek
MISSING_ROWS_SHOWN = 10
# pory dnia do opisu zbioru; noc tak samo jak NIGHT_HOURS w time_features.py
DAY_PARTS = {"noc (1-8)": range(1, 9), "rano (9-12)": range(9, 13), "popołudnie (13-17)": range(13, 18),"wieczór (18-0)": (*range(18, 24), 0)}


# ------------------------------------------------
# Zakres zbioru i wynik meczu
# ------------------------------------------------

def load_match_queues(con: sqlite3.Connection) -> dict[str, str | None]:
    """
    Kolejka każdego meczu. W tabeli nie ma na nią kolumny, więc z raw_json czytane jest to jedno pole.
    Zwraca słownik match_id -> kolejka (None, jeśli nie ma w raw_json). Np. ("1-abc...", "Europe 5v5 Queue")
    """
    query = "SELECT match_id, json_extract(raw_json, '$.competition_name') FROM collected_matches"
    return dict(con.execute(query).fetchall())


def out_of_scope_reason(queue: str | None, map_name: str) -> str | None:
    """
    Zwraca powód, dla którego mecz nie wchodzi do zbioru (lub None).
    Patrzy tylko na kolejkę i mapę, nigdy na wynik.
    """
    if queue not in MAIN_QUEUES:
        return f"kolejka: {queue}"
    if map_name not in KNOWN_MAPS:
        return f"mapa: {map_name}"
    return None


def load_match_results(con: sqlite3.Connection) -> dict[str, int]:
    """Jedyne miejsce, które czyta, kto wygrał: y = 1, jeśli wygrała faction1."""
    rows = con.execute("SELECT match_id, winner_team FROM collected_matches")
    return {match_id: int(winner == "faction1") for match_id, winner in rows}


def last_start_with_history(con: sqlite3.Connection) -> int:
    """
    Start ostatniego meczu z pobraną historią (history_status = 'DONE'), na nim kończy się zbiór.
    enrich_history pobiera historię od najstarszych meczów, więc później są już tylko mecze, które na nią
    czekają, a bez historii ich gracze wyglądaliby na graczy bez gier. Granica zależy od czasu, nie od wyniku.
    """
    query = "SELECT MAX(started_at) FROM collected_matches WHERE history_status = 'DONE'"
    last = con.execute(query).fetchone()[0]
    if last is None:
        sys.exit("Żaden mecz w kopii bazy nie ma jeszcze pobranej historii. Zatrzymaj tracker, uruchom\n"
                 "python -m src.collect.enrich_history, zrób nową kopię bazy (nowa data w FROZEN_DB_PATH,\n"
                 "python -m src.db.freeze_db) i zbuduj zbiór jeszcze raz.")
    return last


# ------------------------------------------------
# Budowa wierszy
# ------------------------------------------------

def build_features_table(con: sqlite3.Connection, last_start: int | None = None, show_progress: bool = False, lifetime_status: Counter | None = None) -> tuple[pd.DataFrame, Counter]:
    """
    Główna funkcja pliku z meczów w bazie robi zbiór danych, jeden wiersz na mecz.
    Wiersz to match_id, started_at, cechy z build_feature_row dla mapy z głosowania, f1_win_probability
    (tylko do porównania z modelem, model jej nie dostaje) i y (1, jeśli wygrała faction1).
    Mecz wchodzi do zbioru tylko wtedy, gdy zaczął się nie później niż last_start i jest z głównej kolejki
    na znanej mapie. Wynik meczu nie ma wpływu na to, czy mecz wejdzie.

    last_start: granica zbioru (None = bez granicy, np. w testach).
    show_progress: co PROGRESS_EVERY wypisuje postęp.
    lifetime_status: jeśli jest podany, dopisuje do niego, ilu graczy ma lifetime i czemu reszta nie.
    Zwraca tabelę i licznik meczów, które nie weszły do zbioru, razem z powodem.
    """
    # rzeczy wspólne dla wszystkich meczów są czytane raz, na początku
    queues = load_match_queues(con)    # match_id -> kolejka (None, jeśli nie ma w raw_json)
    results = load_match_results(con)  # match_id -> y (1, jeśli wygrała faction1)
    profiles = load_profiles(con)      # player_id -> kraj i data założenia konta (players_cache)
    lobbies = load_lobbies(con)        # (lobby, skład) lobby : mapa, ratingi, szansa FACEIT a skład: gracze z drużyną, poziomem i typem konta
    rows, skipped = [], Counter()
    for number, (lobby, players) in enumerate(lobbies, start=1):
        if show_progress and number % PROGRESS_EVERY == 0:
            print(f"  {number} z {len(lobbies)} meczów")

        # zakres zbioru: czas startu, kolejka i mapa. Pomija mecz, który nie spełnia warunku, i od razu przechodzi do następnego.
        if last_start is not None and lobby["started_at"] > last_start:
            skipped[AFTER_LAST_HISTORY] += 1
            continue
        reason = out_of_scope_reason(queues.get(lobby["match_id"]), lobby["map"])
        if reason:
            skipped[reason] += 1
            continue

        # zbiera z bazy wszystkie dane jednego meczu, potrzebne do policzenia cech.
        inputs, status = match_inputs(con, lobby, players, profiles)
        if lifetime_status is not None:
            lifetime_status.update(status)

        # złożenie wszystkiego w 1 wiersz: identyfikatory, cechy, szansa od FACEIT i na końcu wynik
        row = {"match_id": lobby["match_id"], "started_at": lobby["started_at"]}
        row.update(build_feature_row(**inputs, map_name=lobby["map"]))
        row["f1_win_probability"] = lobby["f1_win_probability"]
        row["y"] = results[lobby["match_id"]]
        rows.append(row)
    return pd.DataFrame(rows), skipped


def missing_by_result(df: pd.DataFrame) -> pd.DataFrame:
    """
    Sprawdza, czy puste wartości w kolumnach coś mówią o wyniku meczu. Liczy udział pustych wartości
    w każdej kolumnie, osobno w meczach wygranych i przegranych przez faction1. Jeśli to, czy wartość
    jest pusta, zależy od wyniku, model nauczy się wyniku z samego braku (wyciek).
    """
    columns = [c for c in df.columns if c not in ID_COLUMNS + ["y"] and df[c].isna().any()]
    won, lost = df[df["y"] == 1], df[df["y"] == 0]
    table = pd.DataFrame({
        "kolumna": columns,
        "puste, gdy f1 wygrała": [won[c].isna().mean() for c in columns],
        "puste, gdy f1 przegrała": [lost[c].isna().mean() for c in columns],
    })
    table["różnica"] = (table["puste, gdy f1 wygrała"] - table["puste, gdy f1 przegrała"]).abs()
    return table.sort_values("różnica", ascending=False).reset_index(drop=True)


# ------------------------------------------------
# Print do terminala (opis zbioru do pracy)
# ------------------------------------------------

def print_history_status(con: sqlite3.Connection, last_start: int) -> None:
    """Wypisuje stan historii w bazie, granicę zbioru i mecze bez historii, które mimo to są przed granicą."""
    counts = dict(con.execute("SELECT history_status, COUNT(*) FROM collected_matches GROUP BY 1").fetchall())
    print(f"history_status: DONE {counts.get('DONE', 0)}, PENDING {counts.get('PENDING', 0)}, "
          f"FAILED {counts.get('FAILED', 0)}")
    print(f"Granica zbioru: start ostatniego meczu z historią, "
          f"{datetime.fromtimestamp(last_start, ZONE):%d.%m.%Y %H:%M}")
    query = "SELECT COUNT(*) FROM collected_matches WHERE history_status = 'PENDING' AND started_at <= ?"
    waiting = con.execute(query, (last_start,)).fetchone()[0]
    if waiting:
        # zwykle mecze po błędzie API (track.py przy starcie zmienia FAILED z powrotem na PENDING)
        print(f"Mecze PENDING przed granicą: {waiting}. Zostają w zbiorze jak mecze FAILED, a gdy jest ich\n"
              "więcej niż kilkadziesiąt, uruchom enrich_history przy zatrzymanym trackerze i zrób nową\n"
              "kopię bazy.")


def print_scope(total: int, kept: int, skipped: Counter) -> None:
    """Ile meczów jest w bazie, ile weszło do zbioru i z jakiego powodu reszta odpadła."""
    print(f"Mecze w bazie: {total}, w zbiorze: {kept}")
    if skipped:
        print("Poza zbiorem (powód to czas startu, kolejka albo mapa, nigdy wynik):")
        for reason, count in skipped.most_common():
            print(f"  {reason:<45} {count}")


def print_lifetime_status(status: Counter) -> None:
    """Ilu graczom w zbiorze udało się odtworzyć lifetime sprzed meczu i dlaczego reszcie nie."""
    total = sum(status.values())
    if not total:
        return
    print(f"Lifetime sprzed meczu (migawka minus mecz): {status['ok']} z {total} graczy "
          f"({status['ok'] / total:.1%})")
    for reason, count in status.most_common():
        if reason != "ok":
            print(f"  {reason:<45} {count}")


def print_summary(df: pd.DataFrame) -> None:
    """Opis zbioru do pracy: okres, mecze w kolejnych dniach, wygrane faction1, mapy i pora meczu."""
    starts = pd.to_datetime(df["started_at"], unit="s", utc=True).dt.tz_convert(ZONE)
    print(f"Okres: {starts.min():%d.%m.%Y %H:%M} - {starts.max():%d.%m.%Y %H:%M} (czas polski)")
    print("Mecze w kolejnych dniach:")
    for day, count in starts.dt.date.value_counts().sort_index().items():
        print(f"  {day:%d.%m.%Y} {count:>7}")
    print(f"faction1 wygrywa: {df['y'].mean():.1%} meczów")
    print("Mapy:")
    for name, count in df["map"].value_counts().items():
        print(f"  {name:<18} {count:>7} {count / len(df):>7.1%}")
    print("Pora meczu:")
    for part, hours in DAY_PARTS.items():
        count = df["hour"].isin(list(hours)).sum()
        print(f"  {part:<18} {count:>7} {count / len(df):>7.1%}")

def print_missing_check(df: pd.DataFrame) -> None:
    """
    Kontrola wycieku przez braki: dla każdej kolumny z pustymi wartościami porównuje, jak często jest pusta
    w meczach wygranych i przegranych przez faction1. Różnica do MISSING_DIFF_TO_CHECK to zwykle przypadek.
    Większą trzeba umieć wyjaśnić danymi sprzed meczu, inaczej sam brak zdradza wynik.
    """
    table = missing_by_result(df)
    if table.empty:
        print("Kontrola braków: żadna kolumna nie ma pustych wartości.")
        return

    threshold_pp = 100 * MISSING_DIFF_TO_CHECK
    flagged = int((table["różnica"] > MISSING_DIFF_TO_CHECK).sum())

    shown = table.head(MISSING_ROWS_SHOWN).copy()
    shown["uwaga"] = ["SPRAWDŹ" if v > MISSING_DIFF_TO_CHECK else "" for v in shown["różnica"]]
    for column in ["puste, gdy f1 wygrała", "puste, gdy f1 przegrała", "różnica"]:
        shown[column] = (100 * shown[column]).round(2)
    shown = shown.rename(columns={
        "puste, gdy f1 wygrała": "puste, wygrana f1 [%]",
        "puste, gdy f1 przegrała": "puste, przegrana f1 [%]",
        "różnica": "różnica [p.p.]",
    })

    print(f"Kontrola braków: {len(table)} kolumn z pustymi wartościami, próg {threshold_pp:g} p.p.")
    print(shown.to_string(index=False))

    hidden = len(table) - len(shown)
    if hidden > 0:
        rest_pp = 100 * table["różnica"].iloc[MISSING_ROWS_SHOWN:].max()
        print(f"... i jeszcze {hidden} kolumn z różnicą do {rest_pp:.2f} p.p.")

    if flagged:
        print(f"Status braków: UWAGA, {flagged} kolumn powyżej {threshold_pp:g} p.p. "
              "Sprawdź, czy brak da się wyjaśnić danymi sprzed meczu.")
    else:
        print(f"Status braków: OK, największa różnica {100 * table['różnica'].max():.2f} p.p.")


def main() -> None:
    """
    Cała budowa zbioru po kolei: granica zbioru -> budowa wierszy -> zapis do data/features.csv -> opis zbioru do pracy i kontrola pustych wartości. 
    Bazę otwiera tylko do odczytu, więc niczego w niej nie zmienia.
    """
    begin = time.time()

    # baza i granica zbioru
    print(f"Baza: {short_path(FROZEN_DB_PATH)}")
    con = DBManager(FROZEN_DB_PATH).connect_read_only()
    last_start = last_start_with_history(con)
    print_history_status(con, last_start)

    # budowa wierszy
    print("Budowa wierszy:")
    lifetime_status: Counter = Counter()
    df, skipped = build_features_table(con, last_start, show_progress=True, lifetime_status=lifetime_status)
    con.close()

    # ile meczów weszło i ilu graczy ma lifetime; pusty zbiór kończy program bez zapisu
    print_scope(len(df) + sum(skipped.values()), len(df), skipped)
    print_lifetime_status(lifetime_status)
    if df.empty:
        sys.exit("W zbiorze nie ma żadnego meczu.")

    # zapis zbioru (katalog data/ powstaje, jeśli go nie ma)
    FEATURES_CSV.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(FEATURES_CSV, index=False)
    print(f"Zapisano {short_path(FEATURES_CSV)}: wiersze {len(df)}, kolumny {len(df.columns)}")

    # opis zbioru do pracy i kontrola, czy puste wartości nie zdradzają wyniku
    print()
    print_summary(df)
    print()
    print_missing_check(df)
    minutes, seconds = divmod(round(time.time() - begin), 60)
    print(f"Budowa trwała {minutes} min {seconds} s.")


if __name__ == "__main__":
    main()
