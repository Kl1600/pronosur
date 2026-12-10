"""
Modèle Dixon-Coles (Poisson amélioré) pour la Ligue 1 + backtest walk-forward.
- Forces d'attaque/défense par équipe, avantage domicile, correction des petits scores (rho)
- Pondération temporelle : les matchs récents comptent plus (demi-vie ~ 1 an par défaut)
- Backtest : chaque semaine, le modèle est ré-entraîné UNIQUEMENT sur les matchs passés,
  puis prédit les matchs de la semaine. Aucune fuite d'information.
"""
import glob
import os
import sys

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson

MAX_BUTS = 10


def charger(dossier):
    frames = []
    for f in sorted(glob.glob(os.path.join(dossier, "F1_*.csv"))):
        d = pd.read_csv(f, encoding="latin1")
        d["Saison"] = os.path.basename(f)[3:7]
        frames.append(d)
    df = pd.concat(frames, ignore_index=True)
    df = df.dropna(subset=["HomeTeam", "AwayTeam"])
    df["Date"] = pd.to_datetime(df["Date"], dayfirst=True)
    return df.sort_values("Date").reset_index(drop=True)


def _tau(x, y, lh, la, rho):
    t = np.ones_like(lh)
    m = (x == 0) & (y == 0); t[m] = 1 - lh[m] * la[m] * rho
    m = (x == 0) & (y == 1); t[m] = 1 + lh[m] * rho
    m = (x == 1) & (y == 0); t[m] = 1 + la[m] * rho
    m = (x == 1) & (y == 1); t[m] = 1 - rho
    return np.clip(t, 1e-10, None)


def entrainer(train, date_ref, demi_vie_jours=365):
    equipes = sorted(set(train.HomeTeam) | set(train.AwayTeam))
    idx = {e: i for i, e in enumerate(equipes)}
    n = len(equipes)
    h = train.HomeTeam.map(idx).values
    a = train.AwayTeam.map(idx).values
    x = train.FTHG.values.astype(int)
    y = train.FTAG.values.astype(int)
    age = (date_ref - train.Date).dt.days.values
    w = np.exp(-np.log(2) * age / demi_vie_jours)

    def nll(p):
        att = p[:n]; dfn = p[n:2 * n]; home = p[2 * n]; rho = p[2 * n + 1]
        att = att - att.mean()
        lh = np.exp(att[h] + dfn[a] + home)
        la = np.exp(att[a] + dfn[h])
        ll = (np.log(_tau(x, y, lh, la, rho))
              + x * np.log(lh) - lh + y * np.log(la) - la)
        return -(w * ll).sum()

    p0 = np.concatenate([np.zeros(n), np.zeros(n), [0.2, -0.05]])
    bornes = [(-3, 3)] * (2 * n) + [(-1, 1), (-0.3, 0.3)]
    res = minimize(nll, p0, method="L-BFGS-B", bounds=bornes)
    p = res.x
    att = p[:n] - p[:n].mean()
    return {"idx": idx, "att": att, "def": p[n:2 * n], "home": p[2 * n], "rho": p[2 * n + 1]}


def predire(m, dom, ext):
    """Renvoie (P domicile, P nul, P extérieur) ou None si équipe inconnue (promue)."""
    if dom not in m["idx"] or ext not in m["idx"]:
        return None
    i, j = m["idx"][dom], m["idx"][ext]
    lh = np.exp(m["att"][i] + m["def"][j] + m["home"])
    la = np.exp(m["att"][j] + m["def"][i])
    buts = np.arange(MAX_BUTS + 1)
    mat = np.outer(poisson.pmf(buts, lh), poisson.pmf(buts, la))
    rho = m["rho"]
    mat[0, 0] *= 1 - lh * la * rho
    mat[0, 1] *= 1 + lh * rho
    mat[1, 0] *= 1 + la * rho
    mat[1, 1] *= 1 - rho
    mat /= mat.sum()
    return np.tril(mat, -1).sum(), np.trace(mat), np.triu(mat, 1).sum(), lh, la


def backtest(df, debut="2021-07-01", fenetre_annees=4, demi_vie=365):
    test = df[df.Date >= debut].copy()
    test["semaine"] = test.Date.dt.to_period("W")
    lignes = []
    for sem, bloc in test.groupby("semaine"):
        date_ref = bloc.Date.min()
        train = df[(df.Date < date_ref) & (df.Date >= date_ref - pd.Timedelta(days=365 * fenetre_annees))]
        m = entrainer(train, date_ref, demi_vie)
        for _, r in bloc.iterrows():
            p = predire(m, r.HomeTeam, r.AwayTeam)
            if p is None:
                continue
            lignes.append({**r.to_dict(), "pH": p[0], "pD": p[1], "pA": p[2], "xG_dom": p[3], "xG_ext": p[4]})
    return pd.DataFrame(lignes)


if __name__ == "__main__":
    dossier = sys.argv[1] if len(sys.argv) > 1 else "data"
    df = charger(dossier)
    res = backtest(df)
    res.to_csv("backtest.csv", index=False)
    print(len(res), "matchs prédits")
