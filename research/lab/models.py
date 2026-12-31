"""The model ladder and the frozen candidate. Every model is fitted on past windows only and can be saved as plain JSON plus LightGBM text."""

from __future__ import annotations

import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

BASE = ("k_logit", "fv")
GBM = dict(
    objective="binary",
    learning_rate=0.02,
    num_leaves=7,
    min_data_in_leaf=200,
    feature_fraction=0.5,
    bagging_fraction=0.7,
    bagging_freq=1,
    lambda_l2=20,
    verbose=-1,
    boost_from_average=False,
)
ROUNDS, SEEDS = 150, (1, 2, 3)


def sigmoid(z: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-z))


def logit(p: np.ndarray) -> np.ndarray:
    return np.log(p / (1 - p))


def fit_ridge(X: np.ndarray, y: np.ndarray, names: list[str], cols: list[str] | tuple[str, ...], c: float) -> dict:
    Z = X[:, [names.index(n) for n in cols]]
    s = StandardScaler().fit(Z)
    m = LogisticRegression(alpha=1 / c, max_iter=300).fit(np.clip(s.transform(Z), -5, 5), y)
    return dict(
        kind="ridge",
        cols=list(cols),
        C=c,
        mean=s.mean_.tolist(),
        scale=s.scale_.tolist(),
        coef=m.coef_[0].tolist(),
        intercept=float(m.intercept_[0]),
    )


def ridge_logit(m: dict, X: np.ndarray, names: list[str]) -> np.ndarray:
    Z = np.clip((X[:, [names.index(n) for n in m["cols"]]] - np.array(m["mean"])) / np.array(m["scale"]), -5, 5)
    return Z @ np.array(m["coef"]) + m["intercept"]


def fit_gbm(X: np.ndarray, y: np.ndarray, names: list[str], cols: list[str], threads: int = 3) -> dict:
    Z = X[:, [names.index(n) for n in cols]]
    k = X[:, names.index("k_logit")]
    q = LogisticRegression(alpha=1e-3).fit(k[:, None], y)
    off = q.decision_function(k[:, None])
    trees = [
        lgb.train(GBM | dict(seed=s, num_threads=threads), lgb.Dataset(Z, y, init_score=off), ROUNDS).model_to_string()
        for s in SEEDS
    ]
    return dict(kind="gbm", cols=list(cols), offset=[float(q.coef_[0][0]), float(q.intercept_[0])], trees=trees)


def gbm_logit(m: dict, X: np.ndarray, names: list[str]) -> np.ndarray:
    Z = X[:, [names.index(n) for n in m["cols"]]]
    r = sum(lgb.Booster(model_str=t).predict(Z, raw_score=True) for t in m["trees"]) / len(m["trees"])
    return m["offset"][0] * X[:, names.index("k_logit")] + m["offset"][1] + r


def fit_candidate(X: np.ndarray, y: np.ndarray, names: list[str], threads: int = 3) -> dict:
    """The mean of three forecasts, taken on the log-odds: a ridge on all inputs, boosted trees that start from Kalshi's price,
    and Kalshi's price with the fair value."""
    return dict(
        name="blend-1",
        names=list(names),
        n_train=int(len(y)),
        parts=[
            fit_ridge(X, y, names, names, 0.003),
            fit_gbm(X, y, names, names, threads),
            fit_ridge(X, y, names, BASE, 100.0),
        ],
    )


def predict(m: dict, X: np.ndarray, names: list[str], parts: bool = False) -> np.ndarray:
    X = np.asarray(X, float)
    L = np.stack([(ridge_logit if p["kind"] == "ridge" else gbm_logit)(p, X, names) for p in m["parts"]])
    return sigmoid(L) if parts else sigmoid(L.mean(0))


def save(m: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(m))


def load(path: Path) -> dict:
    return json.loads(path.read_text())
