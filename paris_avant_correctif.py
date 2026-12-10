"""
Paris conseillés : calcul, suivi (gagné / perdu) et entraînement.

1) Calcul : à partir de l'estimation finale 1/N/2 et du total de buts attendu, on retrouve les buts
   attendus de chaque équipe (même méthode que le site), puis on calcule les paris courants :
   résultat, double chance, les deux équipes marquent, plus/moins de 1,5 / 2,5 / 3,5 buts,
   chaque équipe marque.
2) Conseil : même règle que le site (victoire ≥ 55 %, sinon les deux marquent ≥ 60 %,
   sinon plus/moins de 2,5 buts ≥ 60 %, sinon favori ou nul).
3) Suivi : à la fin du match, le conseil est noté gagné ou perdu grâce au score.
4) Entraînement : pour chaque type de pari, on corrige les probabilités trop optimistes ou trop
   prudentes (recalibrage logistique). Le réglage est d'abord appris sur les saisons passées
   (cotes de clôture de football-data), puis testé sur la saison la plus récente, que l'on n'a pas
   utilisée pour apprendre. Il n'est gardé que s'il améliore vraiment les probabilités sur ce test.
   Les matchs réellement suivis par le bot s'ajoutent ensuite à l'apprentissage.

Compatible Python 3.9.
"""
import json
import math
import os
import time
from datetime import datetime

import numpy as np
import pandas as pd

RHO = -0.08
MAX = 10
GROUPES = ["Résultat", "Double chance", "Les deux équipes marquent", "Nombre de buts", "Buts par équipe"]
SEUILS = {"victoire": 0.55, "btts": 0.60, "buts": 0.60}

_K = np.arange(MAX + 1)
_FACT = np.array([math.factorial(k) for k in _K], dtype=float)
_INF = np.tril(np.ones((MAX + 1, MAX + 1)), -1)  # a > b
_DIAG = np.eye(MAX + 1)


def _pois(l):
    l = np.asarray(l, dtype=float)[..., None]
    return np.exp(-l) * l ** _K / _FACT


def _1n2_grilles(lh, la):
    """1/N/2 pour toutes les paires (lh[i], la[j]) d'un coup (Dixon-Coles). Renvoie 3 matrices."""
    ph, pa = _pois(lh), _pois(la)
    H = ph @ _INF @ pa.T
    D = ph @ _DIAG @ pa.T
    A = ph @ _INF.T @ pa.T
    LH, LA = np.meshgrid(lh, la, indexing="ij")
    p00 = ph[:, 0][:, None] * pa[:, 0][None, :]
    p01 = ph[:, 0][:, None] * pa[:, 1][None, :]
    p10 = ph[:, 1][:, None] * pa[:, 0][None, :]
    p11 = ph[:, 1][:, None] * pa[:, 1][None, :]
    d00, d01, d10, d11 = -LH * LA * RHO * p00, LH * RHO * p01, LA * RHO * p10, -RHO * p11
    D = D + d00 + d11
    A = A + d01
    H = H + d10
    tot = H + D + A
    return H / tot, D / tot, A / tot


def calibrer(cible, total):
    """Buts attendus (domicile, extérieur) dont la grille redonne l'estimation 1/N/2 (comme le site)."""
    def cherche(lhs, las):
        H, D, A = _1n2_grilles(lhs, las)
        LH, LA = np.meshgrid(lhs, las, indexing="ij")
        c = (H - cible[0]) ** 2 + (D - cible[1]) ** 2 + (A - cible[2]) ** 2 + 0.002 * (LH + LA - total) ** 2
        i, j = np.unravel_index(np.argmin(c), c.shape)
        return lhs[i], las[j]
    h0, a0 = cherche(np.arange(0.2, 4.01, 0.1), np.arange(0.2, 4.01, 0.1))
    return cherche(np.arange(max(h0 - 0.1, 0.06), h0 + 0.1001, 0.01), np.arange(max(a0 - 0.1, 0.06), a0 + 0.1001, 0.01))


def grille(lh, la):
    g = np.outer(_pois(lh), _pois(la))
    g[0, 0] *= 1 - lh * la * RHO; g[0, 1] *= 1 + lh * RHO
    g[1, 0] *= 1 + la * RHO; g[1, 1] *= 1 - RHO
    return g / g.sum()


def marches(p_finale, total, dom="Domicile", ext="Extérieur"):
    """Liste de paris {cle, groupe, libelle, p} (mêmes libellés que le site)."""
    lh, la = calibrer(p_finale, total)
    g = grille(lh, la)
    p1, pN, p2 = p_finale
    i, j = np.indices(g.shape)
    tot = i + j
    out = []
    a = lambda cle, groupe, libelle, p: out.append({"cle": cle, "groupe": groupe, "libelle": libelle, "p": float(p)})
    a("v_dom", "Résultat", f"Victoire {dom}", p1)
    a("nul", "Résultat", "Match nul", pN)
    a("v_ext", "Résultat", f"Victoire {ext}", p2)
    if p1 >= p2:
        a("dc_dom", "Double chance", f"{dom} ou match nul", p1 + pN)
    else:
        a("dc_ext", "Double chance", f"{ext} ou match nul", p2 + pN)
    btts = float(g[1:, 1:].sum())
    a("btts_oui", "Les deux équipes marquent", "Oui", btts)
    a("btts_non", "Les deux équipes marquent", "Non", 1 - btts)
    for n in (1, 2, 3):
        plus = float(g[tot > n].sum())
        a(f"plus_{n}", "Nombre de buts", f"Plus de {n},5 buts", plus)
        a(f"moins_{n}", "Nombre de buts", f"Moins de {n},5 buts", 1 - plus)
    a("dom_marque", "Buts par équipe", f"{dom} marque au moins 1 but", 1 - math.exp(-lh))
    a("ext_marque", "Buts par équipe", f"{ext} marque au moins 1 but", 1 - math.exp(-la))
    return out


def gagne(cle, score):
    """Le pari est-il gagné avec ce score (temps réglementaire) ?"""
    h, a = int(score[0]), int(score[1])
    t = h + a
    if cle == "v_dom": return h > a
    if cle == "v_ext": return a > h
    if cle == "nul": return h == a
    if cle == "dc_dom": return h >= a
    if cle == "dc_ext": return a >= h
    if cle == "btts_oui": return h > 0 and a > 0
    if cle == "btts_non": return not (h > 0 and a > 0)
    if cle.startswith("plus_"): return t > int(cle[5:])
    if cle.startswith("moins_"): return t <= int(cle[6:])
    if cle == "dom_marque": return h > 0
    if cle == "ext_marque": return a > 0
    return None


# ------------------------------------------------------------------ recalibrage
def _logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def appliquer(p, reglage):
    """Probabilité corrigée par le réglage appris pour ce type de pari (ou inchangée)."""
    if not reglage or not reglage.get("actif"):
        return p
    z = reglage["a"] + reglage["b"] * _logit(np.asarray(p, dtype=float))
    return float(1 / (1 + np.exp(-z))) if np.ndim(z) == 0 else 1 / (1 + np.exp(-z))


def _ajuster(p, y):
    """Recalibrage logistique : y ~ sigmoïde(a + b·logit(p)). Méthode de Newton (2 paramètres)."""
    x = _logit(p)
    a, b = 0.0, 1.0
    for _ in range(25):
        z = a + b * x
        q = 1 / (1 + np.exp(-z))
        g = np.array([np.sum(q - y), np.sum((q - y) * x)])
        w = q * (1 - q)
        Hm = np.array([[np.sum(w), np.sum(w * x)], [np.sum(w * x), np.sum(w * x * x)]]) + 1e-6 * np.eye(2)
        d = np.linalg.solve(Hm, g)
        a, b = a - d[0], b - d[1]
        if np.abs(d).max() < 1e-7:
            break
    return float(a), float(b)


def _ll(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def total_depuis_cote(p_plus25):
    """Total de buts attendu dont la loi de Poisson donne cette probabilité de « plus de 2,5 buts »."""
    lo, hi = 0.3, 6.0
    for _ in range(40):
        m = (lo + hi) / 2
        plus = 1 - math.exp(-m) * (1 + m + m * m / 2)
        lo, hi = (m, hi) if plus < p_plus25 else (lo, m)
    return (lo + hi) / 2


def matchs_passes(dossier, ligues, charger):
    """Matchs passés avec l'estimation du marché à la clôture (football-data) : (date, p_1n2, total, score)."""
    out = []
    for lg in ligues:
        try:
            res = charger(dossier, lg)
        except Exception:
            continue
        # cotes de clôture si possible (Pinnacle, puis moyenne), sinon cotes d'avant-match ; ligne par ligne,
        # car une saison peut avoir la colonne sans la remplir
        cols = [c for c in (["PSCH", "PSCD", "PSCA"], ["AvgCH", "AvgCD", "AvgCA"], ["PSH", "PSD", "PSA"], ["AvgH", "AvgD", "AvgA"])
                if all(x in res.columns for x in c)]
        if not cols:
            continue
        ous = [c for c in (["AvgC>2.5", "AvgC<2.5"], ["Avg>2.5", "Avg<2.5"], ["B365>2.5", "B365<2.5"]) if all(x in res.columns for x in c)]
        for d in res.to_dict("records"):
            try:
                inv = None
                for c in cols:
                    v = np.array([1 / float(d[x]) for x in c])
                    if np.all(np.isfinite(v)) and np.all(v > 0):
                        inv = v
                        break
                if inv is None:
                    continue
                pf = list(inv / inv.sum())
                total = 2.7
                for ou in ous:
                    if pd.notna(d[ou[0]]) and pd.notna(d[ou[1]]):
                        io = np.array([1 / float(d[ou[0]]), 1 / float(d[ou[1]])])
                        total = total_depuis_cote(float(io[0] / io.sum()))
                        break
                score = (int(d["FTHG"]), int(d["FTAG"]))
            except Exception:
                continue
            out.append((d["Date"], pf, total, score))
    out.sort(key=lambda x: x[0])
    return out


def exemples_saisons_passees(passes):
    """Tous les paris calculés sur les matchs passés, avec le résultat réel : date, groupe, cle, p, y."""
    lignes = []
    for date, pf, total, score in passes:
        for x in marches(pf, total):
            lignes.append((date, x["groupe"], x["cle"], x["p"], 1.0 if gagne(x["cle"], score) else 0.0))
    return pd.DataFrame(lignes, columns=["date", "groupe", "cle", "p", "y"])


def tester_conseils(passes, reglages, partie="test"):
    """
    Test sur les matchs les plus récents (les 20 % que l'apprentissage n'a pas vus) : le conseil qu'aurait
    donné le bot, et s'il a gagné. Renvoie la réussite par type de pari conseillé.
    partie="app" : la même chose sur les 80 % plus anciens (sert à choisir les seuils).
    """
    coupe = int(len(passes) * 0.8)
    test = passes[coupe:] if partie == "test" else passes[:coupe]
    hist = []
    for date, pf, total, score in test:
        c = conseil({"p_finale": pf, "buts_attendus": [total / 2, total / 2], "dom": "D", "ext": "E"}, reglages)
        if c:
            c["gagne"] = bool(gagne(c["cle"], score))
            hist.append({"conseil": c})
    out = suivi(hist)
    if test:
        out["_periode"] = {"du": str(test[0][0])[:10], "au": str(test[-1][0])[:10]}
    return out


def apprendre(ex, mini=300):
    """
    Pour chaque type de pari : apprend un réglage sur les matchs les plus anciens (80 %), le teste sur les
    plus récents (20 %), et ne l'active que si la perte (log-loss) baisse vraiment sur le test.
    """
    out = {}
    if ex.empty:
        return out
    ex = ex.sort_values("date")
    for g, d in ex.groupby("groupe"):
        n = len(d)
        info = {"n": int(n), "actif": False, "a": 0.0, "b": 1.0}
        if n >= mini:
            coupe = int(n * 0.8)
            app, test = d.iloc[:coupe], d.iloc[coupe:]
            a, b = _ajuster(app.p.values, app.y.values)
            p_test = 1 / (1 + np.exp(-(a + b * _logit(test.p.values))))
            ll0, ll1 = _ll(test.p.values, test.y.values), _ll(p_test, test.y.values)
            info.update({"ll_test_avant": round(ll0, 4), "ll_test_apres": round(ll1, 4),
                         "reussite_annoncee": round(float(test.p.mean()), 3), "reussite_reelle": round(float(test.y.mean()), 3)})
            info["test"] = {"a": round(a, 4), "b": round(b, 4)}  # réglage appris sans le test (pour un test honnête)
            if ll1 < ll0 - 0.0005:
                a2, b2 = _ajuster(d.p.values, d.y.values)  # réglage final sur toutes les données
                info.update({"actif": True, "a": round(a2, 4), "b": round(b2, 4)})
        out[g] = info
    return out


# ------------------------------------------------------------------ conseil (même règle que le site)
def conseil(m, reglages=None):
    """Pari conseillé pour un match (ou None). Les probabilités sont corrigées par les réglages appris."""
    seuils = dict(SEUILS, **((reglages or {}).get("_seuils") or {}))
    pf = m.get("p_finale")
    if not pf:
        return None
    ba = m.get("buts_attendus_ajustes") or m.get("buts_attendus")
    total = (ba[0] + ba[1]) if ba else 2.7
    ms = marches(pf, total, m["dom"], m["ext"])
    for x in ms:
        x["p_brut"] = x["p"]
        x["p"] = appliquer(x["p"], (reglages or {}).get(x["groupe"]))
    meilleur = lambda xs: max(xs, key=lambda x: x["p"]) if xs else None
    victoire = meilleur([x for x in ms if x["cle"] in ("v_dom", "v_ext")])
    btts = meilleur([x for x in ms if x["groupe"] == "Les deux équipes marquent"])
    buts = meilleur([x for x in ms if x["cle"] in ("plus_2", "moins_2")])
    dc = next(x for x in ms if x["groupe"] == "Double chance")
    if victoire["p"] >= seuils["victoire"]:
        c = victoire
    elif btts["p"] >= seuils["btts"]:
        c = btts
    elif buts["p"] >= seuils["buts"]:
        c = buts
    else:
        c = dc
    c = dict(c)
    if c["groupe"] == "Les deux équipes marquent":
        c["libelle"] = "Les deux équipes marquent" if c["cle"] == "btts_oui" else "Une équipe au moins ne marque pas"
    c["p"] = round(c["p"], 4)
    c["p_brut"] = round(c["p_brut"], 4)
    return c


def suivi(historique):
    """Réussite des paris conseillés, par type : annoncé (moyenne des %) contre réel."""
    par = {}
    for h in historique:
        c = h.get("conseil")
        if not c or c.get("gagne") is None:
            continue
        d = par.setdefault(c["groupe"], {"n": 0, "gagnes": 0, "somme_p": 0.0})
        d["n"] += 1
        d["gagnes"] += 1 if c["gagne"] else 0
        d["somme_p"] += c["p"]
    out = {g: {"n": d["n"], "gagnes": d["gagnes"], "reussite": round(d["gagnes"] / d["n"], 3),
               "annonce": round(d["somme_p"] / d["n"], 3)} for g, d in par.items()}
    tot_n = sum(d["n"] for d in par.values())
    if tot_n:
        out["_total"] = {"n": tot_n, "gagnes": sum(d["gagnes"] for d in par.values()),
                         "reussite": round(sum(d["gagnes"] for d in par.values()) / tot_n, 3),
                         "annonce": round(sum(d["somme_p"] for d in par.values()) / tot_n, 3)}
    return out


def exemples_suivis(historique):
    """Matchs réellement suivis par le bot, transformés en exemples d'apprentissage (tous les paris)."""
    lignes = []
    for h in historique:
        sc = h.get("score")
        if not sc or not h.get("p_finale"):
            continue
        ba = h.get("buts_attendus_ajustes") or h.get("buts_attendus")
        total = (ba[0] + ba[1]) if ba else 2.7
        try:
            for x in marches(h["p_finale"], total):
                lignes.append((pd.Timestamp(h.get("regle_le", h["coup_envoi"])), x["groupe"], x["cle"], x["p"],
                               1.0 if gagne(x["cle"], sc) else 0.0))
        except Exception:
            continue
    return pd.DataFrame(lignes, columns=["date", "groupe", "cle", "p", "y"])


def entrainer(dossier, ligues, charger, historique, fichier, max_age_jours=7, forcer=False):
    """Réglages appris (cache dans un fichier, recalculés chaque semaine ou quand on force)."""
    if not forcer and os.path.exists(fichier) and time.time() - os.path.getmtime(fichier) < max_age_jours * 86400:
        with open(fichier, encoding="utf-8") as f:
            return json.load(f)
    t0 = time.time()
    passes = matchs_passes(dossier, ligues, charger)
    ex = pd.concat([x for x in (exemples_saisons_passees(passes), exemples_suivis(historique)) if not x.empty],
                   ignore_index=True) if passes or historique else pd.DataFrame(columns=["date", "groupe", "cle", "p", "y"])
    ex["p"] = ex["p"].astype(float)
    ex["y"] = ex["y"].astype(float)
    reg = apprendre(ex)
    # test honnête : réglages appris sans les matchs du test
    reglages = {g: dict(v, **v["test"]) for g, v in reg.items() if not g.startswith("_") and v.get("test")}
    # seuils : si un type de pari conseillé gagne nettement moins que ce qu'il annonce sur les matchs
    # d'apprentissage, on le conseille moins souvent (seuil relevé). Choisi sans regarder le test.
    seuils = {}
    app = tester_conseils(passes, reglages, "app")
    for cle, groupe in (("btts", "Les deux équipes marquent"), ("buts", "Nombre de buts"), ("victoire", "Résultat")):
        d = app.get(groupe)
        if d and d["n"] >= 100 and d["reussite"] < d["annonce"] - 0.04:
            seuils[cle] = round(min(SEUILS[cle] + 0.05, 0.70), 2)
    reglages["_seuils"] = seuils
    reg["_seuils"] = seuils
    reg["_app_conseils"] = app
    reg["_test_conseils"] = tester_conseils(passes, reglages)
    reg["_info"] = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "exemples": int(len(ex)),
                    "matchs": int(len(ex) // 14) if len(ex) else 0, "duree_s": round(time.time() - t0, 1)}
    with open(fichier, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)
    return reg
