"""
Confrontations des attaquants (données ESPN, club et sélection nationale).

Pour chaque match des 26 h à venir et chaque attaquant probable des deux équipes :
  1) ses 5 derniers matchs contre l'équipe adverse (buts, passes décisives, tirs) ;
  2) ses 5 derniers matchs face à chaque défenseur probable de l'adversaire, en club ou en sélection
     (matchs où les deux ont joué, dans des équipes opposées) ;
  3) le style de l'adversaire, estimé par sa possession moyenne sur ses derniers matchs :
       ≤ 43 % : « bloc bas » (il laisse le ballon et défend bas)
       ≥ 57 % : « possession / bloc haut » (il garde le ballon, défend haut)
       sinon  : « équilibré »
     puis ce qu'a fait l'attaquant lors de ses derniers matchs contre ce type d'adversaire,
     comparé à sa moyenne.
     ESPN ne donne pas la hauteur du pressing : la possession est l'indicateur le plus proche disponible.

Effet sur le prono (prudent) :
  - sur les paris « buteur », on corrige un peu la probabilité de l'attaquant selon ses tirs face à ce style
    (rapport « tirs par match contre ce style / tirs par match en général », ramené vers 1 quand il y a peu
    de matchs, et limité entre −15 % et +15 %) ;
  - les confrontations directes (contre l'équipe, contre un défenseur) sont affichées mais ne changent pas les
    probabilités : 1 à 5 matchs, c'est trop peu pour en tirer une règle, et les cotes les intègrent déjà.

Les feuilles de match terminées ne changent plus : elles sont gardées sur le disque (data/cache_espn).
Compatible Python 3.9.
"""
import json
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120 Safari/537.36"}
SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
CORE = "https://sports.core.api.espn.com/v2/sports/soccer/leagues/all"

# ordre de priorité : avant-centre, puis ailiers, puis meneur offensif
POSTES_ATT = ["F", "CF", "ST", "CF-L", "CF-R", "LF", "RF", "LW", "RW", "AM-L", "AM-R", "AM"]
POSTES_DEF = {"CD", "CD-L", "CD-R", "LB", "RB", "LWB", "RWB", "SW", "D", "CB"}
BLOC_BAS, BLOC_HAUT = 43.0, 57.0
N_ATT, N_DEF, N_DERNIERS = 3, 4, 5
N_RECENTS, N_STYLE = 25, 8

_mem = {}


def _get(url, ttl=None):
    """JSON d'ESPN, avec un cache en mémoire (ttl en secondes ; None = toujours)."""
    now = time.time()
    if url in _mem and (ttl is None or now - _mem[url][0] < ttl):
        return _mem[url][1]
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read().decode("utf-8"))
    _mem[url] = (now, d)
    return d


def _par(f, xs, n=6):
    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(f, xs))


# ------------------------------------------------------------------ feuilles de match (compactes, sur disque)
def _num(stats, nom):
    for s in stats or []:
        if s.get("name") == nom:
            try:
                return float(s.get("value") or 0)
            except Exception:
                return 0.0
    return 0.0


def compacter(d, slug, eid):
    """Feuille de match ESPN réduite à ce qui sert ici."""
    comp = ((d.get("header") or {}).get("competitions") or [{}])[0]
    fini = bool((((comp.get("status") or {}).get("type")) or {}).get("completed"))
    equipes = {}
    for c in comp.get("competitors") or []:
        t = c.get("team") or {}
        ls = c.get("linescores") or []
        mt = None
        try:
            mt = int(float(ls[0].get("displayValue", ls[0].get("value")))) if ls else None
        except Exception:
            mt = None
        equipes[str(t.get("id"))] = {"nom": t.get("displayName"), "cote": c.get("homeAway"), "score": c.get("score"), "mt": mt}
    for t in (d.get("boxscore") or {}).get("teams") or []:
        tid = str((t.get("team") or {}).get("id"))
        p = None
        for s in t.get("statistics") or []:
            if s.get("name") == "possessionPct":
                try:
                    p = float(s.get("displayValue"))
                except Exception:
                    p = None
        if tid in equipes:
            equipes[tid]["possession"] = p
            tirs = None
            for x in t.get("statistics") or []:
                if x.get("name") == "totalShots":
                    try:
                        tirs = int(float(x.get("displayValue", x.get("value"))))
                    except Exception:
                        tirs = None
            equipes[tid]["tirs"] = tirs
    joueurs = {}
    for r in d.get("rosters") or []:
        tid = str((r.get("team") or {}).get("id"))
        for x in r.get("roster") or []:
            a = x.get("athlete") or {}
            if not a.get("id"):
                continue
            st = x.get("stats") or []
            titulaire, entre, sorti = bool(x.get("starter")), bool(x.get("subbedIn")), bool(x.get("subbedOut"))
            minutes = (70 if sorti else 90) if titulaire else (20 if entre else 0)
            joueurs[str(a["id"])] = {"nom": a.get("displayName"), "equipe": tid,
                                     "poste": (x.get("position") or {}).get("abbreviation"),
                                     "titulaire": titulaire, "minutes": minutes,
                                     "buts": int(_num(st, "totalGoals")), "passes": int(_num(st, "goalAssists")),
                                     "tirs": int(_num(st, "totalShots"))}
    premier = None
    for k in d.get("keyEvents") or []:
        if k.get("scoringPlay"):
            premier = str((k.get("team") or {}).get("id")) if (k.get("team") or {}).get("id") else None
            break  # les faits de match sont dans l'ordre chronologique
    return {"id": str(eid), "slug": slug, "date": comp.get("date"), "fini": fini, "equipes": equipes, "joueurs": joueurs,
            "premier": premier}


class Feuilles:
    def __init__(self, dossier):
        self.dossier = dossier
        os.makedirs(dossier, exist_ok=True)

    def get(self, slug, eid, ttl=None):
        f = os.path.join(self.dossier, f"{slug}_{eid}.json")
        if os.path.exists(f):
            try:
                with open(f, encoding="utf-8") as h:
                    return json.load(h)
            except Exception:
                pass
        try:
            c = compacter(_get(f"{SITE}/{slug}/summary?event={eid}", ttl or 600), slug, eid)
        except Exception:
            return None
        if c["fini"] and c["joueurs"]:
            tmp = f + ".tmp"
            with open(tmp, "w", encoding="utf-8") as h:
                json.dump(c, h, ensure_ascii=False)
            os.replace(tmp, f)
        return c


# ------------------------------------------------------------------ historique d'un joueur
REF = re.compile(r"leagues/([^/]+)/events/(\d+)")


def saisons(maintenant):
    """Saisons ESPN à regarder (la saison 2026 = 2026-27)."""
    y = maintenant.year if maintenant.month >= 7 else maintenant.year - 1
    return [y, y - 1, y - 2]


def matchs_joueur(aid, maintenant):
    """[(saison, slug, id du match, id de son équipe)] des matchs joués, saison la plus récente d'abord."""
    out = []
    for i, y in enumerate(saisons(maintenant)):
        lot = []
        try:
            d = _get(f"{CORE}/seasons/{y}/athletes/{aid}/eventlog?limit=200", 6 * 3600 if i == 0 else 7 * 86400)
        except Exception:
            continue
        for it in ((d.get("events") or {}).get("items")) or []:
            if not it.get("played"):
                continue
            m = REF.search(((it.get("event") or {}).get("$ref")) or "")
            if m and m.group(1) != "club.friendly":
                lot.append((y, m.group(1), m.group(2), str(it.get("teamId"))))
        out += lot[::-1]  # ESPN les liste du plus ancien au plus récent dans une saison
    return out


def stats_joueur(aid, feuilles_):
    """Totaux d'un joueur sur une liste de feuilles de match (celles où il a joué)."""
    t = {"n": 0, "minutes": 0, "buts": 0, "passes": 0, "tirs": 0}
    for f in feuilles_:
        j = (f.get("joueurs") or {}).get(str(aid))
        if not j or not j["minutes"]:
            continue
        t["n"] += 1
        for k in ("minutes", "buts", "passes", "tirs"):
            t[k] += j[k]
    return t


def resume_match(aid, f):
    j = f["joueurs"][str(aid)]
    adv = next((e for tid, e in f["equipes"].items() if tid != j["equipe"]), {})
    moi = f["equipes"].get(j["equipe"], {})
    return {"date": (f.get("date") or "")[:10], "adversaire": adv.get("nom"),
            "score": f"{moi.get('score', '?')}-{adv.get('score', '?')}", "buts": j["buts"], "passes": j["passes"],
            "tirs": j["tirs"], "titulaire": j["titulaire"]}


def possession_adverse(aid, f):
    j = f["joueurs"].get(str(aid))
    if not j:
        return None
    adv = next((e for tid, e in f["equipes"].items() if tid != j["equipe"]), None)
    return adv.get("possession") if adv else None


def type_style(p):
    if p is None:
        return None
    return "bloc bas" if p <= BLOC_BAS else "possession / bloc haut" if p >= BLOC_HAUT else "équilibré"


# ------------------------------------------------------------------ compos probables et style des équipes
def equipes_du_match(slug, eid, F):
    """{"dom": team_id, "ext": team_id} et la feuille du match (compo officielle si publiée)."""
    f = F.get(slug, eid, ttl=300)
    if not f:
        return None, None
    ids = {e["cote"]: tid for tid, e in f["equipes"].items()}
    if "home" not in ids or "away" not in ids:
        return None, f
    return {"dom": ids["home"], "ext": ids["away"]}, f


def derniers_matchs_equipe(slug, tid, maintenant, n=8):
    """Derniers matchs terminés d'une équipe dans son championnat : [(slug, id)], du plus récent au plus ancien."""
    evs = []
    for i, y in enumerate(saisons(maintenant)[:2]):
        try:
            d = _get(f"{SITE}/{slug}/teams/{tid}/schedule" + (f"?season={y}" if i else ""), 3 * 3600 if i == 0 else 7 * 86400)
        except Exception:
            continue
        for e in d.get("events") or []:
            c = (e.get("competitions") or [{}])[0]
            if ((c.get("status") or {}).get("type") or {}).get("completed"):
                evs.append((e.get("date") or "", slug, str(e.get("id"))))
        if len(evs) >= n:
            break
    evs.sort(reverse=True)
    vus, out = set(), []
    for _, s, i in evs:
        if i not in vus:
            vus.add(i)
            out.append((s, i))
    return out[:n]


def compo_probable(tid, feuille_match, slug, maintenant, F):
    """Joueurs probables {id: {nom, poste}} : compo officielle si publiée, sinon celle du dernier match."""
    def depuis(f):
        return {aid: {"nom": j["nom"], "poste": j["poste"]} for aid, j in f["joueurs"].items()
                if j["equipe"] == tid and j["titulaire"]}
    if feuille_match and depuis(feuille_match):
        return depuis(feuille_match), True
    for s, i in derniers_matchs_equipe(slug, tid, maintenant, 3):
        f = F.get(s, i)
        if f and depuis(f):
            return depuis(f), False
    return {}, False


def style_equipe(slug, tid, maintenant, F):
    ps = []
    for s, i in derniers_matchs_equipe(slug, tid, maintenant, N_STYLE):
        f = F.get(s, i)
        p = f and (f["equipes"].get(tid) or {}).get("possession")
        if p is not None:
            ps.append(p)
    if not ps:
        return None
    moy = sum(ps) / len(ps)
    return {"possession": round(moy, 1), "type": type_style(moy), "n": len(ps)}


# ------------------------------------------------------------------ analyse d'un match
def analyser(m, dossier_cache, maintenant=None):
    """Résultat stocké dans m["confrontations"] (ou None si pas de données)."""
    maintenant = maintenant or datetime.now()
    F = Feuilles(dossier_cache)
    ids, feuille = equipes_du_match(m["slug"], m["espn_id"], F)
    if not ids:
        return None
    slug = m["slug"]
    compos, officielle = {}, False
    for cote in ("dom", "ext"):
        compos[cote], off = compo_probable(ids[cote], feuille, slug, maintenant, F)
        officielle = officielle or off
    styles = {cote: style_equipe(slug, ids[cote], maintenant, F) for cote in ("dom", "ext")}

    # joueurs utiles et leur historique (en parallèle)
    attaquants = {c: sorted([(a, j) for a, j in compos[c].items() if j["poste"] in POSTES_ATT],
                            key=lambda x: POSTES_ATT.index(x[1]["poste"]))[:N_ATT] for c in ("dom", "ext")}
    defenseurs = {c: [(a, j) for a, j in compos[c].items() if j["poste"] in POSTES_DEF][:N_DEF] for c in ("dom", "ext")}
    tous = [a for c in ("dom", "ext") for a, _ in attaquants[c] + defenseurs[c]]
    hist = dict(zip(tous, _par(lambda a: matchs_joueur(a, maintenant), tous)))
    adv_events = {c: {i for _, i in derniers_matchs_equipe(slug, ids["ext" if c == "dom" else "dom"], maintenant, 120)}
                  for c in ("dom", "ext")}

    out = {"style": styles, "compo_officielle": officielle, "attaquants": [], "maj": maintenant.strftime("%Y-%m-%d %H:%M")}
    for cote in ("dom", "ext"):
        adv = "ext" if cote == "dom" else "dom"
        tid_adv = ids[adv]
        for aid, ja in attaquants[cote]:
            ev_a = hist.get(aid) or []
            par_id = {i: (y, s, t) for y, s, i, t in ev_a}
            # 1) contre l'équipe adverse : matchs de l'adversaire (championnat) + matchs face à ses défenseurs
            cand = set(i for i in par_id if i in adv_events[cote])
            # 2) contre chaque défenseur : matchs joués par les deux, dans des équipes opposées
            communs = {}
            for did, jd in defenseurs[adv]:
                ev_d = {i: t for _, _, i, t in hist.get(did) or []}
                c = [i for i in par_id if i in ev_d and ev_d[i] != par_id[i][2]]
                communs[did] = c
                cand.update(c)
            # 3) ses derniers matchs (forme, style des adversaires)
            recents = [i for _, _, i, _ in ev_a[:N_RECENTS]]
            cand.update(recents)
            feuilles = {}
            for i, f in zip(sorted(cand), _par(lambda i: F.get(par_id[i][1], i), sorted(cand))):
                if f and f.get("fini") and str(aid) in f["joueurs"]:
                    feuilles[i] = f
            par_date = lambda xs: sorted((feuilles[i] for i in xs if i in feuilles), key=lambda f: f.get("date") or "", reverse=True)

            vs_eq = [f for f in par_date(cand) if tid_adv in f["equipes"] and f["joueurs"][str(aid)]["equipe"] != tid_adv][:N_DERNIERS]
            vs_def = []
            for did, jd in defenseurs[adv]:
                fs = par_date(communs.get(did) or [])[:N_DERNIERS]
                if fs:
                    s = stats_joueur(aid, fs)
                    vs_def.append({"defenseur": jd["nom"], "poste": jd["poste"], **s,
                                   "matchs": [resume_match(aid, f) for f in fs]})
            rec = par_date(recents)
            tout = stats_joueur(aid, rec)
            st_adv = (styles.get(adv) or {}).get("type")
            vs_style = None
            if st_adv:
                fs = [f for f in rec if type_style(possession_adverse(aid, f)) == st_adv]
                s = stats_joueur(aid, fs)
                if tout["minutes"] >= 270:
                    moy_t = tout["tirs"] / tout["minutes"] * 90
                    moy_b = tout["buts"] / tout["minutes"] * 90
                    k = 6.0  # équivaut à 6 matchs « moyens » ajoutés : peu de matchs -> facteur proche de 1
                    t90 = (s["tirs"] + k * moy_t) / (s["minutes"] / 90 + k) if moy_t > 0 else 0
                    facteur = max(0.85, min(1.15, t90 / moy_t)) if moy_t > 0 else 1.0
                    if st_adv == "équilibré":
                        facteur = 1.0  # seuls les styles marqués (bloc bas / haut) justifient une correction
                    vs_style = {"type": st_adv, **s,
                                "buts90": round(s["buts"] / s["minutes"] * 90, 2) if s["minutes"] else None,
                                "tirs90": round(s["tirs"] / s["minutes"] * 90, 1) if s["minutes"] else None,
                                "moy_buts90": round(moy_b, 2), "moy_tirs90": round(moy_t, 1), "facteur": round(facteur, 3)}
            out["attaquants"].append({
                "joueur": ja["nom"], "id": aid, "poste": ja["poste"], "cote": cote, "equipe": m[cote],
                "vs_equipe": {**stats_joueur(aid, vs_eq), "matchs": [resume_match(aid, f) for f in vs_eq]},
                "vs_defenseurs": vs_def,
                "vs_style": vs_style,
                "forme": tout,
            })
    return out if out["attaquants"] or any(styles.values()) else None
