"""
Modele, uczone na meczach i ich lustrach, więc szansa nie zależy od tego, którą drużynę
FACEIT wpisał jako faction1:
    SymmetricLR - regresja logistyczna L1 bez wyrazu wolnego
    MirroredXGB - XGBoost, liczony na tych samych foldach i na holdoucie
    TabPackNet  - zespół małych sieci uczony na ocenach modelu Kumo
"""
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import DMatrix, XGBClassifier

from src.ml.dataset import mirror

C = 0.02   # siła kary L1, wybrana w walidacji kroczącej na treningu


class SymmetricLR:
    def __init__(self, c: float = C):
        self.pipe = make_pipeline(
            SimpleImputer(strategy="median"),   # brak = mediana z treningu, średnia z lustra wychodzi 0 (+x i -x daje 0), więc brak danych nie daje przewagi żadnej drużynie
            StandardScaler(),                   # wspólna skala, żeby kara L1 traktowała kolumny równo
            LogisticRegression(
                penalty="l1",           # zeruje wagi kolumn, które nic nie wnoszą (L2 gorsza, notatnik 2.2)
                C=c,                    # siła kary, im mniejsze C, tym mocniej (0,01-0,03 to remis, notatnik 2.2)
                solver="liblinear",     # w scikit-learn 1.5 L1 liczą tylko liblinear i saga
                fit_intercept=False,    # bez premii za wyraz wolny = 0
                random_state=16,        # stałe ziarno
            ),
        )
        self.columns: list[str] = []

    def _prepare(self, X: pd.DataFrame) -> pd.DataFrame:
        """Kolumny w kolejności z treningu, None jako NaN. Brak kolumny to głośny błąd."""
        missing = [c for c in self.columns if c not in X.columns]
        if missing:
            raise ValueError(f"Brakuje kolumn {missing}")
        return X[self.columns].astype(float)
    

    def fit(self, X: pd.DataFrame, y) -> "SymmetricLR":
        """Uczenie na meczach i ich lustrach naraz każdy mecz od strony obu drużyn."""
        self.columns = list(X.columns)          # kolejność kolumn z treningu
        X = self._prepare(X)
        X_mirror, y_mirror = mirror(X, y)     
        self.pipe.fit(pd.concat([X, X_mirror]), np.concatenate([np.asarray(y), y_mirror])) 
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        """Szansa wygranej faction1 dla każdego meczu."""
        return self.pipe.predict_proba(self._prepare(X))[:, 1]   # kolumna 1 = wygrana faction1

    def contributions(self, X: pd.DataFrame) -> pd.DataFrame:
        """
        Wkład każdej kolumny w log-chance faction1: waga razy wartość po skalowaniu.
        Suma wiersza to dokładnie logit szansy, a punktem wyjścia jest 50%.
        """
        scaled = self.pipe[:-1].transform(self._prepare(X))   # mediana i skalowanie, bez regresji
        weights = self.pipe[-1].coef_[0]                       # wagi regresji, po jednej na kolumnę
        return pd.DataFrame(scaled * weights, columns=self.columns, index=X.index)

    def weights(self) -> pd.Series:
        """Wagi kolumn na skali odchyleń standardowych."""
        return pd.Series(self.pipe[-1].coef_[0], index=self.columns)



class MirroredXGB:
    """
    XGBoost uczony na meczach i lustrach. Braki zostają puste: drzewa same uczą się, w którą stronę
    je kierować. Szansa to średnia z obu stron w skali log-szans, więc p(A) + p(B) = 1.
    """

    def __init__(self):
        self.model = XGBClassifier(n_estimators=500, max_depth=3, learning_rate=0.02, subsample=0.8,colsample_bytree=0.8, min_child_weight=10, reg_lambda=5,random_state=16)
        self.columns: list[str] = []

    def _prepare(self, X: pd.DataFrame) -> pd.DataFrame:
        """Kolumny w kolejności z treningu, None jako NaN. Brak kolumny to błąd."""
        missing = [c for c in self.columns if c not in X.columns]
        if missing:
            raise ValueError(f"Brakuje kolumn {missing}")
        return X[self.columns].astype(float)
    
    def fit(self, X: pd.DataFrame, y) -> "MirroredXGB":
        """Uczenie na meczach i ich lustrach"""
        self.columns = list(X.columns)
        X = self._prepare(X)
        X_mirror, y_mirror = mirror(X, y)
        self.model.fit(pd.concat([X, X_mirror]), np.concatenate([np.asarray(y), y_mirror]))
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        """Szansa wygranej faction1 dla każdego meczu."""
        X = self._prepare(X)
        a = np.clip(self.model.predict_proba(X)[:, 1], 1e-7, 1 - 1e-7)           # szansa faction1, zmienia zakres, żeby w logitach nie było dzielenia przez 0
        b = np.clip(self.model.predict_proba(-X)[:, 1], 1e-7, 1 - 1e-7)          # szansa faction2, zmienia zakres, żeby w logitach nie było dzielenia przez 0
        logit = (np.log(a / (1 - a)) - np.log(b / (1 - b))) / 2                  # średnia z obu stron meczu, liczona na logitach
        return 1 / (1 + np.exp(-logit))
    
    def contributions(self, X: pd.DataFrame) -> pd.DataFrame:
        """Wkład każdej kolumny w logit szansy faction1, średnia z meczu i jego lustra."""
        X = self._prepare(X)
        booster = self.model.get_booster()
        a = booster.predict(DMatrix(X), pred_contribs=True)[:, :-1]      # ostatnia kolumna to stała, lustro ją znosi
        b = booster.predict(DMatrix(-X), pred_contribs=True)[:, :-1]
        return pd.DataFrame((a - b) / 2, columns=self.columns, index=X.index)

class TabPackNet:
    """
    Zespół małych sieci neuronowych, od 1 do 3 warstw ukrytych. Wynik to średnia ich logitów.
    Szanse są liczone z gotowych wag, uczenie jest w notatnkiku (tabpack_kumo_trening.ipynb).
    """
    def __init__(self, path):
        file = dict(np.load(path))                      # od razu do pamięci, bo npz czyta plik przy każdym użyciu tablicy
        self.columns = file["columns"].tolist()         # kolejność kolumn z treningu
        self.scale = file["scale"]                      # odchylenia kolumn z treningu
        self.nets = []
        for i, layers in enumerate(file["layers"]):     # liczba warstw ukrytych i-tej sieci
            hidden = [(file[f"W{k}"][i], file[f"b{k}"][i]) for k in range(1, layers + 1)]
            self.nets.append((hidden, file["W_out"][i], file["b_out"][i]))

    def _prepare(self, X: pd.DataFrame) -> np.ndarray:
        """Skala z treningu. Brak danych to 0, czyli brak różnicy między drużynami."""
        return np.clip(X[self.columns].astype(float).fillna(0).to_numpy() / self.scale, -4, 4)

    def _average(self, Z: np.ndarray) -> np.ndarray:
        """Średni logit wszystkich sieci, liczony tylko z jednej strony meczu."""
        outputs = []
        for hidden, W_out, b_out in self.nets:
            x = Z
            for W, b in hidden:
                x = np.maximum(x @ W + b, 0)            # warstwa ukryta, ReLU zeruje ujemne sygnały
            outputs.append(x @ W_out + b_out)
        return np.mean(outputs, axis=0)

    def _logit(self, Z: np.ndarray) -> np.ndarray:
        """Logit szansy faction1: średnia z meczu i jego lustra."""
        return (self._average(Z) - self._average(-Z)) / 2

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        """Szansa wygranej faction1 dla każdego meczu."""
        return 1 / (1 + np.exp(-self._logit(self._prepare(X))))

    def contributions(self, X: pd.DataFrame) -> pd.DataFrame:
        """Wkład kolumny: o ile zmieniłby się logit szansy, gdyby drużyny były w niej równe (różnica 0)."""
        parts = []
        for match in self._prepare(X):
            equal = np.tile(match, (len(match), 1))     # ten sam mecz w tylu wierszach, ile jest kolumn
            np.fill_diagonal(equal, 0)                  # w i-tym wierszu i-ta kolumna ma różnicę 0
            parts.append(self._logit(match) - self._logit(equal))
        return pd.DataFrame(parts, columns=self.columns, index=X.index)