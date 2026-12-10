"""
Modèle v2 : Dixon-Coles entraîné sur des "buts ajustés" =
    a * buts réels + (1 - a) * k * tirs cadrés
(k = buts par tir cadré moyen en Ligue 1). Les tirs cadrés mesurent mieux la
qualité réelle d'une équipe que les buts, qui contiennent beaucoup de chance.
"""
import sys

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson

from modele import charger, predire


def entrainer_v2(train, date_ref, a=0.5, demi_vie=365):
    equipes = sorted(set(train.HomeTeam) | set(train.AwayTeam))
    idx = {e: i for i, e in enumerate(equipes)}
    n = len(equipes)
    h = train.HomeTeam.map(idx).values
    aw = train.AwayTeam.map(idx).values
    k = (train.FTHG.sum() + train.FTAG.sum()) / (train.HST.sum() + train.AST.sum())
    x = a * train.FTHG.values + (1 - a) * k * train.HST.values
    y = a * train.FTAG.values + (1 - a) * k * train.AST.values
    w = np.exp(-np.log(2) * (date_ref - train.Date).dt.days.values / demi_vie)

    def nll(p):
        att = p[:n] - p[:n].mean(); dfn = p[n:2 * n]; home = p[2 * n]
        lh = np.exp(att[h] + dfn[aw] + home); la = np.exp(att[aw] + dfn[h])
        return -(w * (x * np.log(lh) - lh + y * np.log(la) - la)).sum()

    res = minimize(nll, np.r_[np.zeros(2 * n), 0.2], method="L-BFGS-B",
                   bounds=[(-3, 3)] * (2 * n) + [(-1, 1)])
    p = res.x
    return {"idx": idx, "att": p[:n] - p[:n].mean(), "def": p[n:2 * n], "home": p[2 * n],
            "rho": -0.08}  # correction des petits scores, valeur typique estimée sur les buts


def backtest_v2(df, a, debut="2021-07-01", fenetre_annees=4, demi_vie=365):
    df = df.dropna(subset=["HST", "AST", "FTHG", "FTAG"])
    test = df[df.Date >= debut].copy()
    test["semaine"] = test.Date.dt.to_period("W")
    out = []
    for _, bloc in test.groupby("semaine"):
        d0 = bloc.Date.min()
        train = df[(df.Date < d0) & (df.Date >= d0 - pd.Timedelta(days=365 * fenetre_annees))]
        m = entrainer_v2(train, d0, a, demi_vie)
        for _, r in bloc.iterrows():
            p = predire(m, r.HomeTeam, r.AwayTeam)
            if p is not None:
                out.append({**r.to_dict(), "pH": p[0], "pD": p[1], "pA": p[2]})
    return pd.DataFrame(out)


if __name__ == "__main__":
    df = charger(sys.argv[1])
    for a in [float(v) for v in sys.argv[2:]]:
        backtest_v2(df, a).to_csv(f"backtest_a{a}.csv", index=False)
        print("fini", a)
