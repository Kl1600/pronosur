"""
Méta-modèle : le bot apprend tout seul comment combiner ses sources pour le résultat 1/N/2.

Sources (toutes connues AVANT le match) :
  - les cotes du marché,
  - le modèle Dixon-Coles (réentraîné au fil de l'eau, sans voir le futur),
  - la forme récente (points, buts, tirs cadrés sur les 5 derniers matchs),
  - le repos (jours depuis le dernier match).

Il apprend sur les saisons passées en respectant l'ordre du temps, puis il est testé sur les matchs les plus
récents (20 %) qu'il n'a jamais vus. On ne l'utilise que s'il fait mieux que les cotes seules sur ce test.
Il se réentraîne chaque semaine : les derniers résultats entrent dans l'apprentissage.
"""
import json
import os
import time

import numpy as np
import pandas as pd
from scipy.optimize import minimize

import moteur

N_FORME = 5
NOMS = [
    "cotes : domicile", "cotes : nul", "modèle : domicile", "modèle : nul",
    "forme (points)", "forme (buts)", "forme (tirs cadrés)", "repos",
]


def _logit3(p):
    p = np.clip(np.asarray(p, float), 1e-4, 1)
    p = p / p.sum()
    return [np.log(p[0] / p[2]), np.log(p[1] / p[2])]


class Forme:
    """Forme des équipes calculée match après match (seulement avec les matchs déjà joués)."""

    def __init__(self):
        self.h = {}

    def avant(self, eq, date):
        """(points, écart de buts, écart de tirs cadrés) moyens sur les 5 derniers matchs, et jours de repos."""
        xs = self.h.get(eq, [])[-N_FORME:]
        if not xs:
            return 1.3, 0.0, 0.0, 7.0
        pts = np.mean([x[0] for x in xs])
        gd = np.mean([x[1] for x in xs])
        tir = np.mean([x[2] for x in xs if x[2] is not None]) if any(x[2] is not None for x in xs) else 0.0
        repos = min((date - self.h[eq][-1][3]).days, 14)
        return pts, gd, tir, repos

    def ajouter(self, r):
        hg, ag = int(r["FTHG"]), int(r["FTAG"])
        hst = r["HST"] if pd.notna(r.get("HST")) else None
        ast = r["AST"] if pd.notna(r.get("AST")) else None
        dt = None if hst is None or ast is None else float(hst - ast)
        ph = 3 if hg > ag else 1 if hg == ag else 0
        pa = 3 if ag > hg else 1 if hg == ag else 0
        self.h.setdefault(r["HomeTeam"], []).append((ph, hg - ag, dt, r["Date"]))
        self.h.setdefault(r["AwayTeam"], []).append((pa, ag - hg, None if dt is None else -dt, r["Date"]))


def variables(p_mar, p_mod, fd, fe):
    """Vecteur des variables d'un match (fd / fe = forme domicile / extérieur)."""
    x = _logit3(p_mar) + _logit3(p_mod if p_mod else p_mar)
    x += [(fd[0] - fe[0]) / 3, (fd[1] - fe[1]) / 2, (fd[2] - fe[2]) / 5, (fd[3] - fe[3]) / 7]
    return x


def exemples_ligue(res, refit_jours=28, debut_min=200):
    """
    Parcourt une ligue dans l'ordre du temps. Le modèle est réentraîné tous les `refit_jours` jours
    avec les seuls matchs déjà joués. Renvoie [(date, x, y)].
    """
    out, forme, mod, date_mod = [], Forme(), None, None
    for i, r in enumerate(res.to_dict("records")):
        d = r["Date"]
        if i >= debut_min and (mod is None or (d - date_mod).days >= refit_jours):
            try:
                mod = moteur.entrainer(res.iloc[:i], d)
                date_mod = d
            except Exception:
                pass
        pm = moteur.proba_marche(r)
        if pm and mod is not None:
            pr = moteur.predire(mod, r["HomeTeam"], r["AwayTeam"])
            fd, fe = forme.avant(r["HomeTeam"], d), forme.avant(r["AwayTeam"], d)
            y = 0 if r["FTHG"] > r["FTAG"] else 1 if r["FTHG"] == r["FTAG"] else 2
            out.append((d, variables(pm, pr[0] if pr else None, fd, fe), y))
        forme.ajouter(r)
    return out


def _proba(W, X):
    # einsum plutôt que @ : évite les faux avertissements « overflow in matmul » d'Apple Accelerate sur Mac
    z = np.c_[np.einsum("ij,j->i", X, W[:, 0]), np.einsum("ij,j->i", X, W[:, 1]), np.zeros(len(X))]
    z -= z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def ajuster(X, y, l2=2.0):
    """Régression logistique 1/N/2 (biais inclus), avec pénalité L2 vers « les cotes telles quelles »."""
    X1 = np.c_[X, np.ones(len(X))]
    k = X1.shape[1]
    # point de départ et cible de la pénalité : les cotes seules (logit domicile -> 1, logit nul -> 1)
    W0 = np.zeros((k, 2)); W0[0, 0] = 1; W0[1, 1] = 1
    Y = np.eye(3)[y]

    def f(w):
        W = w.reshape(k, 2)
        P = _proba(W, X1)
        ll = -(Y * np.log(np.clip(P, 1e-9, 1))).sum() / len(X1)
        pen = l2 * ((W - W0) ** 2).sum() / len(X1)
        G = np.einsum("ij,ik->jk", X1, (P - Y)[:, :2]) / len(X1) + 2 * l2 * (W - W0) / len(X1)
        return ll + pen, G.ravel()

    r = minimize(f, W0.ravel(), jac=True, method="L-BFGS-B")
    return r.x.reshape(k, 2)


def evaluer(P, y):
    P = np.asarray(P)
    return {"n": int(len(y)), "logloss": float(-np.mean(np.log(np.clip(P[np.arange(len(y)), y], 1e-9, 1)))),
            "reussite": float(np.mean(P.argmax(axis=1) == y))}


def apprendre(dossier, ligues, f_sortie=None, journal=print):
    """Apprend le méta-modèle sur toutes les ligues, le teste, et l'enregistre s'il bat les cotes."""
    t0 = time.time()
    ex = []
    for lg in ligues:
        try:
            res = moteur.charger_resultats(dossier, lg)
        except Exception:
            continue
        if len(res) < 400 or not any(c in res.columns for c in ("PSH", "AvgH", "B365H")):
            continue
        e = exemples_ligue(res)
        ex += e
        journal(f"Apprentissage : {lg} {len(e)} matchs")
    if len(ex) < 1000:
        return None
    ex.sort(key=lambda t: t[0])
    X = np.array([e[1] for e in ex]); y = np.array([e[2] for e in ex])
    c = int(len(ex) * 0.8)
    W = ajuster(X[:c], y[:c])
    Xt = np.c_[X[c:], np.ones(len(X) - c)]
    p_meta = _proba(W, Xt)
    # cotes seules et combinaison actuelle (80 % cotes, 20 % modèle) sur les mêmes matchs
    lm = X[c:, :2]; p_mar = np.c_[np.exp(lm), np.ones(len(lm))]; p_mar /= p_mar.sum(1, keepdims=True)
    lo = X[c:, 2:4]; p_mod = np.c_[np.exp(lo), np.ones(len(lo))]; p_mod /= p_mod.sum(1, keepdims=True)
    p_mix = 0.8 * p_mar + 0.2 * p_mod
    test = {"meta": evaluer(p_meta, y[c:]), "cotes": evaluer(p_mar, y[c:]), "modele": evaluer(p_mod, y[c:]),
            "actuel": evaluer(p_mix, y[c:]),
            "du": str(ex[c][0].date()), "au": str(ex[-1][0].date())}
    meilleur = test["meta"]["logloss"] < min(test["cotes"]["logloss"], test["actuel"]["logloss"]) - 0.0005
    # version finale : réapprise sur tous les matchs (les plus récents compris)
    W_tout = ajuster(X, y)
    sortie = {"W": W_tout.tolist(), "noms": NOMS, "actif": bool(meilleur), "test": test,
              "n": int(len(ex)), "appris_le": time.strftime("%Y-%m-%d %H:%M"), "duree_s": round(time.time() - t0)}
    if f_sortie:
        with open(f_sortie, "w", encoding="utf-8") as f:
            json.dump(sortie, f, ensure_ascii=False, indent=1)
    return sortie


def predire(meta, p_mar, p_mod, fd, fe):
    """Probabilités 1/N/2 du méta-modèle pour un match à venir (None s'il n'est pas actif)."""
    if not meta or not meta.get("actif") or not p_mar:
        return None
    W = np.array(meta["W"])
    x = np.array(variables(p_mar, p_mod, fd, fe) + [1.0])[None, :]
    return [float(v) for v in _proba(W, x)[0]]


def forme_actuelle(res):
    """Forme de chaque équipe à aujourd'hui, à partir des résultats d'une ligue."""
    f = Forme()
    for r in res.to_dict("records"):
        f.ajouter(r)
    return f
