"""
Suivi automatique des pronos du canal (utilisé par bot_canal.py). Python 3 seul, aucune dépendance.

1) trouver_match("PSG - OM")          : cherche le match sur l'API publique d'ESPN (gratuite, sans clé),
                                         aujourd'hui et les 3 jours suivants, dans les compétitions suivies.
2) comprendre_pari("Victoire PSG", …) : traduit le pari en conditions vérifiables (résultat, buts, buteur…).
3) lire_match(slug, id)                : score, état (à venir / en cours / terminé), buteurs.
4) evaluer(conditions, match)          : True (gagné), False (perdu) ou None (pas encore décidé / pas compris).
   Pendant le match, un pari déjà sûr (ex. « plus de 1,5 buts » quand il y a déjà 2 buts) est décidé tout de suite.

Les paris se jugent sur le temps réglementaire (90 minutes + arrêts de jeu), comme chez les bookmakers.
"""
import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:  # pragma: no cover
    PARIS = None

SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120 Safari/537.36"}

# compétitions où chercher les matchs (mêmes que le site, plus quelques divisions inférieures)
SLUGS = [
    "fra.1", "fra.2", "eng.1", "eng.2", "esp.1", "esp.2", "ita.1", "ita.2", "ger.1", "ger.2", "por.1", "ned.1",
    "bel.1", "tur.1", "sco.1", "ksa.1", "usa.1", "bra.1", "arg.1", "mex.1",
    "uefa.champions", "uefa.europa", "uefa.europa.conf", "uefa.super_cup",
    "fra.coupe_de_france", "eng.fa", "eng.league_cup", "esp.copa_del_rey", "ita.coppa_italia", "ger.dfb_pokal",
    "por.taca.portugal", "ned.cup", "esp.super_cup", "ita.super_cup", "fra.super_cup",
    "uefa.nations", "fifa.worldq.uefa", "uefa.euroq", "fifa.friendly", "fifa.world", "uefa.euro",
]

# surnoms courants -> nom tel qu'ESPN l'écrit (en minuscules, sans accents)
ALIAS = {
    "psg": "paris saint-germain", "paris sg": "paris saint-germain", "paris": "paris saint-germain",
    "om": "marseille", "ol": "lyon", "asse": "saint-etienne", "losc": "lille", "ogcn": "nice",
    "rcl": "lens", "rcsa": "strasbourg", "fcn": "nantes", "sb29": "brest", "tfc": "toulouse",
    "barca": "barcelona", "fc barcelone": "barcelona", "barcelone": "barcelona",
    "real": "real madrid", "atletico": "atletico madrid", "atletico de madrid": "atletico madrid", "atm": "atletico madrid",
    "seville": "sevilla", "betis": "real betis", "bilbao": "athletic club", "athletic bilbao": "athletic club",
    "man city": "manchester city", "city": "manchester city", "man united": "manchester united",
    "man utd": "manchester united", "united": "manchester united", "spurs": "tottenham hotspur",
    "tottenham": "tottenham hotspur", "wolves": "wolverhampton", "newcastle": "newcastle united",
    "inter": "internazionale", "inter milan": "internazionale", "inter milano": "internazionale",
    "milan": "ac milan", "ac milan": "ac milan", "juve": "juventus", "naples": "napoli", "rome": "as roma", "roma": "as roma",
    "lazio": "lazio", "bayern": "bayern munich", "bayern munchen": "bayern munich", "dortmund": "borussia dortmund",
    "bvb": "borussia dortmund", "leverkusen": "bayer leverkusen", "gladbach": "borussia monchengladbach",
    "leipzig": "rb leipzig", "benfica": "benfica", "porto": "fc porto", "sporting": "sporting cp",
    "ajax": "ajax", "psv": "psv eindhoven", "galatasaray": "galatasaray", "fenerbahce": "fenerbahce",
    "allemagne": "germany", "angleterre": "england", "espagne": "spain", "italie": "italy", "belgique": "belgium",
    "pays-bas": "netherlands", "pays bas": "netherlands", "bresil": "brazil", "argentine": "argentina",
    "maroc": "morocco", "algerie": "algeria", "tunisie": "tunisia", "senegal": "senegal", "suisse": "switzerland",
    "croatie": "croatia", "danemark": "denmark", "suede": "sweden", "norvege": "norway", "pologne": "poland",
    "autriche": "austria", "ecosse": "scotland", "pays de galles": "wales", "irlande": "ireland",
    "etats-unis": "united states", "usa": "united states", "mexique": "mexico", "japon": "japan",
    "coree du sud": "south korea", "turquie": "turkey", "grece": "greece", "hongrie": "hungary",
    "republique tcheque": "czechia", "tchequie": "czechia", "ukraine": "ukraine", "serbie": "serbia",
    "cameroun": "cameroon", "cote d'ivoire": "ivory coast", "egypte": "egypt", "colombie": "colombia",
    "uruguay": "uruguay", "chili": "chile", "perou": "peru", "equateur": "ecuador",
}
MOTS_VIDES = {"fc", "cf", "ac", "as", "sc", "afc", "club", "de", "du", "la", "le", "les", "the", "rc", "us", "sv",
              "ssc", "cd", "ud", "sd", "ca", "real", "fk", "sk", "if", "bk", "1", "04", "05", "09", "1899", "1900", "1901"}


def _get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9' -]", " ", s).replace("'", " ")
    return re.sub(r"\s+", " ", s).strip()


def _mots(s):
    return {w for w in norm(s).replace("-", " ").split() if w not in MOTS_VIDES and len(w) > 1}


def ressemblance(saisi, noms):
    """0 à 1 : à quel point le nom saisi (« PSG », « Man City »…) correspond à l'un des noms ESPN."""
    s = norm(saisi)
    s = ALIAS.get(s, s)
    best = 0.0
    for n in noms:
        n = norm(n)
        if not n:
            continue
        if s == n:
            return 1.0
        if len(s) >= 4 and (s in n or n in s):
            best = max(best, 0.9)
        a, b = _mots(s), _mots(n)
        if a and b:
            commun = len(a & b) / min(len(a), len(b))
            best = max(best, 0.85 * commun)
    return best


def separer_equipes(texte):
    """« PSG - OM », « PSG vs OM », « PSG – OM » -> ("PSG", "OM")."""
    for sep in (" - ", " – ", " — ", " vs ", " v ", " contre ", " x ", "-", "–"):
        if sep in texte.lower():
            i = texte.lower().index(sep)
            a, b = texte[:i].strip(), texte[i + len(sep):].strip()
            if a and b:
                return a, b
    return None


def _date(iso):
    try:
        d = datetime.strptime(iso.replace("Z", "+0000"), "%Y-%m-%dT%H:%M%z")
    except ValueError:
        try:
            d = datetime.strptime(iso.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return None
    return d.astimezone(PARIS).replace(tzinfo=None) if PARIS else d.astimezone(timezone.utc).replace(tzinfo=None)


_CACHE = {}


def _jour(slug, jour):
    """Matchs d'une compétition un jour donné (gardés 10 minutes : plusieurs /prono d'affilée vont vite)."""
    cle = (slug, str(jour))
    if cle in _CACHE and time.time() - _CACHE[cle][0] < 600:
        return slug, _CACHE[cle][1]
    try:
        evs = _get(f"{SITE}/{slug}/scoreboard?dates={jour:%Y%m%d}&limit=200").get("events", [])
    except Exception:
        return slug, []
    _CACHE[cle] = (time.time(), evs)
    return slug, evs


def trouver_match(texte, maintenant=None, jours=3):
    """
    Match ESPN correspondant au texte (« PSG - OM »), parmi les matchs pas encore terminés depuis 3 h,
    aujourd'hui et les jours suivants. Renvoie un dict (slug, id, dom, ext, coup_envoi…) ou None.
    """
    eq = separer_equipes(texte)
    if not eq:
        return None
    maintenant = maintenant or datetime.now()
    taches = [(s, (maintenant + timedelta(days=k)).date()) for k in range(-1, jours) for s in SLUGS]
    with ThreadPoolExecutor(12) as ex:
        resultats = list(ex.map(lambda t: _jour(*t), taches))
    meilleur, score_max = None, 0.0
    vus = set()
    for slug, evs in resultats:
        for ev in evs:
            if ev.get("id") in vus:
                continue
            vus.add(ev.get("id"))
            try:
                comp = ev["competitions"][0]
                cs = {c["homeAway"]: c for c in comp["competitors"]}
                noms = {k: [cs[k]["team"].get(x) for x in ("displayName", "shortDisplayName", "name", "abbreviation")]
                        for k in ("home", "away")}
                d = _date(ev["date"])
            except Exception:
                continue
            if not d or d < maintenant - timedelta(hours=3):
                continue
            direct = min(ressemblance(eq[0], noms["home"]), ressemblance(eq[1], noms["away"]))
            inverse = min(ressemblance(eq[0], noms["away"]), ressemblance(eq[1], noms["home"])) - 0.05
            s = max(direct, inverse)
            # à score égal, le match le plus proche dans le temps
            s -= (d - maintenant).total_seconds() / 86400 * 0.01
            if s > score_max:
                score_max = s
                meilleur = {"slug": slug, "id": str(ev["id"]), "dom": cs["home"]["team"]["displayName"],
                            "ext": cs["away"]["team"]["displayName"], "coup_envoi": d.strftime("%Y-%m-%d %H:%M"),
                            "noms_dom": [x for x in noms["home"] if x], "noms_ext": [x for x in noms["away"] if x]}
    return meilleur if score_max >= 0.6 else None


# ------------------------------------------------------------------ compréhension du pari
def _nombre(s):
    return float(s.replace(",", "."))


def _equipe(txt, match):
    """« PSG » -> "dom" / "ext" / None, selon les noms du match."""
    d = ressemblance(txt, match["noms_dom"] + [match["dom"]])
    e = ressemblance(txt, match["noms_ext"] + [match["ext"]])
    if max(d, e) < 0.6 or abs(d - e) < 0.05:
        return None
    return "dom" if d > e else "ext"


STATS_ESPN = {"cadres": "shotsOnTarget", "tirs": "totalShots", "corners": "wonCorners", "cartons": "yellowCards"}
MOTS_STATS = (("tirs cadres", "cadres"), ("tir cadre", "cadres"), ("tirs", "tirs"), ("tir", "tirs"),
              ("corners", "corners"), ("corner", "corners"), ("cartons", "cartons"), ("carton", "cartons"))


def _condition_stat(t0, match):
    """« PSG : plus de 13,5 tirs », « Match : moins de 9,5 corners », « plus de 3,5 cartons jaunes »."""
    n = norm(t0).replace("-", " ")
    m = re.search(r"(plus|moins) de (\d+)[ .,]5 (.+)$", n.replace(",", " ").replace(".", " "))
    if not m:
        return None
    reste = m.group(3)
    st = next((v for mot, v in MOTS_STATS if reste.startswith(mot)), None)
    if not st:
        return None
    avant = re.split(r"(plus|moins) de", n)[0].strip(" :")
    qui = None
    if avant and avant not in ("match", "dans le match", "total"):
        qui = _equipe(avant, match)
        if not qui:
            return None
    return {"type": "stat", "stat": st, "qui": qui, "sens": m.group(1), "n": int(m.group(2))}


def _une_condition(t, match):
    """Une partie du pari -> condition (dict) ou None si on ne comprend pas."""
    c = _condition_stat(t, match)
    if c:
        return c
    t0 = t.strip()
    t = norm(t0).replace("-", " ")
    t = re.sub(r"\s+", " ", t)
    brut = t0.lower().replace(",", ".")
    # buts (plus / moins de N,5) — pour le match ou pour une équipe
    m = re.search(r"(plus de|over|\+|moins de|under|-)\s*(\d+(?:[.,]5)?)\s*(buts?|goals?)?", brut)
    apres = brut[m.end():].strip(" .") if m else ""
    # « plus de 17,5 tirs », « plus de 9,5 corners » : ce ne sont pas des buts
    if m and apres and not apres.startswith(("but", "goal", "dans le match", "au total")):
        m = None
    if m and ("but" in brut or "goal" in brut or "over" in brut or "under" in brut or m.group(1) in ("plus de", "moins de")):
        n = _nombre(m.group(2))
        if n != int(n):  # seulement les lignes en ,5 (pas de remboursement possible)
            sens = "plus" if m.group(1) in ("plus de", "over", "+") else "moins"
            avant = t0[:m.start()].strip(" :")
            qui = _equipe(avant, match) if avant and not re.search(r"match|total", norm(avant)) else None
            if qui is None and avant and _mots(avant) - {"match", "total", "buts", "but", "dans", "le"}:
                qui = _equipe(avant, match)
                if qui is None:
                    return None
            return {"type": "buts", "qui": qui, "sens": sens, "n": int(n)}
    # les deux équipes marquent
    if re.search(r"(les )?(deux|2) equipes? (marquent|marque)|btts|ambas", t):
        non = bool(re.search(r"\bnon\b|\bno\b|ne marquent pas|pas", t))
        return {"type": "btts", "oui": not non}
    # double chance
    m = re.search(r"^double chance\s*:?\s*(.+)$", t)
    if m:
        qui = _equipe(m.group(1), match)
        return {"type": "dc", "qui": qui} if qui else None
    m = re.search(r"^(.*?)\s+ou\s+(match )?nul$", t)
    if m:
        qui = _equipe(m.group(1).replace("double chance", ""), match)
        return {"type": "dc", "qui": qui} if qui else None
    if t in ("1n", "1x"):
        return {"type": "dc", "qui": "dom"}
    if t in ("n2", "x2"):
        return {"type": "dc", "qui": "ext"}
    if t in ("12", "pas de nul", "pas de match nul"):
        return {"type": "pas_nul"}
    # match nul
    if t in ("nul", "match nul", "n", "x", "draw"):
        return {"type": "nul"}
    if t in ("1",):
        return {"type": "victoire", "qui": "dom"}
    if t in ("2",):
        return {"type": "victoire", "qui": "ext"}
    # écart : « PSG gagne par 2 buts d'écart », « PSG -1.5 »
    m = re.search(r"^(.*?)\s*(gagne|victoire)?\s*(par|avec)?\s*(\d) buts? d ?ecart", t)
    if m:
        qui = _equipe(m.group(1).replace("victoire", ""), match)
        return {"type": "ecart", "qui": qui, "n": int(m.group(4))} if qui else None
    m = re.search(r"^(.*?)\s*\(?\s*-\s*(\d+[.,]5)\s*\)?$", t0.strip())
    if m and "but" not in brut:
        qui = _equipe(m.group(1), match)
        return {"type": "ecart", "qui": qui, "n": int(_nombre(m.group(2))) + 1} if qui else None
    # buteur : « Mbappé buteur », « Mbappé marque », « But de Mbappé », « Buteur : Mbappé »
    m = (re.search(r"^buteur\s*:?\s*(.+)$", t) or re.search(r"^(?:but de|un but de)\s+(.+)$", t)
         or re.search(r"^(.+?)\s+(buteur|marque|marque un but|marque au moins 1 but|scores?)(\s+.*)?$", t))
    if m:
        nom = m.group(1).strip()
        qui = _equipe(nom, match)
        if qui:  # c'est une équipe qui « marque » (au moins 1 but)
            return {"type": "buts", "qui": qui, "sens": "plus", "n": 0}
        # nom du joueur tel qu'il a été écrit (avec majuscules et accents)
        joli = re.sub(r"(?i)\b(un but de|but de|buteur|marque au moins 1 but|marque un but|marque|scores?)\b", "", t0)
        joli = re.sub(r"\s+", " ", joli).strip(" :-")
        return {"type": "buteur", "joueur": joli or nom}
    # victoire : « Victoire PSG », « PSG gagne », « PSG vainqueur »
    m = re.search(r"^(victoire|vainqueur|gagnant)\s*(de |du |d )?(.+)$", t) or re.search(r"^(.+?)\s+(gagne|vainqueur|l emporte|victoire)$", t)
    if m:
        nom = m.group(3) if m.group(1) in ("victoire", "vainqueur", "gagnant") else m.group(1)
        qui = _equipe(nom, match)
        return {"type": "victoire", "qui": qui} if qui else None
    qui = _equipe(t0, match)  # juste le nom d'une équipe : sa victoire
    if qui:
        return {"type": "victoire", "qui": qui}
    return None


def comprendre_pari(pari, match):
    """Pari en texte -> liste de conditions (toutes doivent passer), ou None si une partie n'est pas comprise."""
    parties = re.split(r"\s+(?:et|&|\+)\s+|\s*/\s*|\s*;\s*", pari.strip())
    conds = [_une_condition(p, match) for p in parties if p.strip()]
    return conds if conds and all(conds) else None


def decrire(c, match):
    """Condition -> texte court (pour vérifier ce que le bot a compris)."""
    nom = lambda q: match[q] if q else "le match"
    t = c["type"]
    if t == "victoire":
        return f"victoire {nom(c['qui'])}"
    if t == "nul":
        return "match nul"
    if t == "dc":
        return f"{nom(c['qui'])} ou match nul"
    if t == "pas_nul":
        return "pas de match nul"
    if t == "btts":
        return "les deux équipes marquent" if c["oui"] else "une équipe au moins ne marque pas"
    if t == "ecart":
        return f"{nom(c['qui'])} gagne avec {c['n']} buts d'écart ou plus"
    if t == "buts":
        if c["sens"] == "plus" and c["n"] == 0:
            return f"{nom(c['qui'])} marque"
        return f"{'plus' if c['sens'] == 'plus' else 'moins'} de {c['n']},5 buts" + (f" pour {match[c['qui']]}" if c["qui"] else " dans le match")
    if t == "buteur":
        return f"but de {c['joueur']}"
    if t == "stat":
        mots = {"tirs": "tirs", "cadres": "tirs cadrés", "corners": "corners", "cartons": "cartons jaunes"}[c["stat"]]
        return f"{c['sens']} de {c['n']},5 {mots}" + (f" pour {match[c['qui']]}" if c["qui"] else " dans le match")
    return str(c)


# ------------------------------------------------------------------ état du match et verdict
def lire_match(slug, eid):
    """{"etat": "pre"/"in"/"post", "fini", "annule", "score": [d, e] (90 min), "buteurs": [noms], "joueurs": [noms], "detail"}"""
    d = _get(f"{SITE}/{slug}/summary?event={eid}")
    comp = ((d.get("header") or {}).get("competitions") or [{}])[0]
    st = ((comp.get("status") or {}).get("type")) or {}
    nom_st = str(st.get("name", "")).upper()
    cs = {c.get("homeAway"): c for c in comp.get("competitors") or []}
    score = [int(float(cs[k].get("score") or 0)) if k in cs else 0 for k in ("home", "away")]
    prolong = any(x in nom_st for x in ("AET", "PEN", "EXTRA", "SHOOTOUT"))
    if prolong:
        # score à la fin du temps réglementaire : les deux premières périodes
        try:
            score = [sum(int(float(p.get("displayValue", p.get("value", 0)))) for p in (cs[k].get("linescores") or [])[:2])
                     for k in ("home", "away")]
        except Exception:
            pass
    stats = {}
    ids = {str((cs[k].get("team") or {}).get("id")): i for i, k in enumerate(("home", "away")) if k in cs}
    for eqp in (d.get("boxscore") or {}).get("teams") or []:
        cote = {"home": 0, "away": 1}.get(eqp.get("homeAway"), ids.get(str((eqp.get("team") or {}).get("id"))))
        if cote is None:
            continue
        for x in eqp.get("statistics") or []:
            for st, nom_espn in STATS_ESPN.items():
                if x.get("name") == nom_espn:
                    try:
                        stats.setdefault(st, [None, None])[cote] = int(float(x.get("displayValue") or x.get("value")))
                    except (TypeError, ValueError):
                        pass
    buteurs, joueurs = [], []
    for r in d.get("rosters") or []:
        for x in r.get("roster") or []:
            a = (x.get("athlete") or {}).get("displayName")
            if not a:
                continue
            joueurs.append(a)
            for s in x.get("stats") or []:
                if s.get("name") == "totalGoals" and float(s.get("value") or 0) > 0:
                    buteurs.append(a)
    for k in d.get("keyEvents") or []:  # au cas où les compos ne sont pas remplies
        if k.get("scoringPlay") and "own" not in str((k.get("type") or {}).get("text", "")).lower():
            for p in k.get("participants") or []:
                n = (p.get("athlete") or {}).get("displayName")
                if n and n not in buteurs:
                    buteurs.append(n)
                break
    def logo(k):
        t = (cs.get(k) or {}).get("team") or {}
        lg = t.get("logos") or []
        return (lg[0].get("href") if lg else None) or t.get("logo")
    return {"etat": st.get("state", "pre"), "fini": bool(st.get("completed")) and st.get("state") == "post",
            "ligue": ((d.get("header") or {}).get("league") or {}).get("name"), "logos": [logo("home"), logo("away")],
            "annule": any(x in nom_st for x in ("POSTPONED", "CANCELED", "CANCELLED", "ABANDONED", "SUSPENDED")),
            "score": score, "buteurs": buteurs, "joueurs": joueurs,
            "stats": {k: v for k, v in stats.items() if None not in v},
            "detail": st.get("shortDetail") or st.get("detail") or ""}


def _joueur_present(nom, liste):
    return max((ressemblance(nom, [x, x.split()[-1]]) for x in liste), default=0) >= 0.85


def _verdict(c, m):
    """True / False / None (pas encore décidé). Pendant le match, seulement ce qui ne peut plus changer."""
    h, a = m["score"]
    fini = m["fini"]
    t = c["type"]
    if t == "buts":
        n = (h + a) if c["qui"] is None else (h if c["qui"] == "dom" else a)
        if n > c["n"]:
            return c["sens"] == "plus"
        return (c["sens"] == "moins") if fini else None
    if t == "btts":
        if h > 0 and a > 0:
            return c["oui"]
        return (not c["oui"]) if fini else None
    if t == "stat":
        v = (m.get("stats") or {}).get(c["stat"])
        if not v:
            return None  # stat pas (encore) donnée par ESPN : réglage à la main
        x = v[0] if c["qui"] == "dom" else v[1] if c["qui"] == "ext" else v[0] + v[1]
        if x > c["n"]:
            return c["sens"] == "plus"
        return (c["sens"] == "moins") if fini else None
    if t == "buteur":
        if _joueur_present(c["joueur"], m["buteurs"]):
            return True
        if not fini:
            return None
        # joueur introuvable sur la feuille de match : on ne tranche pas (souvent remboursé s'il n'a pas joué)
        return False if _joueur_present(c["joueur"], m["joueurs"]) else None
    if not fini:
        return None
    if t == "victoire":
        return h > a if c["qui"] == "dom" else a > h
    if t == "nul":
        return h == a
    if t == "dc":
        return h >= a if c["qui"] == "dom" else a >= h
    if t == "pas_nul":
        return h != a
    if t == "ecart":
        return (h - a if c["qui"] == "dom" else a - h) >= c["n"]
    return None


def evaluer(conditions, m):
    """Toutes les conditions : False dès qu'une est perdue, True quand toutes sont gagnées, sinon None."""
    v = [_verdict(c, m) for c in conditions]
    if any(x is False for x in v):
        return False
    if all(x is True for x in v):
        return True
    return None
