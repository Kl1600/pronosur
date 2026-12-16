"""
Stats de match autres que les buts : tirs, tirs cadrés, corners, cartons jaunes (par équipe et pour le match).

Pour chaque équipe : moyenne de ce qu'elle produit (« pour ») et de ce qu'elle concède (« contre ») sur la
dernière année, ramenée vers la moyenne de la ligue quand elle a peu de matchs (k matchs « fictifs »).
Valeur attendue d'une équipe = moyenne ligue (domicile ou extérieur) × force pour × faiblesse adverse.
Le nombre réel varie plus qu'une loi de Poisson : on utilise une loi binomiale négative, dont la dispersion
est apprise sur l'historique (entrainer).

entrainer() rejoue des saisons entières semaine par semaine (sans jamais utiliser l'avenir), choisit k et la
dispersion qui collent le mieux aux résultats réels, mesure la calibration par tranche de probabilité et écrit
le tout dans modele_stats.json. Le bot relance l'entraînement une fois par jour.
"""
import json
import math
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_PARAMS = os.path.join(DOSSIER, "modele_stats.json")

# stat : (colonne domicile, colonne extérieur, nom affiché, pluriel court)
STATS = {
    "tirs": ("HS", "AS", "Tirs", "tirs"),
    "cadres": ("HST", "AST", "Tirs cadrés", "tirs cadrés"),
    "corners": ("HC", "AC", "Corners", "corners"),
    "cartons": ("HY", "AY", "Cartons", "cartons jaunes"),
}
DEFAUT = {"k": 6.0, "r_eq": 12.0, "r_tot": 20.0}  # valeurs de départ avant entraînement

_PARAMS = None


def params():
    global _PARAMS
    if _PARAMS is None:
        try:
            with open(F_PARAMS, encoding="utf-8") as f:
                _PARAMS = json.load(f)
        except Exception:
            _PARAMS = {}
    return _PARAMS


def p_stat(stat):
    return {**DEFAUT, **(params().get(stat) or {})}


# ------------------------------------------------------------------ calculs
def moyennes(res, date_ref, stat, jours=365, k=None):
    """Moyennes par équipe d'une stat sur la dernière année. None si la ligue n'a pas cette stat."""
    ch, ca = STATS[stat][:2]
    if ch not in res.columns or ca not in res.columns:
        return None
    r = res[(res.Date < date_ref) & (res.Date >= date_ref - pd.Timedelta(days=jours))].dropna(subset=[ch, ca])
    if len(r) < 50:
        return None
    k = p_stat(stat)["k"] if k is None else k
    moy = float((r[ch].sum() + r[ca].sum()) / (2 * len(r)))
    if moy <= 0:
        return None
    a = pd.concat([pd.DataFrame({"e": r.HomeTeam, "f": r[ch], "c": r[ca]}),
                   pd.DataFrame({"e": r.AwayTeam, "f": r[ca], "c": r[ch]})])
    g = a.groupby("e").agg(f=("f", "sum"), c=("c", "sum"), n=("f", "size"))
    pour = ((g.f + k * moy) / (g.n + k)).to_dict()
    contre = ((g.c + k * moy) / (g.n + k)).to_dict()
    return {"pour": pour, "contre": contre, "moy": moy, "dom": float(r[ch].mean()), "ext": float(r[ca].mean()),
            "n": g.n.to_dict()}


def attendus(st, dom, ext):
    """Valeur attendue [domicile, extérieur], ou None si une équipe est inconnue."""
    if not st or dom not in st["pour"] or ext not in st["pour"]:
        return None
    m = st["moy"]
    return [round(st["dom"] * st["pour"][dom] / m * st["contre"][ext] / m, 2),
            round(st["ext"] * st["pour"][ext] / m * st["contre"][dom] / m, 2)]


def _nb_sf(x, mu, r):
    """P(X > x) pour une binomiale négative de moyenne mu et de dispersion r (x entier)."""
    if mu <= 0:
        return 0.0
    p = r / (r + mu)
    # somme des P(X = i) pour i = 0..x
    s, lp = 0.0, r * math.log(p)
    for i in range(int(x) + 1):
        if i > 0:
            lp += math.log((i + r - 1) / i) + math.log(1 - p)
        s += math.exp(lp)
    return max(0.0, min(1.0, 1 - s))


def proba_plus(stat, mu, ligne, total=False):
    """P(stat > ligne) (ligne en ,5) pour une équipe (total=False) ou le match (total=True)."""
    pa = p_stat(stat)
    p = _nb_sf(math.floor(ligne), mu, pa["r_tot"] if total else pa["r_eq"])
    return _calibrer(stat, "tot" if total else "eq", p)


def _calibrer(stat, qui, p):
    """Correction apprise : sur l'historique, quand le modèle disait p, combien de fois c'est passé."""
    c = (params().get(stat) or {}).get(f"calib_{qui}")
    if not c:
        return p
    xs, ys = c["x"], c["y"]
    if p <= xs[0]:
        return p * ys[0] / xs[0] if xs[0] else p
    if p >= xs[-1]:
        return 1 - (1 - p) * (1 - ys[-1]) / (1 - xs[-1]) if xs[-1] < 1 else p
    for i in range(1, len(xs)):
        if p <= xs[i]:
            t = (p - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + t * (ys[i] - ys[i - 1])
    return p


# ------------------------------------------------------------------ entraînement
def _rejouer(df, stat, k, debut):
    """Prévisions faites semaine par semaine (avec les seules données passées) : [(attendu, réel), …] équipe et total."""
    ch, ca = STATS[stat][:2]
    eq, tot = [], []
    for lg, d in df.groupby("lg"):
        if ch not in d.columns or d[ch].isna().all():
            continue
        d = d.dropna(subset=[ch, ca]).sort_values("Date")
        test = d[d.Date >= debut]
        for _, bloc in test.groupby(test.Date.dt.to_period("W")):
            st = moyennes(d, bloc.Date.min(), stat, k=k)
            if not st:
                continue
            for h, a, xh, xa in zip(bloc.HomeTeam, bloc.AwayTeam, bloc[ch], bloc[ca]):
                at = attendus(st, h, a)
                if at:
                    eq += [(at[0], xh), (at[1], xa)]
                    tot.append((at[0] + at[1], xh + xa))
    return np.array(eq, float), np.array(tot, float)


def _dispersion(pairs):
    mu, x = pairs[:, 0], pairs[:, 1]
    exces = np.mean((x - mu) ** 2) - np.mean(mu)
    return float(np.clip(np.mean(mu ** 2) / exces, 2, 200)) if exces > 0 else 200.0


def _calibration(pairs, r, decalages=(-3, -2, -1, 0, 1, 2, 3)):
    """Probabilité annoncée contre fréquence réelle, sur des lignes autour de la valeur attendue."""
    ps, ys = [], []
    for mu, x in pairs:
        base = math.floor(mu)
        for dlt in decalages:
            ligne = base + dlt + 0.5
            if ligne < 0.5:
                continue
            ps.append(_nb_sf(math.floor(ligne), mu, r))
            ys.append(x > ligne)
    ps, ys = np.array(ps), np.array(ys, float)
    bornes = np.linspace(0, 1, 11)
    xs, yy, ns = [], [], []
    for lo, hi in zip(bornes[:-1], bornes[1:]):
        sel = (ps >= lo) & (ps < hi)
        if sel.sum() >= 200:
            xs.append(float(ps[sel].mean())); yy.append(float(ys[sel].mean())); ns.append(int(sel.sum()))
    return {"x": [round(v, 4) for v in xs], "y": [round(v, 4) for v in yy], "n": ns}


def entrainer(df, debut=None, journal=print):
    """Apprend k, la dispersion et la calibration de chaque stat sur l'historique, et les enregistre."""
    debut = pd.Timestamp(debut) if debut else df.Date.max() - pd.Timedelta(days=730)
    out = {}
    for stat in STATS:
        meilleur = None
        for k in (2.0, 4.0, 6.0, 10.0, 16.0):
            eq, tot = _rejouer(df, stat, k, debut)
            if len(eq) < 2000:
                break
            err = float(np.mean((eq[:, 0] - eq[:, 1]) ** 2))
            if not meilleur or err < meilleur[0]:
                meilleur = (err, k, eq, tot)
        if not meilleur:
            journal(f"  {stat} : pas assez de données")
            continue
        err, k, eq, tot = meilleur
        r_eq, r_tot = _dispersion(eq), _dispersion(tot)
        ce, ct = _calibration(eq, r_eq), _calibration(tot, r_tot)
        out[stat] = {"k": k, "r_eq": round(r_eq, 2), "r_tot": round(r_tot, 2), "calib_eq": ce, "calib_tot": ct,
                     "n_matchs": len(tot), "entraine_le": datetime.now().strftime("%Y-%m-%d %H:%M")}
        journal(f"  {stat} : {len(tot)} matchs, k={k}, dispersion équipe {r_eq:.1f}, match {r_tot:.1f}")
    if out:
        with open(F_PARAMS + ".tmp", "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        os.replace(F_PARAMS + ".tmp", F_PARAMS)
        global _PARAMS
        _PARAMS = out
    return out


def charger_csv(fichiers):
    morceaux = []
    for f in fichiers:
        try:
            d = pd.read_csv(f, encoding="latin1")
        except Exception:
            continue
        if not {"HomeTeam", "AwayTeam", "Date"} <= set(d.columns):
            continue
        d = d.copy()
        d["lg"] = os.path.basename(f).split("_")[0]
        d["Date"] = pd.to_datetime(d["Date"], dayfirst=True, errors="coerce")
        morceaux.append(d)
    df = pd.concat(morceaux, ignore_index=True).dropna(subset=["Date", "HomeTeam", "AwayTeam"])
    return df.sort_values("Date").reset_index(drop=True)


if __name__ == "__main__":
    import glob
    fichiers = sys.argv[1:] or sorted(glob.glob(os.path.join(DOSSIER, "data", "*_*.csv")))
    entrainer(charger_csv([f for f in fichiers if not os.path.basename(f).startswith(("NEW_", "ESPN_"))]))
