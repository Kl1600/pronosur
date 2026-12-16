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

import modele_stats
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
    # einsum plutôt que @ : sur Mac, le calcul matriciel d'Apple (Accelerate) affiche de faux avertissements
    # « divide by zero / overflow in matmul » sur ces petites matrices
    H = np.einsum("ik,kl,jl->ij", ph, _INF, pa)
    D = np.einsum("ik,jk->ij", ph, pa)
    A = np.einsum("ik,lk,jl->ij", ph, _INF, pa)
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
    g = np.multiply.outer(_pois(lh), _pois(la))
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
            mt = None
            try:
                if pd.notna(d.get("HTHG")) and pd.notna(d.get("HTAG")):
                    mt = (int(d["HTHG"]), int(d["HTAG"]))
            except Exception:
                mt = None
            out.append((d["Date"], pf, total, score, mt))
    out.sort(key=lambda x: x[0])
    return out


def exemples_saisons_passees(passes):
    """Tous les paris calculés sur les matchs passés, avec le résultat réel : date, groupe, cle, p, y."""
    lignes = []
    for date, pf, total, score, mt in passes:
        r = {"score": score, "mt": mt}
        for x in tous_les_paris({"p_finale": pf, "buts_attendus": [total / 2, total / 2]}):
            g = gagne_detail(x["cle"], r)
            if g is not None:
                lignes.append((date, x["groupe"], x["cle"], x["p_brut"], 1.0 if g else 0.0))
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
    for date, pf, total, score, _ in test:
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
        if h.get("resultat_detail"):
            # tous les paris (y compris tirs, mi-temps, premier but, joueurs) quand on connaît le détail du match
            try:
                for x in tous_les_paris(h):
                    g = gagne_detail(x["cle"], h["resultat_detail"])
                    if g is not None:
                        lignes.append((pd.Timestamp(h.get("regle_le", h["coup_envoi"])), x["groupe"], x["cle"],
                                       x["p_brut"], 1.0 if g else 0.0))
            except Exception:
                pass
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
    reg["_test_surs"] = tester_surs(passes, reglages)
    reg["_info"] = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "exemples": int(len(ex)),
                    "matchs": int(len(ex) // 14) if len(ex) else 0, "duree_s": round(time.time() - t0, 1)}
    with open(fichier, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)
    return reg


# ------------------------------------------------------------------ tous les paris (comme le site) et les plus sûrs
PART_1RE_MT = 0.45  # environ 45 % des buts sont marqués en 1re mi-temps
SEUIL_SUR, PLAFOND_SUR = 0.65, 0.92
TIRS_MINI = 24  # plus petite ligne de tirs jouable : 24,5 tirs dans le match
SEUIL_TIRS = 0.72
TROP_EVIDENTS = {"moins_4", "mt_plus_2e"}  # paris trop évidents ou peu joués : pas dans les paris sûrs  # on ne parle des tirs que si le pari est vraiment probable  # au-dessus de 92 % le pari ne rapporte presque rien : on ne le propose pas


def _pois_liste(l, n=MAX):
    out = [math.exp(-l)]
    for k in range(1, n + 1):
        out.append(out[-1] * l / k)
    return out


def _plus_de(l, n):
    """P(X > n + 0,5) pour une loi de Poisson de moyenne l."""
    return 1 - sum(_pois_liste(l)[:n + 1])


def _queue_normale(z):
    t = 1 / (1 + 0.2316419 * abs(z))
    d = 0.3989423 * math.exp(-z * z / 2)
    p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))
    return p if z > 0 else 1 - p


def _plus_de_tirs(moy, seuil):
    return _queue_normale((seuil - moy) / math.sqrt(2 * moy))


def tous_les_paris(m, reglages=None):
    """
    Tous les paris calculés pour un match (mêmes calculs que le site) :
    [{cle, groupe, question, libelle, p}] ; p corrigé par les réglages appris quand il y en a.
    """
    pf = m.get("p_finale")
    if not pf:
        return []
    ba = m.get("buts_attendus_ajustes") or m.get("buts_attendus")
    total = (ba[0] + ba[1]) if ba else 2.7
    lh, la = calibrer(pf, total)
    g = grille(lh, la)
    D, E = m.get("dom", "Domicile"), m.get("ext", "Extérieur")
    p1, pN, p2 = pf
    out = []

    def a(cle, groupe, question, libelle, p):
        out.append({"cle": cle, "groupe": groupe, "question": question, "libelle": libelle, "p": float(p)})

    # match nul ou un des deux gagne ; favori
    a("v_dom", "Résultat", "favori", f"Victoire {D}", p1)
    a("nul", "Résultat", "resultat", "Match nul", pN)
    a("v_ext", "Résultat", "favori", f"Victoire {E}", p2)
    a("dc_dom", "Double chance", "resultat", f"{D} ou match nul", p1 + pN)
    a("dc_ext", "Double chance", "resultat", f"{E} ou match nul", p2 + pN)
    a("dc_12", "Double chance", "resultat", f"{D} ou {E} gagne (pas de nul)", p1 + p2)
    # les deux équipes marquent
    i, j = np.indices(g.shape)
    btts = float(g[1:, 1:].sum())
    a("btts_oui", "Les deux équipes marquent", "btts", "Les deux équipes marquent", btts)
    a("btts_non", "Les deux équipes marquent", "btts", "Une équipe au moins ne marque pas", 1 - btts)
    # nombre de buts
    for n in (1, 2, 3, 4):
        plus = float(g[i + j > n].sum())
        a(f"plus_{n}", "Nombre de buts", "buts", f"Plus de {n},5 buts dans le match", plus)
        a(f"moins_{n}", "Nombre de buts", "buts", f"Moins de {n},5 buts dans le match", 1 - plus)
    for cote, nom, l in (("dom", D, lh), ("ext", E, la)):
        a(f"{cote}_marque", "Buts par équipe", f"buts_{cote}", f"{nom} marque au moins 1 but", 1 - math.exp(-l))
        a(f"{cote}_2buts", "Buts par équipe", f"buts_{cote}", f"{nom} marque au moins 2 buts", _plus_de(l, 1))
        a(f"{cote}_0but", "Buts par équipe", f"buts_{cote}", f"{nom} ne marque pas", math.exp(-l))
    # buts par mi-temps
    t1, t2 = (lh + la) * PART_1RE_MT, (lh + la) * (1 - PART_1RE_MT)
    for k, t, nom in ((1, t1, "1re"), (2, t2, "2e")):
        a(f"mt{k}_but", "Buts par mi-temps", f"mt{k}", f"But(s) en {nom} mi-temps", 1 - math.exp(-t))
        a(f"mt{k}_0but", "Buts par mi-temps", f"mt{k}", f"Aucun but en {nom} mi-temps", math.exp(-t))
        a(f"mt{k}_2buts", "Buts par mi-temps", f"mt{k}", f"Plus de 1,5 but en {nom} mi-temps", _plus_de(t, 1))
    q1, q2 = _pois_liste(t1), _pois_liste(t2)
    m1 = sum(x * y for a_, x in enumerate(q1) for b_, y in enumerate(q2) if a_ > b_)
    eg = sum(x * y for a_, x in enumerate(q1) for b_, y in enumerate(q2) if a_ == b_)
    a("mt_plus_2e", "Buts par mi-temps", "mt_compare", "Plus de buts en 2e mi-temps qu'en 1re", 1 - m1 - eg)
    # premier but
    p00 = float(g[0, 0])
    a("premier_dom", "Premier but", "premier", f"{D} marque le premier but", (1 - p00) * lh / (lh + la))
    a("premier_ext", "Premier but", "premier", f"{E} marque le premier but", (1 - p00) * la / (lh + la))
    a("premier_aucun", "Premier but", "premier", "Aucun but dans le match", p00)
    # tirs
    ta = m.get("tirs_attendus")
    if ta:
        sd, se = ta
        base = int(round(sd + se))
        # seulement les lignes proposées par les bookmakers (24,5 tirs et plus) : en dessous, ça ne se joue pas
        for s in [x for x in range(TIRS_MINI, 34, 2) if base - 8 <= x <= base + 6]:
            a(f"tirs_plus_{s}", "Tirs", "tirs", f"Plus de {s},5 tirs dans le match", _plus_de_tirs(sd + se, s + 0.5))
            a(f"tirs_moins_{s}", "Tirs", "tirs", f"Moins de {s},5 tirs dans le match", 1 - _plus_de_tirs(sd + se, s + 0.5))
        pz = _queue_normale(-abs(sd - se) / math.sqrt(2 * (sd + se)))
        fort, faible, cle = (D, E, "tirs_dom_plus") if sd >= se else (E, D, "tirs_ext_plus")
        a(cle, "Tirs", "tirs_compare", f"{fort} tire plus que {faible}", 1 - pz)
    # tirs par équipe, tirs cadrés, corners, cartons (modele_stats.py : moyennes + loi binomiale négative,
    # calibrée sur l'historique)
    for st, val in (m.get("stats_attendues") or {}).items():
        if st not in modele_stats.STATS:
            continue  # « _ligue » : moyennes de la ligue, pas une stat
        dv, ev = val
        nom_st, court = modele_stats.STATS[st][2], modele_stats.STATS[st][3]
        groupe = nom_st if st != "tirs" else "Tirs par équipe"
        for qui, mu, nom in (("dom", dv, D), ("ext", ev, E), ("match", dv + ev, None)):
            if qui == "match" and st == "tirs":
                continue  # tirs du match : déjà calculés plus haut
            base = int(math.floor(mu))
            for n in range(max(0, base - 2), base + 3):
                pp = modele_stats.proba_plus(st, mu, n + 0.5, total=qui == "match")
                sujet = f"{nom} :" if nom else "Match :"
                qui_txt = f"de {nom}" if nom else "dans le match"
                expl = (f"Le bot attend {mu:.1f} {court} {qui_txt} : moyenne de ce que l'équipe produit et de ce que "
                        f"l'adversaire concède sur un an, comparée à la moyenne de la ligue." if nom else
                        f"Le bot attend {mu:.1f} {court} dans le match ({dv:.1f} pour {D}, {ev:.1f} pour {E}).")
                a(f"st|{st}|{qui}|plus|{n}", groupe, f"stat_{st}", f"{sujet} plus de {n},5 {court}", pp)
                out[-1]["explication"] = expl
                if n >= 1:
                    a(f"st|{st}|{qui}|moins|{n}", groupe, f"stat_{st}", f"{sujet} moins de {n},5 {court}", 1 - pp)
                    out[-1]["explication"] = expl
    # joueurs : buteur, passeur, joueur décisif, duel (même méthode que le site)
    facteurs = {x.get("joueur"): ((x.get("vs_style") or {}).get("facteur") or 1.0)
                for x in ((m.get("confrontations") or {}).get("attaquants") or [])}
    js = []
    for b in m.get("buteurs") or []:
        cote = b.get("cote") or ("dom" if b.get("equipe") == D else "ext")
        lam = lh if cote == "dom" else la
        lam_brut = (m.get("buts_attendus") or [lam, lam])[0 if cote == "dom" else 1]
        pb = b.get("part_buts")
        if pb is None:
            pb = -math.log(1 - min(b.get("p", 0), 0.95)) / (0.9 * max(lam_brut, 0.1))
        pp = b.get("part_passes") or 0
        tb = lam * pb * 0.9 * facteurs.get(b["joueur"], 1.0)
        tp = lam * pp * 0.9
        js.append((b, cote, tb, tp))
        nom = b["joueur"]
        if b.get("buts", 0) >= 3:
            a(f"but|{nom}", "Buteur", f"joueur|{nom}", f"{nom} marque", 1 - math.exp(-tb))
        if tp > 0 and b.get("passes", 0) >= 3:
            a(f"passe|{nom}", "Passeur décisif", f"passe|{nom}", f"{nom} fait une passe décisive", 1 - math.exp(-tp))
        if tp > 0:
            a(f"decisif|{nom}", "Joueur décisif", f"decisif|{nom}", f"{nom} marque ou fait une passe décisive", 1 - math.exp(-(tb + tp)))
    top = lambda c: max([x for x in js if x[1] == c and x[0].get("buts", 0) >= 3], key=lambda x: x[2], default=None)
    x, y = top("dom"), top("ext")
    if x and y:
        px, py = _pois_liste(x[2]), _pois_liste(y[2])
        plus_x = sum(u * v for k1, u in enumerate(px) for k2, v in enumerate(py) if k1 > k2)
        plus_y = sum(u * v for k1, u in enumerate(px) for k2, v in enumerate(py) if k1 < k2)
        nx, ny = x[0]["joueur"], y[0]["joueur"]
        a(f"duel|{nx}|{ny}", "Duel de joueurs", "duel", f"{nx} marque plus que {ny}", plus_x)
        a(f"duel|{ny}|{nx}", "Duel de joueurs", "duel", f"{ny} marque plus que {nx}", plus_y)
    for x in out:
        x["p_brut"] = x["p"]
        x["p"] = float(appliquer(x["p"], (reglages or {}).get(x["groupe"])))
    return out


def paris_surs(m, reglages=None, seuil=SEUIL_SUR):
    """Les paris à 65 % ou plus (au plus un par question, le plus sûr), du plus sûr au moins sûr."""
    meilleurs = {}
    for x in tous_les_paris(m, reglages):
        if x["groupe"] == "Tirs" and (x["p"] < max(seuil, SEUIL_TIRS) or x["cle"].startswith("tirs_moins")):
            continue  # tirs : seulement « plus de 24,5 tirs » et au-dessus, et seulement si c'est très probable
        if x["cle"] in TROP_EVIDENTS:
            continue
        if x["cle"].startswith("st|") and ("|moins|" in x["cle"] or x["p"] > 0.85):
            continue  # stats de match dans les paris sûrs : seulement des « plus de » qui ne sont pas évidents
        if seuil <= x["p"] <= PLAFOND_SUR and (x["question"] not in meilleurs or x["p"] > meilleurs[x["question"]]["p"]):
            meilleurs[x["question"]] = x
    # un seul pari par famille (résultat, nombre de buts, qui marque, premier but, tirs, joueur) :
    # sinon tous les matchs affichent les mêmes paris (favori ne perd pas, favori marque, favori marque en 1er…)
    par_famille = {}
    for x in sorted(meilleurs.values(), key=lambda x: -x["p"]):
        f = "stats" if x["cle"].startswith("st|") else famille(x["question"])  # au plus une stat de match
        if f not in par_famille:
            par_famille[f] = x
    out = sorted(par_famille.values(), key=lambda x: -x["p"])
    for x in out:
        x["p"], x["p_brut"] = round(x["p"], 4), round(x["p_brut"], 4)
    return out


def famille(question):
    if question in ("favori", "resultat"):
        return "resultat"
    if question in ("buts", "mt1", "mt2", "mt_compare"):
        return "buts"
    if question in ("btts", "buts_dom", "buts_ext"):
        return "marque"
    if question.startswith("tirs") or question == "stat_tirs":
        return "tirs"
    if question.startswith("stat_"):
        return question[5:]  # cadres, corners, cartons
    if question == "premier":
        return "premier"
    return "joueur"


def joueurs_cles(m, reglages=None):
    """
    Toujours au moins un joueur : le buteur le plus probable et le joueur décisif (but ou passe) le plus probable
    du match, quel que soit leur pourcentage (souvent sous 65 %). Liste vide si les buteurs ne sont pas encore connus.
    """
    js = [x for x in tous_les_paris(m, reglages) if x["cle"].startswith(("but|", "decisif|"))]
    out = []
    for pref in ("but|", "decisif|"):
        best = max((x for x in js if x["cle"].startswith(pref)), key=lambda x: x["p"], default=None)
        if best:
            out.append({k: (round(v, 4) if k in ("p", "p_brut") else v) for k, v in best.items()})
    return sorted(out, key=lambda x: -x["p"])


def gagne_detail(cle, r):
    """
    Pari gagné ? r = {"score": [d, e], "mt": [d, e] (score à la mi-temps), "tirs": [d, e],
    "premier": "dom" | "ext" | None, "joueurs": {nom: {"buts", "passes"}}}. None si on ne peut pas savoir.
    """
    sc = r.get("score")
    if not sc:
        return None
    h, a_ = int(sc[0]), int(sc[1])
    if cle.startswith("st|"):  # st|stat|dom/ext/match|plus/moins|n
        _, st, qui, sens, n = cle.split("|")
        v = r.get(st)
        if not v:
            return None
        x = v[0] if qui == "dom" else v[1] if qui == "ext" else v[0] + v[1]
        return x > int(n) if sens == "plus" else x <= int(n)
    base = gagne(cle, sc) if not cle.startswith(("dom_", "ext_", "mt", "premier", "tirs", "but|", "passe|", "decisif|", "duel", "dc_12")) else None
    if base is not None:
        return bool(base)
    if cle == "dc_12":
        return h != a_
    if cle == "ecart2_dom": return h - a_ >= 2
    if cle == "ecart2_ext": return a_ - h >= 2
    if cle == "vbtts_dom": return h > a_ and a_ > 0
    if cle == "vbtts_ext": return a_ > h and h > 0
    if cle == "vplus_dom": return h > a_ and h + a_ > 2
    if cle == "vplus_ext": return a_ > h and h + a_ > 2
    if cle == "dom_marque": return h > 0
    if cle == "ext_marque": return a_ > 0
    if cle == "dom_2buts": return h >= 2
    if cle == "ext_2buts": return a_ >= 2
    if cle == "dom_0but": return h == 0
    if cle == "ext_0but": return a_ == 0
    if cle.startswith("premier_"):
        if cle == "premier_aucun":
            return h + a_ == 0
        if "premier" not in r:  # sans l'info, on ne note pas (même sur 0-0, pour ne pas fausser l'apprentissage)
            return None
        if h + a_ == 0:
            return False
        return r["premier"] == cle[8:]
    if cle.startswith("mt"):
        mt = r.get("mt")
        if not mt:
            return None
        b1 = int(mt[0]) + int(mt[1])
        b2 = h + a_ - b1
        if cle == "mt_plus_2e": return b2 > b1
        if cle == "mt_pas_plus_1re": return b1 <= b2
        k = int(cle[2])
        b = b1 if k == 1 else b2
        suite = cle[4:]
        return {"but": b > 0, "0but": b == 0, "2buts": b >= 2}.get(suite)
    if cle.startswith("tirs"):
        t = r.get("tirs")
        if not t:
            return None
        if cle == "tirs_dom_plus": return t[0] > t[1]
        if cle == "tirs_ext_plus": return t[1] > t[0]
        s = int(cle.rsplit("_", 1)[1])
        return (t[0] + t[1] > s) if cle.startswith("tirs_plus") else (t[0] + t[1] <= s)
    js = r.get("joueurs")
    if js is None:
        return None
    st = lambda nom: js.get(nom, {"buts": 0, "passes": 0})
    if cle.startswith("but|"): return st(cle[4:])["buts"] > 0
    if cle.startswith("passe|"): return st(cle[6:])["passes"] > 0
    if cle.startswith("decisif|"):
        s = st(cle[8:])
        return s["buts"] + s["passes"] > 0
    if cle.startswith("duel|"):
        _, x, y = cle.split("|")
        return st(x)["buts"] > st(y)["buts"]
    if cle.startswith("duelpas|"):
        _, y, x = cle.split("|")  # « y ne marque pas plus que x »
        return st(y)["buts"] <= st(x)["buts"]
    return None


def tester_surs(passes, reglages):
    """Test sur les 20 % de matchs les plus récents : réussite des paris à 65 % et plus que le bot aurait proposés."""
    test = passes[int(len(passes) * 0.8):]
    hist = []
    for date, pf, total, score, mt in test:
        r = {"score": score, "mt": mt}
        for x in paris_surs({"p_finale": pf, "buts_attendus": [total / 2, total / 2], "dom": "D", "ext": "E"}, reglages):
            g = gagne_detail(x["cle"], r)
            if g is not None:
                x["gagne"] = bool(g)
                hist.append({"conseil": x})
    out = suivi(hist)
    if test:
        out["_periode"] = {"du": str(test[0][0])[:10], "au": str(test[-1][0])[:10]}
    return out


def suivi_joueurs(historique):
    """Réussite du buteur et du joueur décisif mis en avant sur chaque match (annoncé contre réel)."""
    hist = [{"conseil": x} for h in historique for x in h.get("joueurs_cles") or [] if x.get("gagne") is not None]
    return suivi(hist)


def suivi_surs(historique):
    """Réussite des paris à 65 % et plus, par type de pari (annoncé contre réel)."""
    hist = []
    for h in historique:
        for x in h.get("paris_surs") or []:
            if x.get("gagne") is not None:
                hist.append({"conseil": x})
    return suivi(hist)


# ------------------------------------------------------------------ paris audacieux (plus risqués, mais argumentés)
# Fourchette : en dessous de 28 % c'est presque un coup de poker, au-dessus de 62 % ce n'est plus vraiment risqué.
AUDACE_MIN, AUDACE_MAX, AUDACE_NB = 0.28, 0.62, 3
# Corrections mesurées sur 6 500 matchs (5 grands championnats + 2e divisions, 2023-2026, cotes Pinnacle) :
# ces combinés sortaient un peu trop optimistes avec la grille de buts.
# Mesuré le 16/12/2026 sur 4 500 matchs (2025-2026, 9 300 paris audacieux) : réel / annoncé par groupe.
CORR_AUDACE_GROUPE = {"Cartons": 0.91, "Buts par équipe": 0.92, "Handicap": 0.90, "Corners": 0.96,
                      "Tirs cadrés": 0.98, "Double chance": 0.97}
CORR_AUDACE = {"ecart2_dom": 0.93, "ecart2_ext": 0.98, "vplus_dom": 0.96, "vbtts_dom": 0.98, "vbtts_ext": 0.97}


def _pct(p):
    return f"{p * 100:.0f} %"


def _combines(m, reglages=None):
    """Paris combinés « favori gagne ET … » et « gagne par 2 buts d'écart », calculés sur la grille des scores."""
    pf = m.get("p_finale")
    if not pf:
        return []
    ba = m.get("buts_attendus_ajustes") or m.get("buts_attendus")
    total = (ba[0] + ba[1]) if ba else 2.7
    g = grille(*calibrer(pf, total))
    i, j = np.indices(g.shape)
    D, E = m.get("dom", "Domicile"), m.get("ext", "Extérieur")
    out = []
    for cote, nom, gagne_, adv_marque in (("dom", D, i > j, j > 0), ("ext", E, j > i, i > 0)):
        ecart = (i - j >= 2) if cote == "dom" else (j - i >= 2)
        for cle, groupe, lib, masque in (
                (f"ecart2_{cote}", "Handicap", f"{nom} gagne avec 2 buts d'écart ou plus", ecart),
                (f"vbtts_{cote}", "Résultat + les deux marquent", f"{nom} gagne et les deux équipes marquent", gagne_ & adv_marque),
                (f"vplus_{cote}", "Résultat + buts", f"{nom} gagne et plus de 2,5 buts dans le match", gagne_ & (i + j > 2))):
            p = float(g[masque].sum()) * CORR_AUDACE.get(cle, 1.0)
            out.append({"cle": cle, "groupe": groupe, "question": "combine", "libelle": lib, "p": p, "p_brut": p})
    return out


def paris_audacieux(m, reglages=None, stats=None, exclure=()):
    """
    Paris plus risqués (28 à 62 %, cote juste de 1,6 à 3,5 environ) mais jamais « au hasard » : chacun doit
    s'appuyer sur au moins un argument concret du match (forme, buts récents, absences, avis du modèle
    statistique, historique d'un attaquant contre cet adversaire ou ce style de jeu).
    stats = {"dom": résumé fiche.resume_equipe, "ext": …} (facultatif). Au plus 3 paris, de familles différentes.
    Les probabilités restent honnêtes : un pari à 40 % perd 6 fois sur 10.
    """
    pf = m.get("p_finale")
    if not pf:
        return []
    stats = stats or {}
    rd, re_ = stats.get("dom"), stats.get("ext")
    D, E = m.get("dom", "Domicile"), m.get("ext", "Extérieur")
    nom = {"dom": D, "ext": E}
    r_ = {"dom": rd, "ext": re_}
    autre = {"dom": "ext", "ext": "dom"}
    fav = "dom" if pf[0] >= pf[2] else "ext"
    out_ = autre[fav]
    ba0, baj = m.get("buts_attendus"), m.get("buts_attendus_ajustes")
    pmod, pmar = m.get("p_modele_ajuste") or m.get("p_modele"), m.get("p_marche")
    idx = {"dom": 0, "ext": 2}

    def forme_ok(r):
        return r and r.get("n", 0) >= 6

    def fr(r, k):
        return r[k] / r["n"]

    def modele_plus(i, ecart=0.04):
        """Le modèle statistique croit plus à cette issue que les cotes du marché."""
        if pmod and pmar and pmod[i] - pmar[i] >= ecart:
            return f"Notre modèle statistique la voit à {_pct(pmod[i])}, les cotes du marché seulement à {_pct(pmar[i])}."
        return None

    def absences_plus(cote):
        """Les absences augmentent les buts attendus de cette équipe (défense adverse affaiblie)."""
        k = 0 if cote == "dom" else 1
        if ba0 and baj and ba0[k] > 0 and baj[k] / ba0[k] >= 1.08:
            return f"Avec les absences, les buts attendus de {nom[cote]} passent de {ba0[k]:.2f} à {baj[k]:.2f}."
        return None

    def args_pour(x):
        cle, a = x["cle"], []
        if cle in ("v_dom", "v_ext"):
            c = cle[2:]
            if c != out_:
                return a  # la victoire du favori n'a rien d'audacieux : elle est déjà dans les paris sûrs ou trop évidente
            r, rf = r_[c], r_[fav]
            if forme_ok(r) and forme_ok(rf) and r["pts5"] >= rf["pts5"] + 2:
                a.append(f"{nom[c]} est en meilleure forme : {r['pts5']} points sur ses 5 derniers matchs contre {rf['pts5']} pour {nom[fav]}.")
            if forme_ok(r) and fr(r, "victoires") >= 0.5:
                a.append(f"{nom[c]} a gagné {r['victoires']} de ses {r['n']} derniers matchs.")
            t = modele_plus(idx[c])
            if t:
                a.append(t)
        elif cle == "nul":
            if forme_ok(rd) and forme_ok(re_):
                nd, ne = rd["sans_defaite"] - rd["victoires"], re_["sans_defaite"] - re_["victoires"]
                if nd >= 0.3 * rd["n"] and ne >= 0.3 * re_["n"]:
                    a.append(f"Beaucoup de nuls récents : {nd} pour {D} et {ne} pour {E} sur leurs derniers matchs.")
            if abs(pf[0] - pf[2]) <= 0.10:
                a.append(f"Match très serré : {_pct(pf[0])} pour {D}, {_pct(pf[2])} pour {E}.")
            t = modele_plus(1, 0.03)
            if t:
                a.append(t)
        elif cle in ("dc_dom", "dc_ext"):
            c = cle[3:]
            if c != out_:
                return a
            r = r_[c]
            if forme_ok(r) and fr(r, "sans_defaite") >= 0.6:
                a.append(f"{nom[c]} n'a perdu que {r['n'] - r['sans_defaite']} de ses {r['n']} derniers matchs.")
            t = modele_plus(idx[c])
            if t:
                a.append(t)
        elif cle.startswith(("ecart2_", "vbtts_", "vplus_")):
            c = cle.split("_")[1]
            if c != fav:
                return a  # combinés seulement pour le favori : pour l'outsider ce serait trop improbable
            r, ra = r_[c], r_[autre[c]]
            if cle.startswith("ecart2_"):
                if forme_ok(r) and forme_ok(ra) and r["bp"] >= 1.8 and ra["bc"] >= 1.4:
                    a.append(f"{nom[c]} marque {r['bp']:.1f} buts par match et {nom[autre[c]]} en encaisse {ra['bc']:.1f}.")
            elif cle.startswith("vbtts_"):
                if forme_ok(r) and forme_ok(ra) and fr(r, "victoires") >= 0.5 and fr(ra, "marque") >= 0.7:
                    a.append(f"{nom[c]} a gagné {r['victoires']} de ses {r['n']} derniers matchs, et {nom[autre[c]]} "
                             f"marque presque toujours ({ra['marque']} matchs sur {ra['n']}).")
            else:
                if forme_ok(r) and fr(r, "victoires") >= 0.5 and fr(r, "plus25") >= 0.6:
                    a.append(f"{nom[c]} a gagné {r['victoires']} de ses {r['n']} derniers matchs, avec plus de 2,5 buts "
                             f"dans {r['plus25']} d'entre eux.")
            t = absences_plus(c)
            if t:
                a.append(t)
            t = modele_plus(idx[c])
            if t:
                a.append(t)
        elif cle in ("plus_2", "plus_3"):
            mini = 0.6 if cle == "plus_2" else 0.7
            if forme_ok(rd) and forme_ok(re_) and fr(rd, "plus25") >= mini and fr(re_, "plus25") >= mini:
                a.append(f"Plus de 2,5 buts dans {rd['plus25']}/{rd['n']} matchs de {D} et {re_['plus25']}/{re_['n']} de {E}.")
            for c in ("dom", "ext"):
                t = absences_plus(c)
                if t:
                    a.append(t)
        elif cle == "moins_2":
            if forme_ok(rd) and forme_ok(re_) and fr(rd, "plus25") <= 0.4 and fr(re_, "plus25") <= 0.4:
                a.append(f"Matchs fermés : plus de 2,5 buts seulement dans {rd['plus25']}/{rd['n']} matchs de {D} "
                         f"et {re_['plus25']}/{re_['n']} de {E}.")
        elif cle == "btts_oui":
            if forme_ok(rd) and forme_ok(re_) and fr(rd, "btts") >= 0.6 and fr(re_, "btts") >= 0.6:
                a.append(f"Les deux équipes ont marqué dans {rd['btts']}/{rd['n']} matchs de {D} et {re_['btts']}/{re_['n']} de {E}.")
        elif cle in ("dom_2buts", "ext_2buts"):
            c = cle[:3]
            r, ra = r_[c], r_[autre[c]]
            if forme_ok(r) and forme_ok(ra) and r["bp"] >= 1.8 and ra["bc"] >= 1.4:
                a.append(f"{nom[c]} marque {r['bp']:.1f} buts par match, {nom[autre[c]]} en encaisse {ra['bc']:.1f}.")
            t = absences_plus(c)
            if t:
                a.append(t)
        elif cle.startswith("st|"):
            _, st, qui, sens, n = cle.split("|")
            sa = m.get("stats_attendues") or {}
            lig = (sa.get("_ligue") or {}).get(st)
            if st in sa and lig and st in modele_stats.STATS:
                court = modele_stats.STATS[st][3]
                mu = sa[st][0] if qui == "dom" else sa[st][1] if qui == "ext" else sum(sa[st])
                ref = lig[0] if qui == "dom" else lig[1] if qui == "ext" else sum(lig)
                qui_txt = nom.get(qui, "le match")
                if sens == "plus" and mu >= 1.15 * ref:
                    a.append(f"Le bot attend {mu:.1f} {court} pour {qui_txt}, bien plus que la moyenne de la ligue ({ref:.1f}).")
                elif sens == "moins" and mu <= 0.87 * ref:
                    a.append(f"Le bot attend seulement {mu:.1f} {court} pour {qui_txt}, sous la moyenne de la ligue ({ref:.1f}).")
        elif cle.startswith("but|"):
            j = cle[4:]
            co = next((x for x in ((m.get("confrontations") or {}).get("attaquants") or []) if x.get("joueur") == j), None)
            if co:
                adv = nom["ext" if co.get("cote") == "dom" else "dom"]
                ve = co.get("vs_equipe") or {}
                if ve.get("n", 0) >= 2 and ve.get("buts", 0) >= max(1, ve["n"] / 2):
                    a.append(f"{j} a marqué {ve['buts']} fois en {ve['n']} matchs contre {adv}.")
                vs = co.get("vs_style") or {}
                if (vs.get("facteur") or 1) >= 1.05 and vs.get("tirs90") is not None:
                    a.append(f"{j} tire plus contre les équipes qui jouent en {vs['type']} "
                             f"({vs['tirs90']} tirs par match contre {vs['moy_tirs90']} d'habitude), le style de {adv}.")
                fo = co.get("forme") or {}
                if fo.get("minutes", 0) >= 270 and fo.get("buts", 0) / fo["minutes"] * 90 >= 0.5:
                    a.append(f"{j} est en forme : {fo['buts']} buts sur ses derniers matchs.")
            b = next((x for x in m.get("buteurs") or [] if x.get("joueur") == j), None)
            if b and b.get("buts", 0) >= 8:
                a.append(f"{j} a déjà marqué {b['buts']} buts cette saison.")
        return a

    exclure = set(exclure)
    cands = []
    for x in tous_les_paris(m, reglages) + _combines(m, reglages):
        # correction apprise sur le backtest : les paris retenus parce qu'ils ont un argument passent un peu
        # moins souvent que prévu dans ces groupes (biais de sélection)
        x["p"] *= CORR_AUDACE_GROUPE.get(x["groupe"], 1.0)
        if AUDACE_MIN <= x["p"] <= AUDACE_MAX and x["cle"] not in exclure:
            cands.append(x)
    choix = []
    for x in cands:
        a = args_pour(x)
        if not a:
            continue  # pas d'argument concret : on ne propose pas un risque « pour le plaisir »
        x = dict(x)
        x["arguments"] = a
        x["cote_juste"] = round(1 / x["p"], 2)
        choix.append(x)
    # le plus d'arguments d'abord, puis le plus probable
    choix.sort(key=lambda x: (-len(x["arguments"]), -x["p"]))
    fam = lambda x: "combine" if x["question"] == "combine" else "stats" if x["cle"].startswith("st|") else famille(x["question"])
    # pas de paris qui se contredisent (« moins de 2,5 buts » avec « X marque 2 buts », par exemple)
    beaucoup = lambda c: c.startswith(("plus_", "ecart2_", "vplus_", "vbtts_", "btts_oui")) or c.endswith("_2buts")
    peu = lambda c: c.startswith(("moins_", "btts_non")) or c.endswith("_0but")
    out, vus = [], set()
    for x in choix:
        if fam(x) in vus:
            continue
        if (peu(x["cle"]) and any(beaucoup(y["cle"]) for y in out)) or (beaucoup(x["cle"]) and any(peu(y["cle"]) for y in out)):
            continue
        vus.add(fam(x))
        perd = 1 - x["p"]
        x["explication"] = " ".join(x["arguments"]) + (
            f" Pari risqué : le bot l'estime à {_pct(x['p'])} (cote juste {x['cote_juste']:.2f}), "
            f"donc il perd environ {round(perd * 10)} fois sur 10.")
        x["p"], x["p_brut"] = round(x["p"], 4), round(x["p_brut"], 4)
        out.append(x)
        if len(out) >= AUDACE_NB:
            break
    return out


def paris_stats(m, reglages=None, cible=0.62):
    """Pour chaque stat (tirs, tirs cadrés, corners, cartons) et chaque équipe / le match : la ligne « plus de »
    la plus proche de 62 % (entre 50 et 80 %). Affiché sur le site pour pouvoir les ajouter à une sélection."""
    meilleurs = {}
    for x in tous_les_paris(m, reglages):
        if not x["cle"].startswith("st|") or "|plus|" not in x["cle"] or not 0.5 <= x["p"] <= 0.8:
            continue
        cle = x["cle"].rsplit("|", 2)[0]  # st|stat|qui
        if cle not in meilleurs or abs(x["p"] - cible) < abs(meilleurs[cle]["p"] - cible):
            meilleurs[cle] = x
    ordre = {s: i for i, s in enumerate(modele_stats.STATS)}
    out = sorted(meilleurs.values(), key=lambda x: (ordre.get(x["cle"].split("|")[1], 9), x["cle"]))
    return [{**x, "p": round(x["p"], 4), "p_brut": round(x["p_brut"], 4)} for x in out]


def suivi_audacieux(historique):
    """Réussite des paris audacieux, par type de pari (annoncé contre réel)."""
    return suivi([{"conseil": x} for h in historique for x in h.get("paris_audacieux") or [] if x.get("gagne") is not None])
