# CS2 Match Predictor

Aplikacja służy do szacowania szans na wygraną w meczach CS2 5v5 na platformie FACEIT, zanim mecz się zacznie. Po wklejeniu linku do meczu dane graczy są pobierane z FACEIT Data API, a w oknie widać szanse obu drużyn oraz cechy, które najmocniej na nie wpłynęły. Aplikacja działa lokalnie, na procesorze (CPU).

![Okno aplikacji](assets/gui.png)

## Modele

| Model | Rola | Uczenie | Prognoza |
|---|---|---|---|
| regresja logistyczna L1 | domyślny model aplikacji | CPU | CPU |
| XGBoost | do porównania | CPU | CPU |
| TabPack uczony na ocenach Kumo | do porównania | karta graficzna NVIDIA | CPU |

Kumo to gotowy, duży model firmy NVIDIA. Za jego pomocą oceniono zebrane mecze, a na tych ocenach nauczono TabPack, czyli zespół 32 małych sieci neuronowych.

Karta graficzna jest potrzebna tylko do uczenia w notatniku `src/ml/tabpack_kumo_trening.ipynb`, który można też uruchomić w środowisku Google Colab. Wagi nauczonych sieci TabPack są zapisane w repozytorium. Po wybraniu tego modelu w aplikacji szanse dla nowego meczu liczy z nich klasa `TabPackNet` na zwykłym procesorze, już bez Kumo.

## Wymagania i instalacja

Potrzebne są Git i Python 3.12. Na Pythonie 3.13 i 3.14 pakiety z `requirements.txt` się nie instalują.

W oknie Windows PowerShell należy uruchomić kolejno:

```powershell
git clone https://github.com/MarekKarolczuk/CS2_Match_Predictor.git
cd CS2_Match_Predictor
py -3.12 -m venv .venv
Set-ExecutionPolicy -Scope Process RemoteSigned -Force
.venv\Scripts\activate
pip install -r requirements.txt
```

`Set-ExecutionPolicy` pozwala uruchomić skrypt `activate`, który Windows domyślnie blokuje. Ustawienie działa tylko w otwartym oknie.

### Klucz API FACEIT

1. Wejść na https://developers.faceit.com, kliknąć „Login” na górnym pasku i zalogować się kontem FACEIT. Jeśli go nie ma, trzeba je założyć na https://www.faceit.com.
2. W sekcji App Studio utworzyć nową aplikację i podać jej nazwę, np. „CS2 Match Predictor”.
3. Otworzyć szczegóły tej aplikacji, przejść do panelu API Keys i utworzyć klucz typu „Server side”, a następnie go skopiować.
4. W folderze projektu stworzyć plik `.env` i otworzyć go w Notatniku:

   ```powershell
   copy .env.example .env
   notepad .env
   ```

5. Zamiast `twoj_klucz_api` wkleić skopiowany klucz ze strony. Zapisać plik (Ctrl+S). Linia w pliku ma wyglądać tak:

   ```text
   FACEIT_API_KEY=skopiowany_klucz
   ```

6. Aby sprawdzić poprawność klucza, należy uruchomić aplikację. Niżej jest wytłumaczone, jak to zrobić. Przy błędnym kluczu w aplikacji pojawia się „API nie zwróciło meczu”, a w oknie PowerShell błąd `invalid_token`. Po poprawieniu pliku `.env` trzeba uruchomić aplikację ponownie.



### Zmiana modelu

Model wybiera się w pliku `src/paths.py`, w linii `APP_MODEL_PATH`. Po zmianie trzeba uruchomić aplikację ponownie.

| Wartość | Model |
|---|---|
| `MODEL_LR_PATH` | regresja L1 (domyślnie) |
| `MODEL_XGB_PATH` | XGBoost |
| `MODEL_TABPACK_PATH` | TabPack |

## Uruchomienie

W nowym oknie PowerShell trzeba najpierw wejść do folderu projektu i ponownie włączyć środowisko `.venv`:

```powershell
cd CS2_Match_Predictor
Set-ExecutionPolicy -Scope Process RemoteSigned -Force
.venv\Scripts\activate
```

Aplikację uruchamia się komendą w terminalu, gdzie znajduje się CS2_Match_Predictor:

```powershell
python main.py
```

W polu na górze okna należy wkleić link do pokoju meczu na FACEIT i nacisnąć „Szukaj”. Obsługiwane są tylko niezakończone mecze z kolejki Europe 5v5. Pobieranie danych trwa ok. 10 s.

Komunikat „API nie zwróciło meczu” oznacza błędny klucz, błędny link albo brak internetu.

### Analiza własnego meczu

1. Skopiować z przeglądarki adres pokoju, który otwiera się po zaakceptowaniu meczu. Ma on postać `https://www.faceit.com/pl/cs2/room/1-...`, najważniejsza jest sama końcówka `1-...`, reszta nie jest potrzebna.
2. Wkleić adres w aplikacji i nacisnąć „Szukaj”. W czasie banowania widać szanse na 7 mapach z puli.
3. Po wybraniu mapy nacisnąć „Szukaj” jeszcze raz, bo okno nie odświeża się samo. Pojawia się wtedy wykres „Dlaczego” z cechami, które najmocniej wpłynęły na szanse.

### Skąd wziąć link do trwającego meczu

Konto FACEIT nie jest do tego potrzebne, a okno z prośbą o zalogowanie można zamknąć.

1. Otworzyć [ranking graczy](https://www.faceit.com/en/cs2/rank/matchmaking?country=none) dla regionu EU.
2. Wejść w profil gracza z listy i przewinąć do paska „Playing now”. Jeśli go nie ma, gracz teraz nie gra i trzeba sprawdzić następnego.
3. Kliknąć „Matchroom”. Na górze pokoju powinno być napisane „Matchmaking / EU”.
4. Skopiować adres strony i wkleić go w aplikacji, zanim mecz się skończy.

Przebieg trwającego meczu nie wpływa na szanse.

### Testy

Testy nie wymagają klucza ani bazy danych:

```powershell
python -m pytest
```

### Zbieranie danych i uczenie modeli

Ta część nie jest potrzebna do korzystania z aplikacji. Komendy uruchamia się w kolejności z tabeli:

| Komenda | Co robi | Czego wymaga |
|---|---|---|
| `python -m src.collect.track` | zapisuje do bazy zakończone mecze i statystyki graczy, działa do Ctrl+C | klucz API |
| `python -m src.collect.enrich_history` | pobiera 30 wcześniejszych gier każdego gracza | klucz API i baza |
| `python -m src.db.freeze_db` | tworzy kopię bazy, z której powstają cechy | baza i zatrzymany tracker |
| `python -m src.features.build_features` | tworzy zbiór cech `data/features.csv` | kopia bazy |
| `python -m src.ml.train` | uczy regresję i XGBoost, wypisuje wyniki walidacji | zbiór cech |
| `python -m src.ml.save_models` | zapisuje modele w folderze `data/` | zbiór cech i wagi sieci TabPack |

## Struktura projektu

```text
src/
├── collect/     pobieranie meczów i historii graczy z FACEIT
├── db/          baza danych SQLite
├── features/    obliczanie cech
├── ml/          modele, walidacja i prognoza
└── gui/         okno aplikacji
notebooks/       analiza danych, wyniki modeli i role graczy
tests/           testy
data/            zbiór cech i modele
assets/          obrazki do README
```

## Dane i pliki modeli

W repozytorium są:

| Plik w `data/` | Zawartość | Rozmiar |
|---|---|---:|
| `features.csv` | zbiór cech, 25 159 meczów | 62.5 MB |
| `features_do_podgladu.xlsx` | pierwsze 2000 meczów do podglądu w Excelu | 2.9 MB |
| `model_lr.joblib` | regresja L1 | 14 KB |
| `model_xgb.joblib` | XGBoost | 0.6 MB |
| `model_tabpack.joblib` | TabPack | 24.8 MB |
| `tabpack_kumo.npz` | wagi sieci TabPack po uczeniu | 44.5 MB |
| `tabpack_kumo_foldy.csv` | szanse z walidacji: regresja, Kumo i TabPack | 1.2 MB |

Ze względu na rozmiar poza repozytorium są dwie bazy:

| Plik w `data/` | Zawartość | Rozmiar |
|---|---|---:|
| `cs2_database.sqlite` | baza, do której zapisuje tracker | ok. 14 GB |
| `cs2_frozen_2026-11-30.sqlite` | kopia bazy, z której powstał `features.csv` | ok. 14 GB |

Bez bazy nie uruchomią się notatniki `analiza_danych.ipynb` i `role_graczy.ipynb` oraz punkt 7.1 w `wyniki_modelu.ipynb`. Ich wyniki są zapisane w plikach, więc można je przeglądać na GitHubie.

## Cechy

Na wejściu modelu jest 130 cech. Każda jest różnicą między drużynami, np. średnie K/D pierwszej drużyny minus średnie K/D drugiej. W tabeli są wybrane grupy, a pełna lista jest w `src/features/dataset_settings.py`.

| Grupa | Co obejmuje |
|---|---|
| forma | średnie z ostatnich 3, 5, 10, 20 i 30 gier dla statystyk, np. K/D i ADR |
| rywale | średni poziom przeciwników w ostatnich grach i wygrane z mocniejszymi |
| mapa | gra na mapie meczu w ostatnich 30 grach i w całej karierze |
| styl gry | sytuacje 1v1 i 1v2, otwarcia rund, granaty, oślepienia i snajperka z całej kariery |
| zmęczenie | liczba gier w bieżącej sesji (przerwy do 60 min), gry w nocy i przerwa przed sesją |
| pora gry | o ile godzin mecz odbiega od zwykłej pory gry gracza |
| party | ilu graczy z drużyny prawdopodobnie weszło na mecz razem |
| konto | wiek konta i liczba kont młodszych niż 90 dni (nowi gracze albo smurfy) |

![Najważniejsze cechy regresji](assets/najwazniejsze_cechy.png)

Pomarańczowy słupek oznacza, że większa wartość cechy zwiększa szanse drużyny, a niebieski, że je zmniejsza. Cechy są ze sobą powiązane, dlatego pojedynczej wagi nie należy oceniać w oderwaniu od reszty.

### Role i mocne strony graczy

Rolę dostaje gracz, który należy do górnych 10% swojej grupy poziomów w jednej ze statystyk z całej kariery: udział zabójstw ze snajperki (Snajper), próby otwarcia na rundę (Entry fragger), obrażenia z granatów na rundę (Support) albo sytuacje 1v1 i 1v2 na rundę (Ostatni żywy). Mocne strony to K/R, ADR i skuteczność otwarć w górnych 15% tej samej grupy, a słabe w dolnych 15%.

Grupy to poziomy 1-4, 5-7, 8-9 i 10. Oba opisy pojawiają się w aplikacji od 100 meczów i 2200 rund w karierze. Na szanse nie wpływają.

## Wyniki

W tabeli są średnie z 5 foldów walidacji kroczącej (16 770 meczów):

| Metoda | LogLoss | ROC-AUC | Accuracy |
|---|---:|---:|---:|
| regresja L1 | 0.6590 | 0.6461 | 60.53% |
| TabPack | 0.6590 | 0.6457 | 60.16% |
| XGBoost | 0.6604 | 0.6427 | 60.18% |
| samo ELO drużyn (rating z pokoju meczu) | 0.6898 | 0.5437 | 53.03% |
| szansa podana przez FACEIT | 0.6915 | 0.5384 | 52.28% |

Niższy LogLoss oznacza lepsze prognozy, a ROC-AUC i accuracy powinny być jak najwyższe. Regresja i TabPack mają ten sam LogLoss, dlatego w aplikacji została prostsza regresja.

Na 5032 najnowszych meczach (zbiór holdout) regresja ma accuracy 61.45% i LogLoss 0.6551, TabPack 61.31% i 0.6552, XGBoost 61.37% i 0.6575, a szansa podana przez FACEIT 52.92% i 0.6907. Wszystkie wyniki są w `notebooks/wyniki_modelu.ipynb`.

![Kalibracja trzech modeli](assets/kalibracja.png)

Na wykresach kalibracji porównano szansę podaną przez model z tym, jak często drużyna wygrywała. Im bliżej przerywanej linii leżą punkty, tym lepiej.

![Kalibracja szans FACEIT](assets/kalibracja_faceit.png)

Szansa podawana przez FACEIT jest zbyt bliska 50% (część treningowa, 20 127 meczów).

## Ograniczenia

- Modele nauczono tylko na meczach z kolejki Europe 5v5. Dla meczu z innej kolejki lub regionu zamiast szans pojawia się komunikat.
- Publiczne API nie podaje składu party, dlatego jest on zgadywany z historii gier. Za party uznaje się graczy z jednej drużyny, którzy w ostatnich 28 dniach co najmniej 2 razy grali po tej samej stronie. Sprawdzanych jest maks. 30 gier każdego gracza. Część party nie zostaje wykryta.
- Godziny gier są liczone w czasie polskim. U graczy ze wschodu, np. z Rosji, różnica wynosi zwykle do 2 h.
- Dane pochodzą z 9 dni (27-28.09, 23-26.11 i 28-30.11.2026) i jednego sezonu FACEIT. Od 09.12.2026 trwa nowy sezon, w którym poziomy i ELO mogą się rozkładać inaczej.
- U graczy z 1-6 grami w historii forma jest niepewna.
- Drużyny są zwykle wyrównane. W walidacji regresja miała accuracy 53.4% przy szansie 50-55% i 75.1% przy szansie ponad 70%.

## Przepływ danych

```mermaid
flowchart TB
    subgraph uczenie["Uczenie modelu"]
        direction LR
        API["FACEIT API"] --> TRACK["tracker<br/>track.py"] --> DB[("baza SQLite")] --> BUILD["zbiór cech<br/>build_features.py"] --> SAVE["modele<br/>save_models.py"]
    end
    subgraph aplikacja["Aplikacja"]
        direction LR
        LINK["link do meczu"] --> LIVE["dane z FACEIT API<br/>live_inputs.py"] --> ROW["cechy<br/>feature_row.py"] --> PREDICT["model<br/>predict.py"] --> OUT["szanse drużyn"]
    end
    uczenie -- "zapisany model" --> aplikacja
```

W obu przypadkach cechy są liczone tylko z gier zakończonych przed startem meczu.
