"""
Source de secours : l'API gratuite football-data.org (clé dans cle_footballdata.txt).

Sert quand ESPN refuse la connexion (ESPN bloque les serveurs d'hébergement comme OVH).
L'offre gratuite couvre : Ligue des champions, Premier League, Liga, Serie A, Bundesliga, Ligue 1,
Liga Portugal, Eredivisie, Brasileirão (pas de cotes, pas de compositions).
Limite : 10 appels par minute ; on fait un seul appel par mise à jour du calendrier.

Les matchs sont rendus au même format que calendrier._match, pour que le bot les traite comme
ceux d'ESPN (même clé « ESPN:slug|jour|dom|ext »), et leurs résultats servent à l'apprentissage.
"""
import json
import os
import time
import urllib.parse
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

DOSSIER = os.path.dirname(os.path.abspath(__file__))
API = "https://api.football-data.org/v4/matches"
# code football-data.org -> slug ESPN utilisé par le bot
SLUGS = {"CL": "uefa.champions", "PL": "eng.1", "PD": "esp.1", "SA": "ita.1", "BL1": "ger.1",
         "FL1": "fra.1", "PPL": "por.1", "DED": "ned.1", "BSA": "bra.1"}
CODES = {v: k for k, v in SLUGS.items()}
_CACHE = {}


def cle():
    try:
        with open(os.path.join(DOSSIER, "cle_footballdata.txt"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def disponible():
    return bool(cle())


_APPELS = []  # horodatages des derniers appels (offre gratuite : 10 par minute)


def _attendre_tour(max_par_minute=8):
    """Attend si besoin pour rester sous la limite d'appels de l'offre gratuite."""
    while True:
        maintenant = time.time()
        _APPELS[:] = [t for t in _APPELS if maintenant - t < 60]
        if len(_APPELS) < max_par_minute:
            _APPELS.append(maintenant)
            return
        time.sleep(60 - (maintenant - _APPELS[0]) + 0.5)


def _appel(params, garde=600, chemin=None):
    """Un appel à l'API, gardé en mémoire `garde` secondes (respecte la limite de 10 appels/min)."""
    url = (chemin or API) + "?" + urllib.parse.urlencode(params)
    if url in _CACHE and time.time() - _CACHE[url][0] < garde:
        return _CACHE[url][1]
    req = urllib.request.Request(url, headers={"X-Auth-Token": cle(), "User-Agent": "PronoSur"})
    for essai in range(3):
        _attendre_tour()
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read().decode())
            break
        except urllib.error.HTTPError as ex:
            if ex.code != 429 or essai == 2:
                raise
            time.sleep(61)  # limite dépassée : on attend que la minute se libère
    _CACHE[url] = (time.time(), d)
    return d


def _heure_locale(iso):
    d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return d.astimezone().replace(tzinfo=None)


def _noms(t):
    return [x for x in (t.get("name"), t.get("shortName"), t.get("tla")) if x]


def _convertir(ev, infos):
    slug = SLUGS.get((ev.get("competition") or {}).get("code"))
    if not slug:
        return None
    info = infos[slug]
    h, a = ev.get("homeTeam") or {}, ev.get("awayTeam") or {}
    dom, ext = h.get("shortName") or h.get("name"), a.get("shortName") or a.get("name")
    if not dom or not ext:
        return None  # équipes pas encore connues (tirage à venir)
    ke = _heure_locale(ev["utcDate"]).strftime("%Y-%m-%d %H:%M")
    statut = ev.get("status", "")
    sc = ev.get("score") or {}
    duree = sc.get("duration") or "REGULAR"
    reg = sc.get("regularTime") or sc.get("fullTime") or {}
    return {
        "cle": f"ESPN:{slug}|{ke[:10]}|{dom}|{ext}", "slug": slug, "type": info["type"], "espn_id": None,
        "ligue": info["nom"], "dom": dom, "ext": ext, "noms_dom": _noms(h), "noms_ext": _noms(a),
        "coup_envoi": ke, "neutre": info.get("neutre", False), "cotes": None,
        "etat": "pre" if statut in ("SCHEDULED", "TIMED") else "post" if statut == "FINISHED" else "in",
        "termine": statut == "FINISHED",
        "statut": "FT" if duree == "REGULAR" else "AET",
        "score": [reg.get("home"), reg.get("away")],
        "source": "football-data.org",
    }


def matchs_a_venir(slugs, infos, jours=10):
    """Matchs pas encore commencés des compétitions demandées (format calendrier._match)."""
    codes = sorted({CODES[s] for s in slugs if s in CODES})
    if not codes or not disponible():
        return []
    debut = datetime.now(timezone.utc).date()
    d = _appel({"competitions": ",".join(codes), "dateFrom": str(debut),
                "dateTo": str(debut + timedelta(days=min(jours, 10)))}, garde=1800)
    out = []
    for ev in d.get("matches", []):
        m = _convertir(ev, infos)
        if m and m["etat"] == "pre":
            out.append(m)
    return out


def resultats(slug, debut, fin, infos):
    """{(dom, ext): {"resultat": 0/1/2, "score": [...]}} des matchs terminés (résultat après 90 minutes)."""
    if slug not in CODES or not disponible():
        return {}
    d = _appel({"competitions": CODES[slug], "dateFrom": str(debut.date()), "dateTo": str(fin.date()),
                "status": "FINISHED"}, garde=900)
    out = {}
    for ev in d.get("matches", []):
        m = _convertir(ev, infos)
        if not m or not m["termine"] or None in m["score"]:
            continue
        sh, sa = int(m["score"][0]), int(m["score"][1])
        r = 1 if m["statut"] == "AET" else 0 if sh > sa else 1 if sh == sa else 2
        out[(m["dom"], m["ext"])] = {"resultat": r, "score": [sh, sa]}
    return out


def leaders(slug):
    """
    Meilleurs buteurs et passeurs d'un championnat (offre gratuite : endpoint « scorers »), gardés 12 h :
    {nom d'équipe: {joueur: {"buts", "passes", "matchs"}}}. Chaque équipe est rangée sous son nom complet,
    son nom court et son nom football-data (« Paris SG »), pour la retrouver quelle que soit la source du match.
    """
    if slug not in CODES or not disponible():
        return {}
    import equipes
    d = _appel({"limit": 200}, garde=12 * 3600,
               chemin=f"https://api.football-data.org/v4/competitions/{CODES[slug]}/scorers")
    out = {}
    for x in d.get("scorers", []):
        p, t = x.get("player") or {}, x.get("team") or {}
        if not p.get("name") or not t.get("name"):
            continue
        st = {"buts": int(x.get("goals") or 0), "passes": int(x.get("assists") or 0),
              "matchs": int(x.get("playedMatches") or 0)}
        noms = {t.get("name"), t.get("shortName"), equipes.ALIAS_COURT.get(equipes.cle_courte(t["name"])),
                equipes.ALIAS_COURT.get(equipes.cle_courte(t.get("shortName") or ""))}
        for n in noms:
            if n:
                out.setdefault(n, {})[p["name"]] = st
    return out
