# CS2 Match Predictor

Program szacuje przed startem meczu CS2 w kolejce FACEIT Europe 5v5, która drużyna wygra. Model uczy się na 25 159 meczach z okresu od 27.09.2026 do 30.11.2026 (9 dni zbierania), a w bazie są też migawki statystyk 159 580 graczy z FACEIT Data API. Mecz opisuje 130 cech, każda to różnica między drużynami (`A - B`), a model jest oceniany zawsze na meczach nowszych niż te, na których się uczył.

![Widok aplikacji](assets/gui.png)

Okno pokazuje szanse na mapach z puli oraz składy z poziomem, rolą, mocnymi i słabymi stronami graczy. Po wyborze mapy widać też 5 cech, które najmocniej wpłynęły na wynik.

## Przepływ danych

```mermaid
flowchart LR
    COLLECT["track.py<br/>enrich_history.py"] --> DB[("SQLite<br/>poza repo")]
    DB --> BUILD["build_features.py"]
    BUILD --> CSV["data/<br/>features.csv"]
    CSV --> TRAIN["train.py"]
    TRAIN --> MODEL["data/<br/>model.joblib"]
    MODEL --> PREDICT["predict.py"]
    PREDICT --> OUT["GUI / CLI"]

    LIVE["live_inputs.py<br/>(trwający mecz)"] --> ROW["feature_row.py<br/>build_feature_row"]
    ROW --> PREDICT
    BUILD -. "ta sama funkcja" .- ROW
```

Do treningu i do prognozy na żywo cechy liczy ta sama funkcja `build_feature_row`. Bierze tylko gry zakończone przed startem meczu (`finished_at < started_at`), co sprawdza `tests/test_leakage.py`.

## Od czego zacząć

Notatniki są zapisane razem z wynikami, można je czytać na GitHubie bez uruchamiania.

1. [`notebooks/analiza_danych.ipynb`](notebooks/analiza_danych.ipynb): zbiór, grupy cech, braki, podział po czasie.
2. [`notebooks/wyniki_modelu.ipynb`](notebooks/wyniki_modelu.ipynb): porównanie modeli, kalibracja, błędy, wagi cech, holdout.
3. [`notebooks/role_graczy.ipynb`](notebooks/role_graczy.ipynb): progi ról oraz mocnych i słabych stron graczy.
4. [`src/features/`](src/features) i [`src/ml/`](src/ml): liczenie cech, trening i predykcja.
5. [`main.py`](main.py), [`src/gui/`](src/gui) i [`tests/`](tests): aplikacja i testy, a w [`tests/test_data/`](tests/test_data) przykładowe odpowiedzi API w JSON.

## Wyniki

Walidacja, średnia z 5 foldów `TimeSeriesSplit` (16 770 meczów):

![Wyniki walidacji](assets/wyniki_walidacja.png)

Holdout, 5 032 najnowsze mecze:

![Wyniki na holdoucie](assets/wyniki_holdout.png)

`MirroredXGB` to XGBoost, `rating` to sam rating drużyn, a `FACEIT` to prognoza FACEIT.

Regresja i XGBoost wypadły w walidacji prawie tak samo (regresja lepsza w 3 z 5 foldów), więc w aplikacji jest prostszy model, z którego da się odczytać wagi. Accuracy ma wyższe o 7,5 p.p. od samego ratingu i o 8,3 p.p. od prognozy FACEIT. Gdy daje jednej z drużyn ponad 70%, trafia w 75,1% meczów (2 266 meczów walidacji).

![Kalibracja modelu](assets/kalibracja_modelu.png)

Szansa według modelu i rzeczywisty odsetek wygranych w walidacji: ECE 0,0082, nachylenie 0,961 (ideał to 1).

![Najważniejsze cechy modelu](assets/najwazniejsze_cechy.png)

15 największych wag regresji. Model używa 74 ze 130 cech, reszta ma wagę 0.

## Uruchomienie i pliki

Potrzebny jest Python 3.12.

```bash
pip install -r requirements.txt
python -m pytest                            # 126 testów, bez klucza API i bazy
```

Do prognozy trzeba skopiować `.env.example` do `.env` i wpisać swój `FACEIT_API_KEY`. Mecz nie może być zakończony.

```bash
python -m src.ml.predict <link_lub_id>      # prognoza w konsoli
python main.py                              # aplikacja okienkowa
```

W repozytorium są:

- `data/model.joblib`: wytrenowany model,
- `data/features.csv`: zbiór cech do treningu i notatników,
- `data/features_do_podgladu.xlsx`: podgląd tabeli cech w Excelu.

Poza repozytorium są bazy SQLite (11 tabel, ok. 14,2 GB każda). Bez kopii `data/cs2_frozen_2026-11-30.sqlite` nie da się przeliczyć notatników od zera ani zbudować `features.csv`.
