"""
Fiche de match : présentation en quelques lignes et explication de chaque pari.

- Présentation : forme des deux équipes (5 derniers matchs), classement et objectif de la saison,
  absents importants, joueur le plus susceptible d'être décisif.
- Explication : pour chaque pari proposé, les chiffres qui le justifient (buts marqués et encaissés,
  matchs à plus de 2,5 buts, les deux équipes ont marqué, tirs, forme…).

Tout est calculé à partir des résultats déjà téléchargés par le bot (football-data) ; les absents et
les joueurs viennent de l'analyse des absences (ESPN ou football-data.org) et, s'il y en a, de l'IA.
Aucun pari n'est sûr : les textes le rappellent.
"""
from datetime import datetime

import pandas as pd

N_FORME = 5
N_STATS = 10


def debut_saison(lg, maintenant=None):
    now = maintenant or datetime.now()
    if lg in ("USA", "BRA", "ARG", "JPN", "NOR", "SWE", "KSA"):
        return datetime(now.year, 1, 1) if lg != "KSA" else datetime(now.year if now.month >= 7 else now.year - 1, 7, 1)
    return datetime(now.year if now.month >= 7 else now.year - 1, 7, 1)


def stats_ligue(res, lg, maintenant=None):
    """
    {équipe: {"derniers": [ {date, adv, dom, bp, bc, tp, tc} … ] (du plus récent au plus ancien),
              "rang", "nb_equipes", "points", "joues"}} pour un championnat.
    """
    now = pd.Timestamp(maintenant or datetime.now())
    r = res[res.Date <= now]
    tirs = "HS" in r.columns and "AS" in r.columns
    par = {}
    for row in r.tail(4000).itertuples(index=False):
        d = row.Date
        hs = getattr(row, "HS", None) if tirs else None
        as_ = getattr(row, "AS", None) if tirs else None
        for eq, adv, dom, bp, bc, tp, tc in ((row.HomeTeam, row.AwayTeam, True, row.FTHG, row.FTAG, hs, as_),
                                             (row.AwayTeam, row.HomeTeam, False, row.FTAG, row.FTHG, as_, hs)):
            par.setdefault(eq, []).append({"date": d, "adv": adv, "dom": dom, "bp": int(bp), "bc": int(bc),
                                           "tp": None if tp is None or pd.isna(tp) else int(tp),
                                           "tc": None if tc is None or pd.isna(tc) else int(tc)})
    # classement de la saison en cours
    s = r[r.Date >= pd.Timestamp(debut_saison(lg, now.to_pydatetime()))]
    pts, joues, diff, bp = {}, {}, {}, {}
    for h, a, hg, ag in zip(s.HomeTeam, s.AwayTeam, s.FTHG, s.FTAG):
        hg, ag = int(hg), int(ag)
        for e in (h, a):
            pts.setdefault(e, 0); joues.setdefault(e, 0); diff.setdefault(e, 0); bp.setdefault(e, 0)
        joues[h] += 1; joues[a] += 1
        diff[h] += hg - ag; diff[a] += ag - hg
        bp[h] += hg; bp[a] += ag
        if hg > ag:
            pts[h] += 3
        elif hg < ag:
            pts[a] += 3
        else:
            pts[h] += 1; pts[a] += 1
    classement = sorted(pts, key=lambda e: (-pts[e], -diff[e], -bp[e]))
    out = {}
    for eq, l in par.items():
        out[eq] = {"derniers": list(reversed(l[-N_STATS:])), "ligue": lg}
        if eq in pts:
            out[eq].update({"rang": classement.index(eq) + 1, "nb_equipes": len(classement),
                            "points": pts[eq], "joues": joues[eq]})
    return out


# ------------------------------------------------------------------ petites aides
def _forme(d):
    return "".join("V" if x["bp"] > x["bc"] else "N" if x["bp"] == x["bc"] else "D" for x in d[:N_FORME])


def _moy(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def _f(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def resume_equipe(st):
    """Chiffres utiles d'une équipe sur ses 10 derniers matchs (toutes compétitions présentes dans les données)."""
    d = (st or {}).get("derniers") or []
    if not d:
        return None
    n = len(d)
    return {
        "n": n,
        "forme": _forme(d),
        "pts5": sum(3 if x["bp"] > x["bc"] else 1 if x["bp"] == x["bc"] else 0 for x in d[:N_FORME]),
        "bp": _moy([x["bp"] for x in d]), "bc": _moy([x["bc"] for x in d]),
        "plus25": sum(1 for x in d if x["bp"] + x["bc"] > 2.5),
        "btts": sum(1 for x in d if x["bp"] > 0 and x["bc"] > 0),
        "marque": sum(1 for x in d if x["bp"] > 0),
        "clean": sum(1 for x in d if x["bc"] == 0),
        "sans_defaite": sum(1 for x in d if x["bp"] >= x["bc"]),
        "victoires": sum(1 for x in d if x["bp"] > x["bc"]),
        "tp": _moy([x["tp"] for x in d]), "tc": _moy([x["tc"] for x in d]),
        "n_coupes": (st or {}).get("n_coupes", 0),
        "dernier_coupe": next((f"{x['comp']} contre {x['adv']} ({x['bp']}-{x['bc']})" for x in d if x.get("comp")), None),
        "rang": (st or {}).get("rang"), "nb_equipes": (st or {}).get("nb_equipes"),
        "points": (st or {}).get("points"), "joues": (st or {}).get("joues"),
    }


def _mot_forme(r):
    p = r["pts5"]
    if p >= 12:
        return "en très grande forme"
    if p >= 9:
        return "en bonne forme"
    if p >= 6:
        return "en forme moyenne"
    if p >= 3:
        return "en petite forme"
    return "en grande difficulté"


def objectif(r, type_competition=None):
    """Objectif probable de la saison, d'après le classement (approximation)."""
    if type_competition == "coupe":
        return "aller le plus loin possible en coupe"
    if type_competition == "europe":
        return "se qualifier pour le tour suivant en coupe d'Europe"
    rang, nb = r.get("rang"), r.get("nb_equipes")
    if not rang or not nb or (r.get("joues") or 0) < 3:
        return None
    if nb >= 10 and rang > nb - 4:
        return "se sauver (zone de relégation proche)"
    if rang <= 2:
        return "jouer le titre"
    if rang <= 6:
        return "accrocher une place européenne"
    return "remonter au classement"


def _nom(e):
    return e


# ------------------------------------------------------------------ présentation
def presentation(m, stats):
    """
    Liste de phrases courtes : forme et objectif de chaque équipe, absents importants, joueur décisif.
    stats : {"dom": stats_equipe ou None, "ext": …}
    """
    lignes = []
    D, E = m["dom"], m["ext"]
    for cote, nom in (("dom", D), ("ext", E)):
        r = resume_equipe(stats.get(cote))
        if not r:
            if m.get("equipe_estimee") == nom:
                lignes.append(f"{nom} : club d'un niveau inférieur ou d'un championnat que le bot ne suit pas, "
                              "son niveau est estimé grossièrement.")
            continue
        tc = " toutes compétitions" if r.get("n_coupes") else ""
        t = f"{nom} est {_mot_forme(r)} ({' '.join(r['forme'])} sur les 5 derniers matchs{tc}, " \
            f"{_f(r['bp'])} but{'s' if r['bp'] >= 2 else ''} marqué{'s' if r['bp'] >= 2 else ''} et " \
            f"{_f(r['bc'])} encaissé{'s' if r['bc'] >= 2 else ''} en moyenne sur {r['n']} matchs)."
        if r.get("dernier_coupe"):
            t += f" Dernier match de coupe : {r['dernier_coupe']}."
        if r.get("rang"):
            t += f" {r['rang']}e du championnat avec {r['points']} points"
            ob = objectif(r)
            t += f" : objectif {ob}." if ob else "."
        ob_c = objectif(r, m.get("type_competition")) if m.get("type_competition") in ("coupe", "europe") else None
        if ob_c:
            t += f" Dans ce match, il faut {ob_c}."
        lignes.append(t)
    # absents
    ab = m.get("absents") or {}
    noms_ab = []
    for cote, nom in (("dom", D), ("ext", E)):
        for a in ab.get(cote) or []:
            etat_j = a.get("statut") or a.get("etat") or "absent"
            noms_ab.append(f"{a.get('joueur')} ({nom}, {etat_j})")
    ia = m.get("fiche_ia") or {}
    for x in ia.get("absents") or []:
        if isinstance(x, str) and not any(x.split(" (")[0] in y for y in noms_ab):
            noms_ab.append(x)
    if noms_ab:
        lignes.append("Absents importants : " + ", ".join(noms_ab[:6]) + ".")
    elif m.get("absences_maj") or ia:
        lignes.append("Pas d'absent important signalé pour l'instant.")
    # joueur décisif
    j = joueur_decisif(m)
    if j:
        lignes.append(j)
    if ia.get("enjeu"):
        lignes.append(str(ia["enjeu"])[:300])
    return lignes


def joueur_decisif(m):
    """Phrase sur le joueur le plus susceptible d'être décisif (but ou passe), parmi ceux qui devraient jouer."""
    absents = {a.get("joueur") for c in (m.get("absents") or {}).values() for a in c or []}
    cands = [b for b in (m.get("buteurs") or []) if b.get("joueur") not in absents]
    if cands:
        best = max(cands, key=lambda b: (b.get("part_buts") or 0) + 0.6 * (b.get("part_passes") or 0) + b.get("p", 0))
        txt = f"Joueur à suivre : {best['joueur']} ({best.get('equipe')}), {best.get('buts', 0)} but" \
              f"{'s' if best.get('buts', 0) > 1 else ''} et {best.get('passes', 0)} passe" \
              f"{'s' if best.get('passes', 0) > 1 else ''} décisive{'s' if best.get('passes', 0) > 1 else ''} cette saison"
        txt += ", titulaire annoncé." if best.get("titulaire") else "."
        autres = [b for b in cands if b is not best and b.get("cote") != best.get("cote")]
        if autres:
            o = max(autres, key=lambda b: b.get("p", 0))
            txt += f" En face : {o['joueur']} ({o.get('buts', 0)} buts)."
        return txt
    ia = m.get("fiche_ia") or {}
    if ia.get("joueur_decisif"):
        return f"Joueur à suivre : {str(ia['joueur_decisif'])[:200]}"
    return None


# ------------------------------------------------------------------ explication de chaque pari
def _pct(p):
    return f"{round(p * 100)} %"


def _pl(n, mot):
    return f"{n} {mot}{'s' if n > 1 else ''}"


def explication(x, m, stats, fin=True):
    """Texte court qui justifie un pari {cle, libelle, p} avec les chiffres des deux équipes."""
    D, E = m["dom"], m["ext"]
    rd, re_ = resume_equipe(stats.get("dom")), resume_equipe(stats.get("ext"))
    ba = m.get("buts_attendus_ajustes") or m.get("buts_attendus")
    cle = x["cle"]
    t = []

    def forme(nom, r):
        return f"{nom} {_mot_forme(r)} ({' '.join(r['forme'])})" if r else None

    def buts(nom, r):
        return f"{nom} marque {_f(r['bp'])} et encaisse {_f(r['bc'])} buts par match" if r else None

    if cle in ("v_dom", "v_ext", "dc_dom", "dc_ext", "nul", "dc_12"):
        fs = [s for s in (forme(D, rd), forme(E, re_)) if s]
        if fs:
            t.append(" ; ".join(fs) + ".")
        if rd and re_ and rd.get("rang") and re_.get("rang") and rd["nb_equipes"] == re_["nb_equipes"]:
            t.append(f"Au classement : {D} {rd['rang']}e, {E} {re_['rang']}e.")
        cible = rd if cle in ("v_dom", "dc_dom") else re_ if cle in ("v_ext", "dc_ext") else None
        nom = D if cle in ("v_dom", "dc_dom") else E
        if cible and cle.startswith("dc_") and cle != "dc_12":
            t.append(f"{nom} n'a pas perdu {cible['sans_defaite']} fois sur ses {cible['n']} derniers matchs.")
        elif cible:
            t.append(f"{nom} a gagné {cible['victoires']} de ses {cible['n']} derniers matchs.")
        if m.get("p_marche"):
            t.append("Les cotes du marché vont dans le même sens." if _meme_sens(cle, m) else
                     "Attention : les cotes du marché sont moins optimistes.")
    elif cle.startswith(("plus_", "moins_")):
        n = int(cle.split("_")[1])
        b = [s for s in (buts(D, rd), buts(E, re_)) if s]
        if b:
            t.append(" ; ".join(b) + ".")
        if n == 2 and rd and re_:
            t.append(f"Plus de 2,5 buts dans {rd['plus25']} des {rd['n']} derniers matchs de {D} "
                     f"et {re_['plus25']} des {re_['n']} de {E}.")
        if ba:
            t.append(f"Le bot attend {_f(ba[0] + ba[1], 2)} buts au total dans ce match.")
    elif cle.startswith("btts"):
        if rd and re_:
            t.append(f"Les deux équipes ont marqué dans {rd['btts']}/{rd['n']} matchs de {D} et {re_['btts']}/{re_['n']} de {E}.")
            t.append(f"{D} a marqué dans {rd['marque']}/{rd['n']} matchs, {E} dans {re_['marque']}/{re_['n']}.")
            t.append(f"Matchs sans encaisser : {D} {rd['clean']}, {E} {re_['clean']}.")
    elif cle.startswith(("dom_", "ext_")):
        nom, r, adv, ra = (D, rd, E, re_) if cle.startswith("dom_") else (E, re_, D, rd)
        if r:
            t.append(f"{nom} marque {_f(r['bp'])} buts par match et a marqué dans {r['marque']} de ses {r['n']} derniers matchs.")
        if ra:
            t.append(f"{adv} encaisse {_f(ra['bc'])} buts par match ({_pl(ra['clean'], 'match')} sans encaisser sur {ra['n']}).")
        if ba:
            t.append(f"Buts attendus pour {nom} : {_f(ba[0] if cle.startswith('dom_') else ba[1], 2)}.")
    elif cle.startswith("mt"):
        if ba:
            t.append(f"Le bot attend {_f(ba[0] + ba[1], 2)} buts dans le match, dont environ 45 % en 1re mi-temps.")
        b = [s for s in (buts(D, rd), buts(E, re_)) if s]
        if b:
            t.append(" ; ".join(b) + ".")
    elif cle.startswith("premier"):
        if ba:
            t.append(f"Buts attendus : {D} {_f(ba[0], 2)}, {E} {_f(ba[1], 2)} : l'équipe qui attaque le plus a plus de chances d'ouvrir le score.")
        fs = [s for s in (forme(D, rd), forme(E, re_)) if s]
        if fs:
            t.append(" ; ".join(fs) + ".")
    elif cle.startswith("tirs"):
        if rd and re_ and rd.get("tp") is not None and re_.get("tp") is not None:
            t.append(f"{D} tire {_f(rd['tp'])} fois et concède {_f(rd['tc'])} tirs par match ; "
                     f"{E} tire {_f(re_['tp'])} fois et en concède {_f(re_['tc'])}.")
        ta = m.get("tirs_attendus")
        if ta:
            t.append(f"Tirs attendus dans ce match : {_f(ta[0] + ta[1])} ({D} {_f(ta[0])}, {E} {_f(ta[1])}).")
    elif cle.startswith(("but|", "passe|", "decisif|")):
        nom_j = cle.split("|", 1)[1]
        b = next((b for b in m.get("buteurs") or [] if b.get("joueur") == nom_j), None)
        if b:
            t.append(f"{nom_j} : {b.get('buts', 0)} buts et {b.get('passes', 0)} passes décisives cette saison"
                     f" ({round((b.get('part_buts') or 0) * 100)} % des buts de son équipe).")
            if b.get("titulaire"):
                t.append("Il est dans la composition officielle.")
        adv = re_ if (b or {}).get("cote") == "dom" else rd
        if adv:
            t.append(f"L'adversaire encaisse {_f(adv['bc'])} buts par match.")
    elif cle.startswith("duel|"):
        t.append("Comparaison des buts attendus des deux meilleurs buteurs, selon leur part des buts de leur équipe.")
    if not t:
        t.append("Calcul du bot à partir des cotes, du modèle et de la forme des équipes.")
    if fin:
        t.append(f"Probabilité estimée : {_pct(x['p'])}, cote juste {1 / max(x['p'], 0.01):.2f}. Aucun pari n'est sûr.")
    return " ".join(t)


def _meme_sens(cle, m):
    pm, pf = m.get("p_marche"), m.get("p_finale")
    if not pm or not pf:
        return True
    i = {"v_dom": [0], "v_ext": [2], "nul": [1], "dc_dom": [0, 1], "dc_ext": [2, 1], "dc_12": [0, 2]}.get(cle, [0])
    return sum(pm[k] for k in i) >= sum(pf[k] for k in i) - 0.05
