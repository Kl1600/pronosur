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
        try:
            telecharger(f"https://www.football-data.co.uk/mmz4281/{s}/{lg}.csv", dest)
        except Exception as ex:
            print("Téléchargement impossible pour", lg, ":", ex, flush=True)
            continue
        # saisons passées manquantes
        for old in saisons_recentes(5)[:-1]:
            p = os.path.join(dossier, f"{lg}_{old}.csv")
            if not os.path.exists(p):
                try:
                    telecharger(f"https://www.football-data.co.uk/mmz4281/{old}/{lg}.csv", p)
                except Exception:
                    pass
    telecharger("https://www.football-data.co.uk/fixtures.csv", os.path.join(dossier, "fixtures.csv"))


# Championnats hors Europe de l'Ouest : un seul fichier par pays sur football-data (dossier « new »)
LIGUES_NEW = ["SWZ", "AUT", "DNK", "NOR", "SWE", "POL", "ROU", "BRA", "ARG", "MEX", "USA", "JPN"]


def maj_donnees_new(dossier, codes, max_age_h=12):
    """Télécharge l'historique des championnats « new » (au plus une fois toutes les 12 h)."""
    os.makedirs(dossier, exist_ok=True)
    for c in codes:
        dest = os.path.join(dossier, f"NEW_{c}.csv")
        if os.path.exists(dest) and (datetime.now().timestamp() - os.path.getmtime(dest)) < max_age_h * 3600:
            continue
        try:
            telecharger(f"https://www.football-data.co.uk/new/{c}.csv", dest)
        except Exception as ex:
            print("Téléchargement impossible pour", c, ":", ex, flush=True)


def _lire(f):
    d = pd.read_csv(f, encoding="latin1", on_bad_lines="skip")
    d.columns = [c.replace("﻿", "").replace("ï»¿", "").strip() for c in d.columns]
    return d


# Championnats dont l'historique est construit depuis ESPN (absents de football-data)
LIGUES_ESPN = {"KSA": "ksa.1"}


def charger_resultats(dossier, ligue):
    if ligue in LIGUES_ESPN:
        d = pd.read_csv(os.path.join(dossier, f"ESPN_{ligue}.csv"))
        d["Date"] = pd.to_datetime(d.Date, dayfirst=True, format="mixed")
        return d.sort_values("Date").reset_index(drop=True)
    if ligue in LIGUES_NEW:
        d = _lire(os.path.join(dossier, f"NEW_{ligue}.csv"))
        d = d.rename(columns={"Home": "HomeTeam", "Away": "AwayTeam", "HG": "FTHG", "AG": "FTAG", "Res": "FTR"})
        d = d.dropna(subset=["HomeTeam", "AwayTeam", "FTHG", "FTAG"])
        d["Date"] = pd.to_datetime(d.Date, dayfirst=True, format="mixed")
        d = d[d.Date >= pd.Timestamp(datetime.now()) - pd.Timedelta(days=365 * 5)]
        return d.sort_values("Date").reset_index(drop=True)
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
    if "HST" not in train.columns or "AST" not in train.columns:  # ligues sans tirs cadrés
        train = train.assign(HST=np.nan, AST=np.nan)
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


# Niveau approximatif de chaque championnat (échelle des buts, en log ; Premier League = 0).
# Sert seulement pour les matchs entre clubs de championnats différents (coupes d'Europe, coupes
# nationales entre divisions). C'est une estimation grossière : ces probabilités sont moins fiables.
NIVEAU_LIGUE = {
    "E0": 0.0, "SP1": -0.05, "I1": -0.07, "D1": -0.08, "F1": -0.12, "P1": -0.22, "N1": -0.25,
    "B1": -0.27, "BRA": -0.27, "T1": -0.30, "E1": -0.32, "ARG": -0.35, "SC0": -0.38, "G1": -0.38,
    "SWZ": -0.38, "AUT": -0.38, "KSA": -0.42, "DNK": -0.38, "MEX": -0.40, "D2": -0.42, "POL": -0.45, "SP2": -0.45,
    "I2": -0.45, "USA": -0.45, "JPN": -0.45, "F2": -0.48, "NOR": -0.50, "SWE": -0.50, "ROU": -0.55,
    "E2": -0.55, "E3": -0.70, "SC1": -0.70, "EC": -0.85, "SC2": -0.90, "SC3": -1.00,
}


def _grille(lh, la, rho):
    b = np.arange(11)
    mat = np.outer(poisson.pmf(b, lh), poisson.pmf(b, la))
    mat[0, 0] *= 1 - lh * la * rho; mat[0, 1] *= 1 + lh * rho
    mat[1, 0] *= 1 + la * rho; mat[1, 1] *= 1 - rho
    mat /= mat.sum()
    return [float(np.tril(mat, -1).sum()), float(np.trace(mat)), float(np.triu(mat, 1).sum())]


def predire_inter(m1, lg1, dom, m2, lg2, ext, neutre=False):
    """Match entre deux équipes de championnats (éventuellement) différents."""
    if dom not in m1["idx"] or ext not in m2["idx"]:
        return None
    i, j = m1["idx"][dom], m2["idx"][ext]
    ecart = NIVEAU_LIGUE.get(lg1, -0.5) - NIVEAU_LIGUE.get(lg2, -0.5) if lg1 != lg2 else 0.0
    home = 0.0 if neutre else m1["home"]
    lh = float(np.exp(m1["att"][i] + m2["def"][j] + ecart + home))
    la = float(np.exp(m2["att"][j] + m1["def"][i] - ecart))
    return _grille(lh, la, m1["rho"]), lh, la


def predire_inconnu(m, lg, equipe, cote, niveau_inconnu, neutre=False):
    """
    Match d'une équipe connue contre une équipe absente des données (club de division inférieure en coupe,
    club d'un championnat non suivi en coupe d'Europe). L'équipe inconnue est jouée comme une équipe moyenne
    d'un championnat de niveau `niveau_inconnu` (échelle NIVEAU_LIGUE). Estimation grossière.
    cote : "dom" si l'équipe connue reçoit, "ext" sinon.
    """
    if equipe not in m["idx"]:
        return None
    i = m["idx"][equipe]
    ecart = NIVEAU_LIGUE.get(lg, -0.5) - niveau_inconnu
    home = 0.0 if neutre else m["home"]
    d_moy = float(np.mean(m["def"]))
    if cote == "dom":
        lh = float(np.exp(m["att"][i] + d_moy + ecart + home))
        la = float(np.exp(0.0 + m["def"][i] - ecart))
    else:
        lh = float(np.exp(0.0 + m["def"][i] - ecart + home))
        la = float(np.exp(m["att"][i] + d_moy + ecart))
    return _grille(lh, la, m["rho"]), lh, la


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


def stats_tirs(res, date_ref, jours=365):
    """Moyennes de tirs (tirés / concédés) par équipe sur la dernière année. None si la ligue n'a pas les tirs."""
    if "HS" not in res.columns or "AS" not in res.columns:
        return None
    r = res[(res.Date >= date_ref - pd.Timedelta(days=jours))].dropna(subset=["HS", "AS"])
    if len(r) < 50:
        return None
    pour, contre, n = {}, {}, {}
    for h, a, hs, as_ in zip(r.HomeTeam, r.AwayTeam, r.HS, r.AS):
        for eq, f, c in ((h, hs, as_), (a, as_, hs)):
            pour[eq] = pour.get(eq, 0) + f; contre[eq] = contre.get(eq, 0) + c; n[eq] = n.get(eq, 0) + 1
    moy = float((r.HS.sum() + r.AS.sum()) / (2 * len(r)))
    dom = float(r.HS.mean()); ext = float(r.AS.mean())
    return {"pour": {e: pour[e] / n[e] for e in n if n[e] >= 5},
            "contre": {e: contre[e] / n[e] for e in n if n[e] >= 5},
            "moy": moy, "dom": dom, "ext": ext}


def tirs_attendus(st, dom, ext):
    """Nombre de tirs attendus [domicile, extérieur] (force offensive × faiblesse défensive adverse)."""
    if not st or dom not in st["pour"] or ext not in st["pour"]:
        return None
    m = st["moy"]
    sh = st["dom"] * (st["pour"][dom] / m) * (st["contre"][ext] / m)
    sa = st["ext"] * (st["pour"][ext] / m) * (st["contre"][dom] / m)
    return [round(sh, 1), round(sa, 1)]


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
def combiner(p_mod, p_mar, humains, ia_delta, poids, presse=None):
    """
    p_mod, p_mar : probas [1, N, 2]
    humains : liste de (issue_index, confiance 1-5)
    ia_delta : ajustement IA en points de % [d1, dN, d2] (ou None)
    poids : {"marche": w, "humain": bh, "ia": bi, "presse": bp}
    presse : issue majoritaire des pronostiqueurs (0, 1 ou 2) ou None
    """
    base = np.array(p_mod if p_mod else p_mar, dtype=float)
    if p_mod and p_mar:
        base = (1 - poids["marche"]) * np.array(p_mod) + poids["marche"] * np.array(p_mar)
    if ia_delta:
        base = np.clip(base + poids["ia"] * np.array(ia_delta) / 100.0, 0.01, None)
        base /= base.sum()
    if presse in (0, 1, 2):
        bp = poids.get("presse", 0.05)
        cible = np.zeros(3); cible[presse] = 1.0
        base = (1 - bp) * base + bp * cible
    if humains:
        cible = np.zeros(3); total = 0.0
        for k, c in humains:
            cible[k] += c; total += c
        cible /= total
        force = poids["humain"] * min(total / 5.0, 1.0)
        base = (1 - force) * base + force * cible
    return list(base / base.sum())


def apprendre_poids(historique, actuels, max_marche=0.5):
    """
    Cherche les poids qui auraient donné les meilleures probabilités sur les matchs déjà joués.
    Les cotes ne pèsent jamais plus de max_marche (réglage « poids_marche_max » de config.json) :
    le bot doit s'appuyer aussi sur son modèle, les pronostiqueurs, l'IA et vos pronos.
    """
    regles = [h for h in historique if h.get("resultat") is not None and h.get("p_marche")]
    actuels = {**actuels, "marche": min(actuels.get("marche", max_marche), max_marche)}
    actuels.setdefault("presse", 0.05)
    if len(regles) < 20:
        return actuels, len(regles), None
    avec_h = sum(1 for h in regles if h.get("humains"))
    avec_ia = sum(1 for h in regles if h.get("ia_delta"))
    avec_p = sum(1 for h in regles if h.get("presse") in (0, 1, 2))
    # Avec peu de matchs, le hasard peut tromper : on ne cherche le poids des cotes qu'à partir de 100 matchs
    # réglés, entre 20 % et le maximum autorisé.
    grille_m = np.arange(0.2, max_marche + 1e-9, 0.05) if len(regles) >= 100 else [actuels["marche"]]
    grille_h = np.arange(0, 0.51, 0.05) if avec_h >= 15 else [actuels["humain"]]
    grille_i = np.arange(0, 1.51, 0.25) if avec_ia >= 15 else [actuels["ia"]]
    grille_p = np.arange(0, 0.31, 0.05) if avec_p >= 15 else [actuels["presse"]]
    meilleur, best = actuels, 1e9
    for wm in grille_m:
        for bh in grille_h:
            for bi in grille_i:
                for bp in grille_p:
                    pw = {"marche": round(float(wm), 2), "humain": round(float(bh), 2), "ia": round(float(bi), 2), "presse": round(float(bp), 2)}
                    ll = 0.0
                    for h in regles:
                        q = combiner(h.get("p_modele"), h["p_marche"], [tuple(x) for x in h.get("humains", [])],
                                     h.get("ia_delta"), pw, h.get("presse"))
                        ll -= np.log(max(q[h["resultat"]], 1e-6))
                    ll /= len(regles)
                    if ll < best:
                        best, meilleur = ll, pw
    return meilleur, len(regles), best
