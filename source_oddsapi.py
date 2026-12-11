"""
The Odds API (https://the-odds-api.com), clé dans cle_oddsapi.txt (offre gratuite : 500 crédits par mois).

Trois usages :
1. Calendrier des compétitions qu'ESPN ne donne plus au serveur (coupes nationales, Ligue Europa,
   Ligue Conférence, Turquie, Belgique…) : endpoint « events », GRATUIT (0 crédit).
2. Résultats de ces compétitions : endpoint « scores » avec daysFrom=3 (2 crédits par appel),
   seulement les jours où un match de la compétition attend son résultat.
3. Cotes Betclic France (« betclic_fr ») : endpoint « odds », 1 crédit par marché et par appel,
   seulement pour les compétitions qui ont un match dans les 48 h, et au plus toutes les 36 h
   (réglable). On garde toujours une réserve de crédits pour les résultats.

Les matchs sont rendus au format de calendrier._match (clé « ESPN:slug|jour|dom|ext »).
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DOSSIER = os.path.dirname(os.path.abspath(__file__))
API = "https://api.the-odds-api.com/v4/sports"
BOOKMAKER = "betclic_fr"

# slug du bot -> clé de compétition The Odds API
SPORTS = {
    "eng.1": "soccer_epl", "esp.1": "soccer_spain_la_liga", "ita.1": "soccer_italy_serie_a",
    "ger.1": "soccer_germany_bundesliga", "fra.1": "soccer_france_ligue_one",
    "por.1": "soccer_portugal_primeira_liga", "ned.1": "soccer_netherlands_eredivisie",
    "tur.1": "soccer_turkey_super_league", "bel.1": "soccer_belgium_first_div",
    "uefa.champions": "soccer_uefa_champs_league", "uefa.europa": "soccer_uefa_europa_league",
    "uefa.europa.conf": "soccer_uefa_europa_conference_league",
    "fra.coupe_de_france": "soccer_france_coupe_de_france", "eng.fa": "soccer_fa_cup",
    "eng.league_cup": "soccer_england_efl_cup", "esp.copa_del_rey": "soccer_spain_copa_del_rey",
    "ita.coppa_italia": "soccer_italy_coppa_italia", "ger.dfb_pokal": "soccer_germany_dfb_pokal",
}
RESERVE = 120  # crédits gardés pour les résultats : en dessous, plus de cotes jusqu'au mois suivant
_CACHE = {}
ETAT = {"restant": None, "utilise": None, "maj": None}
F_CACHE = os.path.join(DOSSIER, "cache_oddsapi.json")  # garde les cotes entre deux redémarrages


def cle():
    try:
        with open(os.path.join(DOSSIER, "cle_oddsapi.txt"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def disponible():
    return bool(cle())


def _charger_cache():
    if _CACHE or not os.path.exists(F_CACHE):
        return
    try:
        with open(F_CACHE, encoding="utf-8") as f:
            d = json.load(f)
        _CACHE.update({k: tuple(v) for k, v in d.get("cache", {}).items()})
        ETAT.update(d.get("etat", {}))
    except Exception:
        pass


def _sauver_cache():
    try:
        garde = {k: v for k, v in _CACHE.items() if "/odds" in k or "/scores" in k}
        with open(F_CACHE + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"cache": garde, "etat": ETAT}, f)
        os.replace(F_CACHE + ".tmp", F_CACHE)
    except Exception:
        pass


def _appel(chemin, params, garde):
    """GET sur l'API ; la clé n'apparaît jamais dans les journaux ni dans le cache."""
    _charger_cache()
    id_cache = chemin + "?" + urllib.parse.urlencode(sorted(params.items()))
    if id_cache in _CACHE and time.time() - _CACHE[id_cache][0] < garde:
        return _CACHE[id_cache][1]
    url = f"{API}/{chemin}?" + urllib.parse.urlencode({**params, "apiKey": cle()})
    req = urllib.request.Request(url, headers={"User-Agent": "PronoSur"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read().decode())
            rest, used = r.headers.get("x-requests-remaining"), r.headers.get("x-requests-used")
    except urllib.error.HTTPError as ex:
        raise RuntimeError(f"The Odds API : erreur HTTP {ex.code}") from None  # sans l'URL (elle contient la clé)
    if rest is not None:
        ETAT.update({"restant": int(float(rest)), "utilise": int(float(used or 0)),
                     "maj": datetime.now().strftime("%Y-%m-%d %H:%M")})
    _CACHE[id_cache] = (time.time(), d)
    _sauver_cache()
    return d


def _heure_locale(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)


def _match(slug, ev, infos):
    info = infos[slug]
    dom, ext = ev.get("home_team"), ev.get("away_team")
    if not dom or not ext:
        return None
    ke = _heure_locale(ev["commence_time"]).strftime("%Y-%m-%d %H:%M")
    return {
        "cle": f"ESPN:{slug}|{ke[:10]}|{dom}|{ext}", "slug": slug, "type": info["type"], "espn_id": None,
        "ligue": info["nom"], "dom": dom, "ext": ext, "noms_dom": [dom], "noms_ext": [ext],
        "coup_envoi": ke, "neutre": info.get("neutre", False), "cotes": None,
        "etat": "pre", "termine": False, "statut": "", "score": [None, None],
        "source": "The Odds API", "oddsapi_id": ev.get("id"),
    }


def matchs_a_venir(slugs, infos, jours=10):
    """Matchs à venir (gratuit : l'endpoint events ne consomme aucun crédit)."""
    if not disponible():
        return []
    fin = datetime.now(timezone.utc) + timedelta(days=jours)
    out = []
    for s in slugs:
        if s not in SPORTS:
            continue
        try:
            evs = _appel(f"{SPORTS[s]}/events", {"dateFormat": "iso"}, garde=3 * 3600)
        except Exception:
            continue
        for ev in evs if isinstance(evs, list) else []:
            try:
                if datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")) > fin:
                    continue
                m = _match(s, ev, infos)
            except Exception:
                m = None
            if m and m["coup_envoi"] > datetime.now().strftime("%Y-%m-%d %H:%M"):
                out.append(m)
    return out


def resultats(slug, infos):
    """
    {(dom, ext): {"resultat": 0/1/2, "score": [...]}} des 3 derniers jours (2 crédits, gardé 6 h).
    Attention : le score peut inclure la prolongation (l'API ne précise pas) ; en coupe, un match
    terminé sur un écart d'un but après prolongation sera donc parfois compté comme une victoire.
    """
    if slug not in SPORTS or not disponible():
        return {}
    d = _appel(f"{SPORTS[slug]}/scores", {"daysFrom": 3, "dateFormat": "iso"}, garde=6 * 3600)
    out = {}
    for ev in d if isinstance(d, list) else []:
        if not ev.get("completed") or not ev.get("scores"):
            continue
        sc = {x.get("name"): x.get("score") for x in ev["scores"]}
        try:
            sh, sa = int(sc[ev["home_team"]]), int(sc[ev["away_team"]])
        except Exception:
            continue
        out[(ev["home_team"], ev["away_team"])] = {"resultat": 0 if sh > sa else 1 if sh == sa else 2,
                                                   "score": [sh, sa]}
    return out


def cotes_betclic(slugs_actifs, heures=36, marches=("h2h", "totals")):
    """
    Cotes Betclic des compétitions qui ont un match bientôt :
    {slug: [{"dom", "ext", "debut", "1n2": [c1, cN, c2] ou None, "buts": {ligne: [plus, moins]}}]}.
    Chaque compétition est rafraîchie au plus toutes les `heures` heures (1 crédit par marché).
    """
    if not disponible():
        return {}
    out = {}
    for s in slugs_actifs:
        if s not in SPORTS:
            continue
        params = {"regions": "fr", "bookmakers": BOOKMAKER, "markets": ",".join(marches),
                  "oddsFormat": "decimal", "dateFormat": "iso"}
        id_cache = f"{SPORTS[s]}/odds?" + urllib.parse.urlencode(sorted(params.items()))
        _charger_cache()
        en_cache = id_cache in _CACHE and time.time() - _CACHE[id_cache][0] < heures * 3600
        if not en_cache and ETAT.get("restant") is not None and ETAT["restant"] < RESERVE + len(marches):
            d = _CACHE.get(id_cache, (0, []))[1]  # plus assez de crédits : on garde les dernières cotes connues
        else:
            try:
                d = _appel(f"{SPORTS[s]}/odds", params, garde=heures * 3600)
            except Exception:
                d = _CACHE.get(id_cache, (0, []))[1]
        lst = []
        for ev in d if isinstance(d, list) else []:
            bk = next((b for b in ev.get("bookmakers") or [] if b.get("key") == BOOKMAKER), None)
            if not bk:
                continue
            x = {"dom": ev.get("home_team"), "ext": ev.get("away_team"), "debut": ev.get("commence_time"),
                 "1n2": None, "buts": {}, "maj": bk.get("last_update")}
            for mk in bk.get("markets") or []:
                o = mk.get("outcomes") or []
                if mk.get("key") == "h2h":
                    c = {y.get("name"): y.get("price") for y in o}
                    if x["dom"] in c and x["ext"] in c and "Draw" in c:
                        x["1n2"] = [c[x["dom"]], c["Draw"], c[x["ext"]]]
                elif mk.get("key") == "totals":
                    for y in o:
                        ligne = y.get("point")
                        if ligne is None:
                            continue
                        paire = x["buts"].setdefault(str(ligne), [None, None])
                        paire[0 if y.get("name") == "Over" else 1] = y.get("price")
            lst.append(x)
        out[s] = lst
    return out
