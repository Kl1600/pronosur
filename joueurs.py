"""
Joueurs clés absents ou incertains, et leur effet sur les buts attendus.

Sources :
  - ESPN : meilleurs buteurs et passeurs de chaque championnat (50 premiers),
    et compos officielles (publiées environ 1 h avant le match)
  - Google Actualités : titres de presse qui annoncent un joueur blessé, suspendu, forfait ou incertain

Méthode (volontairement prudente) :
  poids du joueur = (buts + 0,5 × passes décisives) / buts de son équipe cette saison (max 40 %)
  absence confirmée (pas dans la compo officielle) : buts attendus de l'équipe × (1 − 0,5 × poids)
  remplaçant au coup d'envoi ou absence annoncée par la presse : × (1 − 0,25 × poids)
  baisse totale limitée à 30 % par équipe.
Le « 0,5 » vient du fait qu'un remplaçant marque aussi : un absent ne retire pas tous ses buts.
"""
import json
import re
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import actu

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120 Safari/537.36"}
MOTS_ABSENCE = r"(bless|forfait|absent|suspendu|suspension|incertain|ménag|menag|out\b|ruled out|injur|suspended|doubt|sidelined|miss(es)? )"

_cache = {}


def _get_json(url, ttl):
    now = time.time()
    if url in _cache and now - _cache[url][0] < ttl:
        return _cache[url][1]
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read().decode("utf-8"))
    _cache[url] = (now, d)
    return d


def norm(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def leaders_ligue(slug):
    """{nom d'équipe ESPN: {joueur: {"buts", "passes", "matchs"}}} pour un championnat (cache 12 h)."""
    d = _get_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/statistics", 12 * 3600)
    out = {}
    for cat in d.get("stats", []):
        cle = {"goalsLeaders": "buts", "assistsLeaders": "passes"}.get(cat.get("name"))
        if not cle:
            continue
        for l in cat.get("leaders", []):
            a = l.get("athlete") or {}
            eq = (a.get("team") or {}).get("displayName") or (l.get("team") or {}).get("displayName")
            if not eq or not a.get("displayName"):
                continue
            j = out.setdefault(eq, {}).setdefault(a["displayName"], {"buts": 0, "passes": 0, "matchs": 0})
            j[cle] = int(l.get("value") or 0)
            m = re.search(r"Matches:\s*(\d+)", str(l.get("displayValue", "")))
            if m:
                j["matchs"] = max(j["matchs"], int(m.group(1)))
    return out


def compo(slug, espn_id, ttl):
    """{nom d'équipe: {"titulaires": set, "remplacants": set}} si la compo est publiée, sinon {}."""
    d = _get_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/summary?event={espn_id}", ttl)
    out = {}
    for r in d.get("rosters", []):
        roster = r.get("roster") or []
        if not roster:
            continue
        eq = (r.get("team") or {}).get("displayName")
        out[eq] = {"titulaires": {x["athlete"]["displayName"] for x in roster if x.get("starter") and x.get("athlete")},
                   "remplacants": {x["athlete"]["displayName"] for x in roster if not x.get("starter") and x.get("athlete")}}
    return out


def presse(equipe, joueurs):
    """Titres de presse récents qui annoncent un de ces joueurs absent ou incertain."""
    if not joueurs:
        return {}
    items = actu.google_actu(f'"{equipe}" blessé OR forfait OR absent OR suspendu OR incertain', jours=3, ttl=3 * 3600)
    items += actu.google_actu(f'"{equipe}" injury OR "ruled out" OR suspended OR doubt', jours=3, langue="en", ttl=3 * 3600)
    out = {}
    for j in joueurs:
        nom = norm(j.split()[-1])
        if len(nom) < 3:
            continue
        for a in items:
            t = norm(a["titre"])
            if re.search(rf"\b{re.escape(nom)}\b", t) and re.search(MOTS_ABSENCE, t):
                out.setdefault(j, {"titre": a["titre"], "source": a["source"], "lien": a["lien"],
                                   "date": a["date"].strftime("%Y-%m-%d %H:%M")})
    return out


def analyser_equipe(equipe, joueurs_cles, buts_equipe, compo_eq, articles):
    """Renvoie (facteur sur les buts attendus, liste des absents/incertains)."""
    absents, baisse = [], 0.0
    for nom, st in joueurs_cles.items():
        poids = min(0.4, (st["buts"] + 0.5 * st["passes"]) / max(buts_equipe, 1))
        if poids < 0.08:  # joueur trop peu décisif pour changer quelque chose
            continue
        statut = None
        if compo_eq:
            if nom in compo_eq["titulaires"]:
                continue
            statut = "remplaçant" if nom in compo_eq["remplacants"] else "absent (compo officielle)"
        elif nom in articles:
            statut = "incertain ou absent (presse)"
        if not statut:
            continue
        coef = 0.5 if statut.startswith("absent") else 0.25
        baisse += coef * poids
        absents.append({"joueur": nom, "buts": st["buts"], "passes": st["passes"], "poids": round(poids, 2),
                        "statut": statut, "article": articles.get(nom)})
    return max(0.7, 1 - baisse), absents


def en_parallele(f, taches, n=6):
    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(f, taches))
