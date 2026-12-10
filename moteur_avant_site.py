"""
Moteur du bot : données, modèle Dixon-Coles (buts + tirs cadrés), combinaison
modèle / marché / pronos humains / IA, et apprentissage automatique des poids.
"""
import glob
import io
import os
import urllib.request
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson

UA = {"User-Agent": "Mozilla/5.0"}
ISSUES = ["1", "N", "2"]


# ---------------------------------------------------------------- données
def saison_code(d=None):
    d = d or datetime.now()
    a = d.year % 100 if d.month >= 7 else (d.year - 1) % 100
    return f"{a:02d}{(a + 1) % 100:02d}"


def saisons_recentes(n=5):
    d = datetime.now()
    out = []
    for i in range(n):
        out.append(saison_code(d.replace(year=d.year - i)))
    return out[::-1]


def telecharger(url, dest):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        contenu = r.read()
    with open(dest, "wb") as f:
        f.write(contenu)
    return contenu


def maj_donnees(dossier, ligues):
    """Télécharge la saison en cours (résultats) + les prochains matchs avec cotes."""
    os.makedirs(dossier, exist_ok=True)
    s = saison_code()
    for lg in ligues:
        dest = os.path.join(dossier, f"{lg}_{s}.csv")
        telecharger(f"https://www.football-data.co.uk/mmz4281/{s}/{lg}.csv", dest)
        # saisons passées manquantes
        for old in saisons_recentes(5)[:-1]:
            p = os.path.join(dossier, f"{lg}_{old}.csv")
            if not os.path.exists(p):
                try:
                    telecharger(f"https://www.football-data.co.uk/mmz4281/{old}/{lg}.csv", p)
                except Exception:
                    pass
    telecharger("https://www.football-data.co.uk/fixtures.csv", os.path.join(dossier, "fixtures.csv"))


def _lire(f):
    d = pd.read_csv(f, encoding="latin1", on_bad_lines="skip")
    d.columns = [c.replace("﻿", "").replace("ï»¿", "").strip() for c in d.columns]
    return d


def charger_resultats(dossier, ligue):
    fr = []
    for f in sorted(glob.glob(os.path.join(dossier, f"{ligue}_*.csv"))):
        if os.path.basename(f).split("_")[1][:4] in saisons_recentes(5):
            fr.append(_lire(f))
    df = pd.concat(fr, ignore_index=True).dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG"])
    df["Date"] = pd.to_datetime(df.Date, dayfirst=True, format="mixed")
    return df.sort_values("Date").reset_index(drop=True)


def charger_fixtures(dossier, ligues):
    f = os.path.join(dossier, "fixtures.csv")
    if not os.path.exists(f):
        return pd.DataFrame()
    d = _lire(f)
    d = d[d.Div.isin(ligues)].copy()
    d["Date"] = pd.to_datetime(d.Date, dayfirst=True, format="mixed")
    # football-data donne l'heure anglaise -> heure de Paris
    try:
        from zoneinfo import ZoneInfo
        def to_paris(r):
            try:
                t = datetime.strptime(str(r.get("Time", "")).strip()[:5], "%H:%M").time()
            except Exception:
                return r.Date
            dt = datetime.combine(r.Date.date(), t)
            return dt.replace(tzinfo=ZoneInfo("Europe/London")).astimezone(ZoneInfo("Europe/Paris")).replace(tzinfo=None)
        d["CoupEnvoi"] = d.apply(to_paris, axis=1)
    except Exception:
        d["CoupEnvoi"] = d.Date
    return d


# ---------------------------------------------------------------- modèle
def entrainer(train, date_ref, a=0.5, demi_vie=365):
    equipes = sorted(set(train.HomeTeam) | set(train.AwayTeam))
    idx = {e: i for i, e in enumerate(equipes)}
    n = len(equipes)
    h = train.HomeTeam.map(idx).values
    aw = train.AwayTeam.map(idx).values
    tirs = train[["HST", "AST"]].notna().all(axis=1).values
    hst = train.HST.fillna(0).values; ast = train.AST.fillna(0).values
    k = (train.FTHG[tirs].sum() + train.FTAG[tirs].sum()) / max(hst[tirs].sum() + ast[tirs].sum(), 1)
    aa = np.where(tirs, a, 1.0)
    x = aa * train.FTHG.values + (1 - aa) * k * hst
    y = aa * train.FTAG.values + (1 - aa) * k * ast
    w = np.exp(-np.log(2) * (date_ref - train.Date).dt.days.values / demi_vie)

    def nll(p):
        att = p[:n] - p[:n].mean(); dfn = p[n:2 * n]; home = p[2 * n]
        lh = np.exp(att[h] + dfn[aw] + home); la = np.exp(att[aw] + dfn[h])
        return -(w * (x * np.log(lh) - lh + y * np.log(la) - la)).sum()

    res = minimize(nll, np.r_[np.zeros(2 * n), 0.2], method="L-BFGS-B",
                   bounds=[(-3, 3)] * (2 * n) + [(-1, 1)])
    p = res.x
    return {"idx": idx, "att": p[:n] - p[:n].mean(), "def": p[n:2 * n], "home": p[2 * n],
            "rho": -0.08, "date": str(date_ref.date()), "n_matchs": int(len(train))}


def predire(m, dom, ext):
    if dom not in m["idx"] or ext not in m["idx"]:
        return None
    i, j = m["idx"][dom], m["idx"][ext]
    lh = np.exp(m["att"][i] + m["def"][j] + m["home"])
    la = np.exp(m["att"][j] + m["def"][i])
    b = np.arange(11)
    mat = np.outer(poisson.pmf(b, lh), poisson.pmf(b, la))
    r = m["rho"]
    mat[0, 0] *= 1 - lh * la * r; mat[0, 1] *= 1 + lh * r
    mat[1, 0] *= 1 + la * r; mat[1, 1] *= 1 - r
    mat /= mat.sum()
    return [float(np.tril(mat, -1).sum()), float(np.trace(mat)), float(np.triu(mat, 1).sum())], float(lh), float(la)


def proba_marche(r):
    for cols in (["PSH", "PSD", "PSA"], ["AvgH", "AvgD", "AvgA"], ["B365H", "B365D", "B365A"]):
        if all(c in r and pd.notna(r[c]) for c in cols):
            inv = np.array([1 / float(r[c]) for c in cols])
            return list(inv / inv.sum())
    return None


def meilleures_cotes(r):
    # cote moyenne du marché (la cote "max" contient souvent des cotes isolées irréalistes)
    for cols in (["AvgH", "AvgD", "AvgA"], ["B365H", "B365D", "B365A"]):
        if all(c in r and pd.notna(r[c]) for c in cols):
            return [float(r[c]) for c in cols]
    return None


# ---------------------------------------------------------------- combinaison
def combiner(p_mod, p_mar, humains, ia_delta, poids):
    """
    p_mod, p_mar : probas [1, N, 2]
    humains : liste de (issue_index, confiance 1-5)
    ia_delta : ajustement IA en points de % [d1, dN, d2] (ou None)
    poids : {"marche": w, "humain": bh, "ia": bi}
    """
    base = np.array(p_mod if p_mod else p_mar, dtype=float)
    if p_mod and p_mar:
        base = (1 - poids["marche"]) * np.array(p_mod) + poids["marche"] * np.array(p_mar)
    if ia_delta:
        base = np.clip(base + poids["ia"] * np.array(ia_delta) / 100.0, 0.01, None)
        base /= base.sum()
    if humains:
        cible = np.zeros(3); total = 0.0
        for k, c in humains:
            cible[k] += c; total += c
        cible /= total
        force = poids["humain"] * min(total / 5.0, 1.0)
        base = (1 - force) * base + force * cible
    return list(base / base.sum())


def apprendre_poids(historique, actuels):
    """Cherche les poids qui auraient donné les meilleures probabilités sur les matchs déjà joués."""
    regles = [h for h in historique if h.get("resultat") is not None and h.get("p_marche")]
    if len(regles) < 20:
        return actuels, len(regles), None
    avec_h = sum(1 for h in regles if h.get("humains"))
    avec_ia = sum(1 for h in regles if h.get("ia_delta"))
    grille_m = np.arange(0, 1.01, 0.1)
    grille_h = np.arange(0, 0.51, 0.05) if avec_h >= 15 else [actuels["humain"]]
    grille_i = np.arange(0, 1.51, 0.25) if avec_ia >= 15 else [actuels["ia"]]
    meilleur, best = actuels, 1e9
    for wm in grille_m:
        for bh in grille_h:
            for bi in grille_i:
                pw = {"marche": float(wm), "humain": float(bh), "ia": float(bi)}
                ll = 0.0
                for h in regles:
                    q = combiner(h.get("p_modele"), h["p_marche"], [tuple(x) for x in h.get("humains", [])],
                                 h.get("ia_delta"), pw)
                    ll -= np.log(max(q[h["resultat"]], 1e-6))
                ll /= len(regles)
                if ll < best:
                    best, meilleur = ll, pw
    return meilleur, len(regles), best
