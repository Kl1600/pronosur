"""
Calendrier des matchs via l'API publique d'ESPN (gratuite, sans clé) :
championnats suivis, coupes nationales, coupes d'Europe et matchs internationaux.
Le bot y ajoute ses probabilités (voir bot.maj_coupes et moteur.predire_inter).

Remarque : l'API refuse les plages de dates ; on interroge donc jour par jour (en parallèle).
"""
import source_fdorg
import source_oddsapi
import csv
import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:  # pragma: no cover
    PARIS = None

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120 Safari/537.36"}

# type : "ligue" (championnat ; code = données d'historique), "coupe" (coupe nationale ; divisions =
# championnats dont au moins une équipe doit faire partie), "europe", "inter" (sélections nationales)
COMPETITIONS = {
    # championnats
    "eng.1": {"nom": "Premier League", "type": "ligue", "code": "E0"},
    "esp.1": {"nom": "Liga", "type": "ligue", "code": "SP1"},
    "ita.1": {"nom": "Serie A", "type": "ligue", "code": "I1"},
    "ger.1": {"nom": "Bundesliga", "type": "ligue", "code": "D1"},
    "fra.1": {"nom": "Ligue 1", "type": "ligue", "code": "F1"},
    "tur.1": {"nom": "Süper Lig (Turquie)", "type": "ligue", "code": "T1"},
    "por.1": {"nom": "Liga Portugal", "type": "ligue", "code": "P1"},
    "ned.1": {"nom": "Eredivisie (Pays-Bas)", "type": "ligue", "code": "N1"},
    "bel.1": {"nom": "Pro League (Belgique)", "type": "ligue", "code": "B1"},
    "ksa.1": {"nom": "Saudi Pro League", "type": "ligue", "code": "KSA"},
    "usa.1": {"nom": "MLS (États-Unis)", "type": "ligue", "code": "USA"},
    "bra.1": {"nom": "Brasileirão (Brésil)", "type": "ligue", "code": "BRA"},
    # coupes nationales
    "eng.fa": {"nom": "FA Cup", "type": "coupe", "divisions": ["E0", "E1"]},
    "eng.league_cup": {"nom": "Coupe de la Ligue anglaise", "type": "coupe", "divisions": ["E0", "E1"]},
    "esp.copa_del_rey": {"nom": "Coupe du Roi", "type": "coupe", "divisions": ["SP1", "SP2"]},
    "ita.coppa_italia": {"nom": "Coupe d'Italie", "type": "coupe", "divisions": ["I1", "I2"]},
    "ger.dfb_pokal": {"nom": "Coupe d'Allemagne", "type": "coupe", "divisions": ["D1", "D2"]},
    "fra.coupe_de_france": {"nom": "Coupe de France", "type": "coupe", "divisions": ["F1", "F2"]},
    "por.taca.portugal": {"nom": "Coupe du Portugal", "type": "coupe", "divisions": ["P1"]},
    "ned.cup": {"nom": "Coupe des Pays-Bas", "type": "coupe", "divisions": ["N1"]},
    "ksa.kings.cup": {"nom": "Coupe du Roi (Arabie saoudite)", "type": "coupe", "divisions": ["KSA"]},
    "usa.open": {"nom": "US Open Cup", "type": "coupe", "divisions": ["USA"]},
    "bra.copa_do_brazil": {"nom": "Coupe du Brésil", "type": "coupe", "divisions": ["BRA"]},
    # supercoupes nationales
    "esp.super_cup": {"nom": "Supercoupe d'Espagne", "type": "coupe", "divisions": ["SP1", "SP2"], "neutre": True},
    "ita.super_cup": {"nom": "Supercoupe d'Italie", "type": "coupe", "divisions": ["I1", "I2"], "neutre": True},
    "fra.super_cup": {"nom": "Trophée des champions", "type": "coupe", "divisions": ["F1", "F2"], "neutre": True},
    "ger.super_cup": {"nom": "Supercoupe d'Allemagne", "type": "coupe", "divisions": ["D1", "D2"]},
    "ned.supercup": {"nom": "Supercoupe des Pays-Bas", "type": "coupe", "divisions": ["N1"], "neutre": True},
    "bra.supercopa_do_brazil": {"nom": "Supercoupe du Brésil", "type": "coupe", "divisions": ["BRA"], "neutre": True},
    # coupes d'Europe
    "uefa.champions": {"nom": "Ligue des champions", "type": "europe"},
    "uefa.europa": {"nom": "Ligue Europa", "type": "europe"},
    "uefa.europa.conf": {"nom": "Ligue Conférence", "type": "europe"},
    "uefa.super_cup": {"nom": "Supercoupe d'Europe", "type": "europe", "neutre": True},
    # sélections nationales (pas de modèle : probabilités seulement quand ESPN donne des cotes)
    "uefa.nations": {"nom": "Ligue des nations", "type": "inter"},
    "fifa.worldq.uefa": {"nom": "Qualifs Coupe du monde (Europe)", "type": "inter"},
    "uefa.euroq": {"nom": "Qualifs Euro", "type": "inter"},
    "fifa.friendly": {"nom": "Matchs amicaux internationaux", "type": "inter"},
    "fifa.world": {"nom": "Coupe du monde", "type": "inter", "neutre": True},
    "uefa.euro": {"nom": "Euro", "type": "inter", "neutre": True},
}

etat_sources = {}


def _get_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _lire_date(iso):
    # ESPN : "2026-12-02T20:00Z"
    iso = iso.replace("Z", "+0000")
    for fmt in ("%Y-%m-%dT%H:%M%z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            d = datetime.strptime(iso, fmt)
            return d.astimezone(PARIS).replace(tzinfo=None) if PARIS else d.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            continue
    return None


def _cote_decimale(ml):
    """Cote américaine (moneyline) -> cote décimale."""
    try:
        ml = float(ml)
    except (TypeError, ValueError):
        return None
    if ml == 0:
        return None
    return round(1 + (ml / 100 if ml > 0 else 100 / -ml), 2)


def _cotes(comp):
    """Cotes 1/N/2 quand ESPN les fournit (bookmaker américain, souvent DraftKings)."""
    try:
        o = (comp.get("odds") or [])[0]
    except Exception:
        return None
    c = None
    try:
        ml = o["moneyline"]
        lire = lambda cote: _cote_decimale(str((cote.get("close") or {}).get("odds") or (cote.get("open") or {}).get("odds")).replace("+", ""))
        c = [lire(ml["home"]), lire(ml["draw"]), lire(ml["away"])]
    except Exception:
        try:
            c = [_cote_decimale(o["homeTeamOdds"]["moneyLine"]), _cote_decimale(o["drawOdds"]["moneyLine"]),
                 _cote_decimale(o["awayTeamOdds"]["moneyLine"])]
        except Exception:
            return None
    return c if c and all(x and x > 1 for x in c) else None


def _jour(slug, jour):
    """Matchs d'une compétition pour un jour (date ESPN, AAAAMMJJ)."""
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={jour:%Y%m%d}&limit=200"
    try:
        return _get_json(url).get("events", [])
    except urllib.error.HTTPError as e:
        if e.code == 400:  # aucun match ce jour-là pour certaines compétitions
            return []
        raise


def _equipes(comp):
    return {c["homeAway"]: c for c in comp["competitors"]}


def _noms(c):
    t = c["team"]
    return [t.get(k) for k in ("displayName", "shortDisplayName", "name") if t.get(k)]


def _match(slug, ev):
    info = COMPETITIONS[slug]
    comp = ev["competitions"][0]
    eq = _equipes(comp)
    d = _lire_date(ev["date"])
    if not d or "home" not in eq or "away" not in eq:
        return None
    ke = d.strftime("%Y-%m-%d %H:%M")
    dom, ext = eq["home"]["team"]["displayName"], eq["away"]["team"]["displayName"]
    st = comp.get("status", {}).get("type", {})
    return {
        "cle": f"ESPN:{slug}|{ke[:10]}|{dom}|{ext}", "slug": slug, "type": info["type"], "espn_id": ev.get("id"),
        "ligue": info["nom"], "dom": dom, "ext": ext, "noms_dom": _noms(eq["home"]), "noms_ext": _noms(eq["away"]),
        "coup_envoi": ke, "neutre": bool(comp.get("neutralSite")) or info.get("neutre", False),
        "cotes": _cotes(comp), "etat": st.get("state", "pre"), "termine": bool(st.get("completed")),
        "statut": str(st.get("name", "")) + " " + str(st.get("shortDetail", "")),
        "score": [eq["home"].get("score"), eq["away"].get("score")],
    }


def _plusieurs(taches):
    """taches : liste de (slug, jour) -> {(slug, jour): événements ou exception}"""
    def f(t):
        try:
            return t, _jour(*t)
        except Exception as ex:
            return t, ex
    with ThreadPoolExecutor(max_workers=12) as ex:
        return dict(ex.map(f, taches))


# Compétitions demandées mais absentes de toutes les sources gratuites trouvées
NON_DISPONIBLES = ["Coupe de Turquie", "Coupe de Belgique"]


def horizon(slug, jours_ligue=10, jours_coupe=25):
    """Championnats : 10 jours à l'avance. Coupes, Europe, sélections (matchs espacés) : 25 jours."""
    return jours_ligue if COMPETITIONS[slug]["type"] == "ligue" else jours_coupe


def tous_les_matchs(jours=None, slugs=None):
    """Matchs à venir des compétitions suivies."""
    slugs = slugs or list(COMPETITIONS)
    debut = datetime.now(timezone.utc).date()
    taches = [(s, debut + timedelta(days=i)) for s in slugs for i in range((jours or horizon(s)) + 1)]
    res = _plusieurs(taches)
    tout, vus, bloques = [], set(), []
    for s in slugs:
        erreurs, n = 0, 0
        nj = jours or horizon(s)
        for i in range(nj + 1):
            evs = res[(s, debut + timedelta(days=i))]
            if isinstance(evs, Exception):
                erreurs += 1
                continue
            for ev in evs:
                try:
                    m = _match(s, ev)
                except Exception:
                    m = None
                if m and m["etat"] == "pre" and m["cle"] not in vus:
                    vus.add(m["cle"]); tout.append(m); n += 1
        nom = COMPETITIONS[s]["nom"]
        etat_sources[nom] = {"type": COMPETITIONS[s]["type"], "n": n, "jours": nj,
                             "ok": erreurs <= nj // 2, "erreurs": erreurs}
        if erreurs > nj // 2:
            bloques.append(s)
    # ESPN refuse la connexion (fréquent depuis un serveur) : on prend ces compétitions chez football-data.org
    if bloques and source_fdorg.disponible():
        try:
            secours = source_fdorg.matchs_a_venir(bloques, COMPETITIONS)
            for m in secours:
                if m["cle"] not in vus:
                    vus.add(m["cle"]); tout.append(m)
            for s in {m["slug"] for m in secours}:
                nom = COMPETITIONS[s]["nom"]
                etat_sources[nom] = {**etat_sources.get(nom, {}), "ok": True, "source": "football-data.org",
                                     "n": sum(1 for m in secours if m["slug"] == s)}
        except Exception as ex:
            print("football-data.org indisponible :", ex, flush=True)
    # compétitions que football-data.org gratuit n'a pas (coupes, Europa, Conférence, Turquie, Belgique) :
    # calendrier de The Odds API (gratuit, sans crédit)
    reste = [s for s in bloques if s not in source_fdorg.CODES or not source_fdorg.disponible()]
    if reste and source_oddsapi.disponible():
        try:
            secours = source_oddsapi.matchs_a_venir(reste, COMPETITIONS)
            for m in secours:
                if m["cle"] not in vus:
                    vus.add(m["cle"]); tout.append(m)
            for s in {m["slug"] for m in secours}:
                nom = COMPETITIONS[s]["nom"]
                etat_sources[nom] = {**etat_sources.get(nom, {}), "ok": True, "source": "The Odds API",
                                     "n": sum(1 for m in secours if m["slug"] == s)}
        except Exception as ex:
            print("The Odds API indisponible :", ex, flush=True)
    return sorted(tout, key=lambda m: m["coup_envoi"])


def resultat_90(m):
    """Résultat (0/1/2) à la fin du temps réglementaire d'un match terminé."""
    st = m["statut"].upper()
    sh, sa = int(m["score"][0]), int(m["score"][1])
    if "AET" in st or "PEN" in st or "EXTRA" in st:
        return 1  # prolongation ou tirs au but : c'était nul après 90 minutes
    return 0 if sh > sa else 1 if sh == sa else 2


def resultats(slug, debut, fin):
    """Résultats entre deux dates : {(dom, ext): {"resultat": 0/1/2, "score": [buts dom, buts ext]}}"""
    jours = [(slug, debut + timedelta(days=i)) for i in range((fin - debut).days + 1)]
    out = {}
    reponses = _plusieurs(jours)
    if all(isinstance(evs, Exception) for evs in reponses.values()):
        # ESPN injoignable : résultats pris chez football-data.org, sinon chez The Odds API (3 derniers jours)
        if slug in source_fdorg.CODES and source_fdorg.disponible():
            try:
                return source_fdorg.resultats(slug, debut, fin, COMPETITIONS)
            except Exception:
                return {}
        if source_oddsapi.disponible():
            try:
                return source_oddsapi.resultats(slug, COMPETITIONS)
            except Exception:
                return {}
        return {}
    for t, evs in reponses.items():
        if isinstance(evs, Exception):
            continue
        for ev in evs:
            try:
                m = _match(slug, ev)
                if m and m["termine"]:
                    out[(m["dom"], m["ext"])] = {"resultat": resultat_90(m), "score": [int(x) for x in m["score"]]}
            except Exception:
                continue
    return out


def historique(slug, chemin, jours=480):
    """
    Construit (puis complète) l'historique d'un championnat absent de football-data (ex. Arabie saoudite)
    dans un fichier CSV au même format : Date, HomeTeam, AwayTeam, FTHG, FTAG, FTR.
    """
    lignes = {}
    if os.path.exists(chemin):
        with open(chemin, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                lignes[(r["Date"], r["HomeTeam"], r["AwayTeam"])] = r
        jours = 10  # déjà construit : on ajoute seulement les derniers jours
    fin = datetime.now(timezone.utc).date()
    taches = [(slug, fin - timedelta(days=i)) for i in range(jours + 1)]
    for t, evs in _plusieurs(taches).items():
        if isinstance(evs, Exception):
            continue
        for ev in evs:
            try:
                m = _match(slug, ev)
                if not m or not m["termine"]:
                    continue
                sh, sa = int(m["score"][0]), int(m["score"][1])
                d = datetime.strptime(m["coup_envoi"][:10], "%Y-%m-%d").strftime("%d/%m/%Y")
                lignes[(d, m["dom"], m["ext"])] = {"Date": d, "HomeTeam": m["dom"], "AwayTeam": m["ext"], "FTHG": sh,
                                                   "FTAG": sa, "FTR": "H" if sh > sa else "D" if sh == sa else "A"}
            except Exception:
                continue
    if lignes:
        tmp = chemin + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"])
            w.writeheader()
            for r in lignes.values():
                w.writerow(r)
        os.replace(tmp, chemin)
    return len(lignes)


if __name__ == "__main__":
    ms = tous_les_matchs()
    for k, v in etat_sources.items():
        print(f"  {k} : {v['n']} match(s) dans les {v['jours']} jours" + ("" if v["ok"] else " (source indisponible)"))
    for m in ms[:20]:
        print(m["coup_envoi"], m["ligue"], m["dom"], "-", m["ext"])
