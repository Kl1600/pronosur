"""
Bot de pronostics @pronosuria_bot — mode analyse.

Tourne en continu :
  - toutes les heures : télécharge les nouveaux résultats/cotes, ré-entraîne le modèle
    s'il y a de nouveaux matchs joués, et ré-apprend les poids (modèle / marché / vos pronos / IA)
  - chaque jour à l'heure choisie : publie l'analyse des matchs du jour dans le canal
  - 1 h avant chaque match (si une clé IA est fournie) : l'IA vérifie compos et absences
  - chaque matin : publie le bilan des matchs de la veille
  - en permanence : répond à vos commandes en message privé (/prono, /matchs, /stats...)
"""
import glob
import html
import json
import math
import os
import time
import traceback
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import pandas as pd

import actu
import calendrier
import confrontations
import equipes
import fiche
import source_fdorg
import source_oddsapi
import joueurs
import meta
import modele_stats
import moteur
import paris
import threading

DOSSIER = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(DOSSIER, "data")
F_ETAT = os.path.join(DOSSIER, "etat.json")
F_CONFIG = os.path.join(DOSSIER, "config.json")

CONFIG_DEFAUT = {
    "ligues": ["F1"],
    "ligues_publiees": ["F1"],  # ligues dont l'analyse est publiée dans le canal Telegram
    "heure_publication": "11:00",
    "heure_bilan": "09:30",
    "maj_toutes_les_minutes": 60,
    "minutes_avant_match_ia": 60,
    "modele_ia": "claude-sonnet-5-5",
    "seuil_value": 0.05,
    # part maximale des cotes des bookmakers dans l'estimation finale (le reste : modèle, presse, IA, vos pronos)
    "poids_marche_max": 0.5,
}
# championnats affichés (calendrier + cotes football-data)
TOUTES_LIGUES = ["E0", "SP1", "I1", "D1", "F1", "T1", "P1", "N1", "B1"]
# 2es divisions : seulement pour connaître la force des équipes en coupe (matchs non affichés)
LIGUES_MODELE = ["E1", "SP2", "I2", "D2", "F2"]
NOMS_LIGUES = {"F1": "Ligue 1", "F2": "Ligue 2", "E0": "Premier League", "E1": "Championship",
               "E2": "League One", "E3": "League Two", "EC": "National League (Angleterre)",
               "SP1": "Liga", "SP2": "Liga 2", "I1": "Serie A", "I2": "Serie B",
               "D1": "Bundesliga", "D2": "2. Bundesliga", "N1": "Eredivisie (Pays-Bas)",
               "B1": "Pro League (Belgique)", "P1": "Liga Portugal", "T1": "Süper Lig (Turquie)",
               "G1": "Super League (Grèce)", "SC0": "Premiership (Écosse)", "SC1": "Championship (Écosse)",
               "SC2": "League One (Écosse)", "SC3": "League Two (Écosse)"}


def lire_txt(nom):
    p = os.path.join(DOSSIER, nom)
    if not os.path.exists(p):
        return ""
    with open(p, encoding="utf-8") as f:
        t = f.read().strip()
    return "" if "COLLE" in t else t


def log(*a):
    print(datetime.now().strftime("%d/%m %H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ état
def charger_etat():
    if os.path.exists(F_ETAT):
        with open(F_ETAT, encoding="utf-8") as f:
            return json.load(f)
    return {"ids": {}, "next_id": 1, "a_venir": {}, "historique": [], "admins": [], "membres": [],
            "poids": {"marche": 0.8, "humain": 0.15, "ia": 0.5, "presse": 0.05}, "offset": 0, "n_resultats": {},
            "publie": [], "maj_ia": [], "bilans": []}


def sauver_etat(e):
    tmp = F_ETAT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, F_ETAT)


def charger_config():
    if not os.path.exists(F_CONFIG):
        with open(F_CONFIG, "w", encoding="utf-8") as f:
            json.dump(CONFIG_DEFAUT, f, ensure_ascii=False, indent=2)
    with open(F_CONFIG, encoding="utf-8") as f:
        return {**CONFIG_DEFAUT, **json.load(f)}


# ------------------------------------------------------------------ Telegram
TOKEN = lire_txt("token.txt")
CANAL = lire_txt("canal.txt")


def tg(methode, params=None, timeout=40):
    url = f"https://api.telegram.org/bot{TOKEN}/{methode}"
    data = urllib.parse.urlencode(params).encode() if params else None
    try:
        with urllib.request.urlopen(url, data=data, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode())


def envoyer(chat, texte):
    for i in range(0, len(texte), 3800):
        r = tg("sendMessage", {"chat_id": chat, "text": texte[i:i + 3800], "parse_mode": "HTML",
                               "disable_web_page_preview": "true"})
        if not r.get("ok"):
            log("Erreur Telegram :", r.get("description"))


# ------------------------------------------------------------------ IA (optionnelle)
def recuperer_actu(m):
    try:
        a = actu.actu_match(m["dom"], m["ext"])
    except Exception as ex:
        log("Actu indisponible :", ex); return
    m["actu_brut"] = actu.texte_pour_ia(a)
    m["actu"] = {k: [{"titre": i["titre"], "source": i["source"], "date": f"{i['date']:%d/%m %Hh}"}
                     for i in v] for k, v in a.items()}


def analyse_ia(cfg, match, avant_match=False):
    cle = lire_txt("cle_ia.txt")
    if not cle:
        return None
    quand = "Les compositions officielles sont peut-être déjà sorties : cherche-les en priorité." if avant_match \
        else "Cherche les blessés, suspendus, compositions probables et l'enjeu du match."
    prompt = (
        f"Match de football : {match['dom']} (domicile) contre {match['ext']} ({match['ligue']}), "
        f"coup d'envoi {match['coup_envoi']}.\n"
        f"Probabilités actuelles (1/N/2) : {fmt_p(match['p_finale'])}. {quand}\n\n"
        f"Titres d'actualité récents trouvés sur de nombreux sites (presse sportive, sites de clubs, sites de pronostics) :\n"
        f"{match.get('actu_brut', '(aucun)')}\n\n"
        "Fais au plus 3 recherches web pour vérifier ou compléter (blessures, suspensions, compos, enjeu, "
        "pronostics publiés). Puis réponds UNIQUEMENT avec un objet JSON :\n"
        '{"resume": "2 phrases max en français sur les infos importantes, sans inventer", '
        '"ajustement": [d1, dN, d2], '
        '"consensus_pronostiqueurs": "1" ou "N" ou "2" ou null, "nb_pronostiqueurs": nombre}\n'
        "consensus_pronostiqueurs = l'issue la plus conseillée par les articles de pronostics trouvés "
        "(null si moins de 2 avis trouvés).\n"
        "ajustement = correction en points de pourcentage que ces infos justifient PAR RAPPORT aux "
        "probabilités actuelles (qui intègrent déjà les cotes du marché). Chaque valeur entre -8 et 8, "
        "somme = 0. Mets [0,0,0] si rien d'important ou si l'info est déjà connue de tous."
    )
    messages = [{"role": "user", "content": prompt}]
    texte = ""
    try:
        for _ in range(4):
            body = json.dumps({"model": cfg["modele_ia"], "max_tokens": 1500, "messages": messages,
                               "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]}).encode()
            req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
                "x-api-key": cle, "anthropic-version": "2023-06-01", "content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                rep = json.loads(r.read().decode())
            texte = "".join(b.get("text", "") for b in rep.get("content", []) if b.get("type") == "text")
            if rep.get("stop_reason") == "pause_turn":
                messages = messages[:1] + [{"role": "assistant", "content": rep["content"]}]
                continue
            break
        debut, fin = texte.rfind("{"), texte.rfind("}")
        while debut != -1:
            try:
                j = json.loads(texte[debut:fin + 1])
                break
            except Exception:
                debut = texte.rfind("{", 0, debut)
        else:
            return None
        adj = [max(-8.0, min(8.0, float(v))) for v in j.get("ajustement", [0, 0, 0])][:3]
        moy = sum(adj) / 3
        adj = [v - moy for v in adj]
        cons = str(j.get("consensus_pronostiqueurs") or "").upper().replace("X", "N")
        return {"resume": str(j.get("resume", ""))[:400], "ajustement": adj,
                "consensus": moteur.ISSUES.index(cons) if cons in moteur.ISSUES else None,
                "nb_pronostiqueurs": j.get("nb_pronostiqueurs")}
    except Exception as ex:
        log("IA indisponible :", ex)
        return None


# ------------------------------------------------------------------ calculs
def fmt_p(p):
    return " / ".join(f"{x * 100:.0f}%" for x in p)


def cle_match(r):
    return f"{r['Div']}|{pd.Timestamp(r['Date']).date()}|{r['HomeTeam']}|{r['AwayTeam']}"


MODELES = {}
TIRS = {}
STATS_MATCH = {}  # ligue -> {stat: moyennes par équipe} (tirs, tirs cadrés, corners, cartons : modele_stats.py)
ENTRAINEMENT_STATS = {"ts": 0}
DERNIER_MATCH = {}  # équipe -> (date du dernier match, championnat) : sert à retrouver les équipes en coupe
REGLAGES = {}  # réglages appris pour chaque type de pari (voir paris.py)
F_REGLAGES = os.path.join(DOSSIER, "reglages_paris.json")
# méta-modèle : comment combiner cotes, modèle et forme, appris tout seul sur les résultats (voir meta.py)
F_META = os.path.join(DOSSIER, "meta_modele.json")
META = {"modele": None, "fil": None}
FORMES = {}  # forme des équipes de chaque championnat, à aujourd'hui
STATS_EQ = {}  # championnat -> {équipe: derniers matchs, classement} (fiche de match)


def charger_meta():
    try:
        with open(F_META, encoding="utf-8") as f:
            META["modele"] = json.load(f)
    except Exception:
        META["modele"] = None


def lancer_meta(ligues, forcer=False):
    """Réapprend le méta-modèle en arrière-plan une fois par semaine (ou si forcé)."""
    if META["fil"] and META["fil"].is_alive():
        return
    mm = META["modele"]
    if mm and not forcer:
        try:
            if datetime.now() - datetime.strptime(mm["appris_le"], "%Y-%m-%d %H:%M") < timedelta(days=7):
                return
        except Exception:
            pass

    def travail():
        try:
            log("Apprentissage du méta-modèle (cotes + modèle + forme) sur les résultats passés…")
            s = meta.apprendre(DATA, ligues, F_META, journal=lambda *a: None)
            if s:
                META["modele"] = s
                META["a_appliquer"] = True
                t = s["test"]
                log(f"Méta-modèle appris sur {s['n']} matchs en {s['duree_s']} s. Test du {t['du']} au {t['au']} : "
                    f"appris {t['meta']['reussite']:.1%} (log-loss {t['meta']['logloss']:.4f}), "
                    f"cotes seules {t['cotes']['reussite']:.1%} ({t['cotes']['logloss']:.4f}). "
                    + ("Utilisé : il fait mieux que les cotes." if s["actif"] else "Pas utilisé : les cotes seules restent meilleures."))
        except Exception:
            log("Méta-modèle : apprentissage impossible", traceback.format_exc())

    META["fil"] = threading.Thread(target=travail, daemon=True)
    META["fil"].start()


charger_meta()
BUTS_SAISON = {}  # équipe -> buts marqués en championnat cette saison (sert à peser l'importance d'un joueur)


def maj_complete(etat, cfg, forcer_entrainement=False):
    if time.time() - ENTRAINEMENT_STATS["ts"] > 24 * 3600 and not ENTRAINEMENT_STATS.get("en_cours"):
        def _entrainer():
            ENTRAINEMENT_STATS["en_cours"] = True
            try:
                entrainer_stats()
            finally:
                ENTRAINEMENT_STATS["en_cours"] = False
        threading.Thread(target=_entrainer, daemon=True).start()  # en arrière-plan : ne bloque pas le bot
    extra = cfg.get("ligues_extra", ["USA", "BRA"])
    modele = cfg.get("ligues_modele", LIGUES_MODELE)
    espn = cfg.get("ligues_espn", list(moteur.LIGUES_ESPN))
    try:
        moteur.maj_donnees(DATA, list(cfg["ligues"]) + [x for x in modele if x not in cfg["ligues"]])
    except Exception as ex:
        log("Téléchargement impossible :", ex)
    try:
        moteur.maj_donnees_new(DATA, extra)
    except Exception as ex:
        log("Téléchargement impossible (autres championnats) :", ex)
    for code in espn:
        try:
            n = calendrier.historique(moteur.LIGUES_ESPN[code], os.path.join(DATA, f"ESPN_{code}.csv"))
            if code not in MODELES:
                log(f"Historique {code} (ESPN) : {n} matchs")
        except Exception as ex:
            log("Historique ESPN impossible pour", code, ex)
    # 1. ré-entraînement si nouveaux résultats
    recents = pd.Timestamp(datetime.now()) - pd.Timedelta(days=400)
    toutes = []
    for x in list(cfg["ligues"]) + list(modele) + list(extra) + list(espn):
        if x not in toutes:
            toutes.append(x)
    for lg in toutes:
        try:
            res = moteur.charger_resultats(DATA, lg)
        except Exception as ex:
            log("Pas de données pour", lg, ex); continue
        r_rec = res[res.Date >= recents]
        try:
            maj_buts_saison(lg, res)
        except Exception:
            pass
        for d, h, a in zip(r_rec.Date, r_rec.HomeTeam, r_rec.AwayTeam):
            for e in (h, a):
                if e not in DERNIER_MATCH or DERNIER_MATCH[e][0] <= d:
                    DERNIER_MATCH[e] = (d, lg)
        try:
            FORMES[lg] = meta.forme_actuelle(res)
        except Exception:
            pass
        try:
            STATS_EQ[lg] = fiche.stats_ligue(res, lg)
        except Exception:
            log("Fiche : statistiques impossibles pour", lg, traceback.format_exc().splitlines()[-1])
        n = len(res)
        if forcer_entrainement or lg not in MODELES or etat["n_resultats"].get(lg) != n:
            t0 = time.time()
            debut = pd.Timestamp(datetime.now()) - pd.Timedelta(days=365 * 4)
            try:
                MODELES[lg] = moteur.entrainer(res[res.Date >= debut], pd.Timestamp(datetime.now()))
            except Exception as ex:
                log("Entraînement impossible pour", lg, ex); continue
            etat["n_resultats"][lg] = n
            try:
                TIRS[lg] = moteur.stats_tirs(res, pd.Timestamp(datetime.now()))
            except Exception:
                TIRS[lg] = None
            try:
                STATS_MATCH[lg] = {st: modele_stats.moyennes(res, pd.Timestamp(datetime.now()), st)
                                   for st in modele_stats.STATS}
            except Exception:
                STATS_MATCH[lg] = {}
            log(f"Modèle {lg} ré-entraîné sur {MODELES[lg]['n_matchs']} matchs ({time.time() - t0:.1f}s)")
        # 2. règlement des matchs terminés
        res_idx = {f"{lg}|{d.date()}|{h}|{a}": (r, hg, ag, i) for d, h, a, r, hg, ag, i in
                   zip(res.Date, res.HomeTeam, res.AwayTeam, res.FTR, res.FTHG, res.FTAG, res.index)}
        # matchs déjà réglés par une source plus rapide (football-data.org, The Odds API) : on complète
        # leur détail (tirs, mi-temps) quand le fichier de football-data.co.uk arrive, pour noter tous les paris
        for h in etat["historique"]:
            if h["cle"] in res_idx and "tirs" not in (h.get("resultat_detail") or {}):
                ligne = res.loc[res_idx[h["cle"]][3]]
                det = h.setdefault("resultat_detail", {"score": h.get("score")})
                try:
                    if pd.notna(ligne.get("HTHG")) and pd.notna(ligne.get("HTAG")):
                        det["mt"] = [int(ligne["HTHG"]), int(ligne["HTAG"])]
                    if pd.notna(ligne.get("HS")) and pd.notna(ligne.get("AS")):
                        det["tirs"] = [int(ligne["HS"]), int(ligne["AS"])]
                    for nom_det, (ch, ca) in (("cadres", ("HST", "AST")), ("corners", ("HC", "AC")), ("cartons", ("HY", "AY"))):
                        if pd.notna(ligne.get(ch)) and pd.notna(ligne.get(ca)):
                            det[nom_det] = [int(ligne[ch]), int(ligne[ca])]
                    if "tirs" in det or "mt" in det:
                        noter_conseil(h)
                except Exception:
                    pass
        for k in list(etat["a_venir"].keys()):
            if k in res_idx:
                m = etat["a_venir"].pop(k)
                r, hg, ag, i = res_idx[k]
                m["resultat"] = {"H": 0, "D": 1, "A": 2}[r]
                try:
                    m["score"] = [int(hg), int(ag)]
                    ligne = res.loc[i]
                    det = {"score": m["score"]}
                    if pd.notna(ligne.get("HTHG")) and pd.notna(ligne.get("HTAG")):
                        det["mt"] = [int(ligne["HTHG"]), int(ligne["HTAG"])]
                    if pd.notna(ligne.get("HS")) and pd.notna(ligne.get("AS")):
                        det["tirs"] = [int(ligne["HS"]), int(ligne["AS"])]
                    for nom_det, (ch, ca) in (("cadres", ("HST", "AST")), ("corners", ("HC", "AC")), ("cartons", ("HY", "AY"))):
                        if pd.notna(ligne.get(ch)) and pd.notna(ligne.get(ca)):
                            det[nom_det] = [int(ligne[ch]), int(ligne[ca])]
                    m["resultat_detail"] = det
                except Exception:
                    pass
                noter_conseil(m)
                m["regle_le"] = str(datetime.now())
                etat["historique"].append(m)
    # 3. prochains matchs
    fx = moteur.charger_fixtures(DATA, cfg["ligues"])
    deja_joues = {h["cle"] for h in etat["historique"]}
    for _, r in fx.iterrows():
        k = cle_match(r)
        if k in deja_joues:
            continue
        if k not in etat["ids"]:
            etat["ids"][k] = etat["next_id"]; etat["next_id"] += 1
        m = etat["a_venir"].get(k, {"cle": k, "id": etat["ids"][k], "humains_detail": {}, "ia": None})
        m.update({"ligue": NOMS_LIGUES.get(r.Div, r.Div), "dom": r.HomeTeam, "ext": r.AwayTeam,
                  "coup_envoi": str(r.CoupEnvoi)[:16]})
        mod = MODELES.get(r.Div)
        pr = moteur.predire(mod, r.HomeTeam, r.AwayTeam) if mod else None
        m["p_modele"] = pr[0] if pr else None
        m["buts_attendus"] = [round(pr[1], 2), round(pr[2], 2)] if pr else None
        m["tirs_attendus"] = moteur.tirs_attendus(TIRS.get(r.Div), r.HomeTeam, r.AwayTeam)
        m["stats_attendues"] = stats_attendues(r.Div, r.HomeTeam, r.AwayTeam)
        m["p_marche"] = moteur.proba_marche(r) or m.get("p_marche")
        m["cotes"] = moteur.meilleures_cotes(r) or m.get("cotes")
        fo = FORMES.get(r.Div)
        if fo:
            maintenant = pd.Timestamp(datetime.now())
            m["forme"] = [[round(float(v), 3) for v in fo.avant(e, maintenant)] for e in (r.HomeTeam, r.AwayTeam)]
        etat["a_venir"][k] = m
    # 4. coupes, coupes d'Europe et autres championnats (calendrier ESPN)
    try:
        nettoyer_a_venir(etat, cfg)
        regler_coupes(etat)
        maj_coupes(etat, cfg)
    except Exception:
        log("Coupes : erreur", traceback.format_exc())
    try:
        maj_betclic(etat, cfg)
    except Exception:
        log("Cotes Betclic : erreur", traceback.format_exc())
    limite = str(datetime.now() - timedelta(days=10))[:16]
    for k in [k for k, m in etat["a_venir"].items() if m["coup_envoi"] < limite]:
        etat["a_venir"].pop(k)
    # 5. entraînement des paris conseillés (saisons passées + matchs suivis), une fois par semaine
    global REGLAGES
    try:
        reg = paris.entrainer(DATA, [x for x in toutes if x in TOUTES_LIGUES + LIGUES_MODELE],
                              moteur.charger_resultats, etat["historique"], F_REGLAGES, forcer=forcer_entrainement)
        if reg.get("_info", {}).get("date") != REGLAGES.get("_info", {}).get("date"):
            log("Paris conseillés : réglages appris sur", reg.get("_info", {}).get("matchs"), "matchs")
        REGLAGES = reg
    except Exception:
        log("Entraînement des paris impossible", traceback.format_exc())
    etat["calibration"] = {g: {"a": v["a"], "b": v["b"]} for g, v in REGLAGES.items()
                           if not g.startswith("_") and v.get("actif")}
    etat["test_conseils"] = REGLAGES.get("_test_conseils")
    etat["suivi_conseils"] = paris.suivi(etat["historique"])
    etat["suivi_surs"] = paris.suivi_surs(etat["historique"])
    etat["suivi_joueurs"] = paris.suivi_joueurs(etat["historique"])
    etat["suivi_audacieux"] = paris.suivi_audacieux(etat["historique"])
    etat["test_surs"] = REGLAGES.get("_test_surs")
    max_m = float(cfg.get("poids_marche_max", 0.5))
    etat["poids"]["marche"] = min(etat["poids"].get("marche", max_m), max_m)
    for m in etat["a_venir"].values():
        recalculer(m, etat)
    lancer_meta([x for x in toutes if x in TOUTES_LIGUES + LIGUES_MODELE], forcer=forcer_entrainement)
    mm = META["modele"]
    etat["meta"] = {k: mm[k] for k in ("actif", "test", "n", "appris_le", "noms", "W")} if mm else None
    # 6. apprentissage des poids
    nouveaux, n, ll = moteur.apprendre_poids(etat["historique"], etat["poids"], max_m)
    if ll is not None and nouveaux != etat["poids"]:
        log(f"Nouveaux poids appris sur {n} matchs : {nouveaux}")
        etat["poids"] = nouveaux
    for h in etat["historique"]:
        h.pop("explications", None)  # inutile une fois le match joué (et volumineux)
    etat["derniere_maj"] = str(datetime.now())[:16]
    sauver_etat(etat)


CALENDRIER = {"ts": 0, "matchs": []}


def slug_du_match(m):
    if m.get("slug"):
        return m["slug"]
    code = m["cle"].split("|")[0]
    return next((s for s, v in calendrier.COMPETITIONS.items() if v.get("type") == "ligue" and v.get("code") == code), None)


def maj_betclic(etat, cfg):
    """Cotes Betclic (The Odds API) des matchs des 48 h à venir ; elles servent aussi de cotes du marché
    quand le match n'en a pas d'autres (coupes, Europa…)."""
    if not source_oddsapi.disponible():
        return
    maintenant = datetime.now()
    proches = [m for m in etat["a_venir"].values()
               if maintenant.strftime("%Y-%m-%d %H:%M") < m["coup_envoi"] <= (maintenant + timedelta(hours=48)).strftime("%Y-%m-%d %H:%M")]
    actifs = sorted({s for s in (slug_du_match(m) for m in proches) if s in source_oddsapi.SPORTS})
    cotes = source_oddsapi.cotes_betclic(actifs, heures=float(cfg.get("oddsapi_heures", 48)))
    n = 0
    for m in proches:
        lst = cotes.get(slug_du_match(m)) or []
        noms_d = [m["dom"], (m.get("noms_espn") or [None])[0], (m.get("equipes_modele") or [None])[0]]
        noms_e = [m["ext"], (m.get("noms_espn") or [None, None])[1], (m.get("equipes_modele") or [None, None])[1]]
        x = next((x for x in lst if any(a and equipes.meme_equipe(a, x["dom"]) for a in noms_d)
                  and any(b and equipes.meme_equipe(b, x["ext"]) for b in noms_e)), None)
        if not x:
            continue
        m["cotes_betclic"] = {"1n2": x["1n2"], "buts": x["buts"], "maj": x.get("maj")}
        n += 1
        if x["1n2"] and not m.get("p_marche"):
            inv = [1 / c for c in x["1n2"]]
            m["p_marche"] = [v / sum(inv) for v in inv]
            m["cotes"] = x["1n2"]
            m["hors_modele"] = False
        recalculer(m, etat)
    etat["oddsapi"] = dict(source_oddsapi.ETAT)
    log(f"Cotes Betclic : {n} matchs sur {len(proches)} dans les 48 h (crédits restants : {source_oddsapi.ETAT.get('restant')})")


def stats_attendues(lg, dom, ext):
    """Tirs, tirs cadrés, corners et cartons attendus [domicile, extérieur] pour un match (modele_stats.py)."""
    out, ligue = {}, {}
    for st, moy in (STATS_MATCH.get(lg) or {}).items():
        v = modele_stats.attendus(moy, dom, ext)
        if v:
            out[st] = v
            ligue[st] = [round(moy["dom"], 2), round(moy["ext"], 2)]  # moyennes de la ligue, pour comparer
    if out:
        out["_ligue"] = ligue
    return out or None


def entrainer_stats():
    """Une fois par jour : ré-apprend la dispersion et la calibration des stats de match sur tout l'historique."""
    if time.time() - ENTRAINEMENT_STATS["ts"] < 24 * 3600:
        return
    ENTRAINEMENT_STATS["ts"] = time.time()
    fichiers = [f for f in glob.glob(os.path.join(DOSSIER, "data", "*_*.csv"))
                if not os.path.basename(f).startswith(("NEW_", "ESPN_"))]
    try:
        t0 = time.time()
        df = modele_stats.charger_csv(fichiers)
        df = df[df.Date >= df.Date.max() - pd.Timedelta(days=3 * 365)]  # 3 saisons suffisent
        modele_stats.entrainer(df, journal=lambda *a: log("Stats de match :", *a))
        log(f"Stats de match : entraînement fini ({time.time() - t0:.0f}s)")
    except Exception:
        log("Stats de match : entraînement impossible", traceback.format_exc().splitlines()[-1])


def cote_betclic(cle, m):
    """Cote Betclic d'un pari, s'il y en a une (1N2 et plus/moins de buts)."""
    cb = m.get("cotes_betclic") or {}
    c = cb.get("1n2")
    if c and cle in ("v_dom", "nul", "v_ext"):
        return c[("v_dom", "nul", "v_ext").index(cle)]
    if cle.startswith(("plus_", "moins_")):
        paire = (cb.get("buts") or {}).get(f"{cle.split('_')[1]}.5")
        if paire:
            return paire[0 if cle.startswith("plus_") else 1]
    return None


def maj_coupes(etat, cfg):
    """Ajoute les matchs du calendrier ESPN (championnats suivis, coupes, Europe, sélections)."""
    if time.time() - CALENDRIER["ts"] > 3 * 3600 or not CALENDRIER["matchs"]:
        CALENDRIER["matchs"] = calendrier.tous_les_matchs()
        CALENDRIER["ts"] = time.time()
        etat["sources_calendrier"] = dict(calendrier.etat_sources)
    ms = CALENDRIER["matchs"]
    idx = equipes.Index({e: lg for e, (d, lg) in DERNIER_MATCH.items() if lg in MODELES})
    deja_joues = {h["cle"] for h in etat["historique"]}
    # matchs déjà connus par football-data (avec cotes) : on ne les ajoute pas en double
    fd = {}
    for k, m in etat["a_venir"].items():
        if not k.startswith("ESPN:"):
            code, jour, dom, ext = k.split("|")
            fd[(code, dom, ext)] = jour
    ligues_fd = set(cfg["ligues"])
    # matchs ESPN pas encore commencés qui ont disparu du calendrier (reportés, annulés) : on les retire
    presents = {c["cle"] for c in ms}
    maintenant = datetime.now().strftime("%Y-%m-%d %H:%M")
    for k in [k for k, m in etat["a_venir"].items()
              if k.startswith("ESPN:") and k not in presents and m["coup_envoi"] > maintenant]:
        etat["a_venir"].pop(k)
    n_ajout = n_proba = 0
    for c in ms:
        k = c["cle"]
        a, b = idx.trouver(c["noms_dom"]), idx.trouver(c["noms_ext"])
        info = calendrier.COMPETITIONS[c["slug"]]
        garder = True
        if c["type"] == "ligue" and info.get("code") in ligues_fd and a and b:
            j = fd.get((info["code"], a[0], b[0]))
            if j and abs((datetime.fromisoformat(j) - datetime.fromisoformat(c["coup_envoi"][:10])).days) <= 2:
                garder = False  # déjà dans le calendrier football-data
                mfd = etat["a_venir"].get(f"{info['code']}|{j}|{a[0]}|{b[0]}")
                if mfd is not None:  # on garde le lien ESPN pour les compos et les buteurs
                    mfd.update({"espn_id": c.get("espn_id"), "slug": c["slug"], "noms_espn": [c["dom"], c["ext"]]})
        if c["type"] == "coupe":
            div = set(info.get("divisions", []))
            garder = bool((a and a[1] in div) or (b and b[1] in div))
        elif c["type"] == "europe":
            garder = bool(a or b)  # au moins un club d'un championnat suivi
        if not garder or k in deja_joues:
            ancien = etat["a_venir"].pop(k, None)
            continue
        if k not in etat["ids"]:
            etat["ids"][k] = etat["next_id"]; etat["next_id"] += 1
        m = etat["a_venir"].get(k, {"cle": k, "id": etat["ids"][k], "humains_detail": {}, "ia": None})
        m.update({"ligue": c["ligue"], "dom": c["dom"], "ext": c["ext"], "coup_envoi": c["coup_envoi"],
                  "slug": c["slug"], "neutre": c["neutre"], "type_competition": c["type"],
                  "espn_id": c.get("espn_id"), "noms_espn": [c["dom"], c["ext"]]})
        pr = None
        if a and b:
            pr = moteur.predire_inter(MODELES[a[1]], a[1], a[0], MODELES[b[1]], b[1], b[0], neutre=c["neutre"])
        elif a or b:
            # une seule équipe connue : l'autre est un club de division inférieure (coupe nationale)
            # ou d'un championnat non suivi (coupe d'Europe) ; on l'estime comme une équipe moyenne de ce niveau
            connu, cote = (a, "dom") if a else (b, "ext")
            if c["type"] == "coupe":
                niv = min(moteur.NIVEAU_LIGUE.get(d, -0.5) for d in info.get("divisions", [connu[1]])) - 0.3
            else:
                niv = -0.45
            pr = moteur.predire_inconnu(MODELES[connu[1]], connu[1], connu[0], cote, niv, neutre=c["neutre"])
            m["equipe_estimee"] = c["ext"] if a else c["dom"]
        m["p_modele"] = pr[0] if pr else None
        m["buts_attendus"] = [round(pr[1], 2), round(pr[2], 2)] if pr else None
        m["equipes_modele"] = [a[0] if a else None, b[0] if b else None]
        m["inter_ligues"] = bool(a and b and a[1] != b[1]) or bool(pr and not (a and b))
        m["tirs_attendus"] = moteur.tirs_attendus(TIRS.get(a[1]), a[0], b[0]) if (a and b and a[1] == b[1]) else None
        m["stats_attendues"] = stats_attendues(a[1], a[0], b[0]) if (a and b and a[1] == b[1]) else None
        if a and b and FORMES.get(a[1]) and FORMES.get(b[1]):
            maintenant = pd.Timestamp(datetime.now())
            m["forme"] = [[round(float(v), 3) for v in FORMES[e[1]].avant(e[0], maintenant)] for e in (a, b)]
        if c.get("cotes"):
            inv = [1 / x for x in c["cotes"]]
            m["p_marche"] = [x / sum(inv) for x in inv]
            m["cotes"] = c["cotes"]
        m["hors_modele"] = not (m.get("p_modele") or m.get("p_marche"))
        n_ajout += 1
        n_proba += 0 if m["hors_modele"] else 1
        etat["a_venir"][k] = m
    log(f"Calendrier ESPN : {n_ajout} matchs ajoutés (coupes, Europe, sélections, championnats), dont {n_proba} avec probabilités")


def nettoyer_a_venir(etat, cfg):
    """Retire les matchs des compétitions qui ne sont plus suivies."""
    permis = set(cfg["ligues"]) | {"ESPN:" + s for s in calendrier.COMPETITIONS}
    for k in [k for k in etat["a_venir"] if k.split("|")[0] not in permis]:
        etat["a_venir"].pop(k)


def regler_coupes(etat):
    """Règle les matchs ESPN terminés (résultat à la fin du temps réglementaire)."""
    fini = str(datetime.now() - timedelta(hours=2, minutes=30))[:16]
    a_regler = {}
    # championnats de football-data.co.uk : leurs résultats arrivent parfois plusieurs jours après le match ;
    # 3 h après le coup d'envoi on prend le résultat ailleurs (ESPN, football-data.org, The Odds API) pour que
    # l'historique soit à jour tout de suite ; tirs et mi-temps sont ajoutés quand le fichier arrive
    tard = str(datetime.now() - timedelta(hours=3))[:16]
    tard_payant = str(datetime.now() - timedelta(hours=36))[:16]  # Turquie, Belgique : The Odds API coûte des crédits
    slug_de = {v.get("code"): s for s, v in calendrier.COMPETITIONS.items() if v.get("type") == "ligue" and v.get("code")}
    trop_vieux = str(datetime.now() - timedelta(days=3, hours=12))[:16]  # au-delà, plus aucune source ne répond
    for k, m in etat["a_venir"].items():
        if m["coup_envoi"] < trop_vieux:
            continue
        if k.startswith("ESPN:") and m["coup_envoi"] < fini:
            a_regler.setdefault((m.get("slug") or k[5:].split("|")[0], m["coup_envoi"][:10]), []).append(k)
        elif not k.startswith("ESPN:") and slug_de.get(k.split("|")[0]) and m["coup_envoi"] < (
                tard if slug_de[k.split("|")[0]] in source_fdorg.CODES else tard_payant):
            a_regler.setdefault((slug_de[k.split("|")[0]], m["coup_envoi"][:10]), []).append(k)
    for (slug, jour), cles in a_regler.items():
        try:
            j = datetime.fromisoformat(jour)
            res = calendrier.resultats(slug, j - timedelta(days=1), j + timedelta(days=1))
        except Exception as ex:
            log("Résultats de coupe indisponibles :", slug, ex); continue
        for k in cles:
            m = etat["a_venir"][k]
            r = res.get((m["dom"], m["ext"]))
            if not r:  # noms différents selon la source (ESPN « Paris Saint-Germain », football-data.org « PSG »…)
                noms_d = [m["dom"]] + list((m.get("noms_espn") or [])[:1]) + [(m.get("equipes_modele") or [None])[0]]
                noms_e = [m["ext"]] + list((m.get("noms_espn") or [None, None])[1:2]) + [(m.get("equipes_modele") or [None, None])[1]]
                for (d, e), v in res.items():
                    if any(x and equipes.meme_equipe(x, d) for x in noms_d) and any(x and equipes.meme_equipe(x, e) for x in noms_e):
                        r = v
                        break
            if r:
                m = etat["a_venir"].pop(k)
                m["resultat"], m["score"] = r["resultat"], r["score"]
                noter_conseil(m)
                m["regle_le"] = str(datetime.now())
                etat["historique"].append(m)


def p_absences(m):
    """Probabilités 1/N/2 recalculées avec les buts attendus baissés par les absences (ou None)."""
    f, ba = m.get("facteurs_absences"), m.get("buts_attendus")
    if not f or not ba or (f[0] >= 0.995 and f[1] >= 0.995):
        return None
    lh, la = ba[0] * f[0], ba[1] * f[1]
    m["buts_attendus_ajustes"] = [round(lh, 2), round(la, 2)]
    return moteur._grille(lh, la, -0.08)


def recalculer(m, etat):
    m["humains"] = [[v["issue"], v["confiance"]] for v in m.get("humains_detail", {}).values()]
    m["ia_delta"] = m["ia"]["ajustement"] if m.get("ia") else None
    m["presse"] = m["ia"].get("consensus") if m.get("ia") else None
    m.pop("buts_attendus_ajustes", None)
    pa = None
    try:
        pa = p_absences(m)
    except Exception:
        log("Absences : calcul impossible", traceback.format_exc())
    p_mod = pa or m.get("p_modele")
    m["p_modele_ajuste"] = pa
    # Méta-modèle appris (s'il bat les cotes sur des matchs jamais vus) : il remplace le mélange fixe cotes / modèle.
    p_appris = None
    if m.get("p_marche") and m.get("forme"):
        try:
            p_appris = meta.predire(META["modele"], m["p_marche"], m.get("p_modele"), *m["forme"])
        except Exception:
            log("Méta-modèle : calcul impossible", traceback.format_exc())
    m["p_appris"] = p_appris
    if p_appris:
        # le méta-modèle s'appuie surtout sur les cotes : on le mélange avec notre modèle selon le même plafond
        pf = moteur.combiner(p_mod, p_appris, [tuple(x) for x in m["humains"]], m["ia_delta"], etat["poids"], m["presse"])
        # absences : le méta-modèle ne les connaît pas ; même décalage que la part du modèle (plus fort avec la compo officielle)
        if pa and m.get("p_modele"):
            k = 0.5 if m.get("compo_officielle") else 1 - etat["poids"].get("marche", 0.8)
            r = [pf[i] * (pa[i] / max(m["p_modele"][i], 1e-6)) ** k for i in range(3)]
            pf = [x / sum(r) for x in r]
        m["p_finale"] = [float(x) for x in pf]
    elif p_mod or m.get("p_marche"):
        pf = moteur.combiner(p_mod, m.get("p_marche"),
                             [tuple(x) for x in m["humains"]], m["ia_delta"], etat["poids"], m["presse"])
        # Compo officielle connue : les cotes ne l'intègrent peut-être pas encore, on décale aussi
        # l'estimation finale (à moitié, pour ne pas compter deux fois une absence déjà connue).
        if pa and m.get("p_modele") and m.get("compo_officielle"):
            r = [pf[i] * (pa[i] / max(m["p_modele"][i], 1e-6)) ** 0.5 for i in range(3)]
            pf = [x / sum(r) for x in r]
        m["p_finale"] = [float(x) for x in pf]
    else:
        m["p_finale"] = None
    try:
        m["conseil"] = paris.conseil(m, REGLAGES)
    except Exception:
        log("Conseil : calcul impossible", traceback.format_exc())
    try:
        m["paris_surs"] = paris.paris_surs(m, REGLAGES)
    except Exception:
        log("Paris sûrs : calcul impossible", traceback.format_exc())
    try:
        m["joueurs_cles"] = paris.joueurs_cles(m, REGLAGES)
    except Exception:
        log("Joueurs clés : calcul impossible", traceback.format_exc())
    try:
        st = stats_match(m, etat)
        m["presentation"] = fiche.presentation(m, st)
        for x in (m.get("paris_surs") or []) + (m.get("joueurs_cles") or []):
            x["explication"] = fiche.explication(x, m, st)
            x["cote_betclic"] = cote_betclic(x["cle"], m)
            if x["cote_betclic"]:
                x["explication"] += f" Cote Betclic : {x['cote_betclic']:.2f}."
        # paris audacieux : plus risqués, mais chacun appuyé sur un argument concret du match
        try:
            deja = {x["cle"] for x in (m.get("paris_surs") or []) + (m.get("joueurs_cles") or [])}
            resumes = {c: fiche.resume_equipe(st.get(c)) for c in ("dom", "ext")}
            m["paris_audacieux"] = paris.paris_audacieux(m, REGLAGES, resumes, deja)
            for x in m["paris_audacieux"]:
                x["cote_betclic"] = cote_betclic(x["cle"], m)
                if x["cote_betclic"]:
                    x["explication"] += f" Cote Betclic : {x['cote_betclic']:.2f}."
        except Exception:
            log("Paris audacieux : calcul impossible", traceback.format_exc())
        try:
            m["paris_stats"] = paris.paris_stats(m, REGLAGES)  # tirs, tirs cadrés, corners, cartons
        except Exception:
            log("Paris stats : calcul impossible", traceback.format_exc().splitlines()[-1])
        # explication de tous les paris calculés (le site l'affiche quand on clique sur un pari)
        m["explications"] = {}
        for x in paris.tous_les_paris(m, REGLAGES):
            t = fiche.explication(x, m, st, fin=False)
            c = cote_betclic(x["cle"], m)
            m["explications"][x["cle"]] = t + (f" Cote Betclic : {c:.2f}." if c else "")
    except Exception:
        log("Fiche de match : calcul impossible", traceback.format_exc())


HIST_EQ = {"n": -1, "par": {}}


def matchs_autres_competitions(etat):
    """{équipe football-data: [matchs de coupe / coupe d'Europe joués, format fiche]} tirés de l'historique du bot."""
    h = etat.get("historique") or []
    if HIST_EQ["n"] == len(h):
        return HIST_EQ["par"]
    par = {}
    for x in h:
        if not x["cle"].startswith("ESPN:") or not x.get("score") or None in x["score"]:
            continue
        noms = x.get("equipes_modele") or [None, None]
        try:
            d = pd.Timestamp(x["coup_envoi"][:10])
        except Exception:
            continue
        sd, se = int(x["score"][0]), int(x["score"][1])
        for i, (e, adv, bp, bc) in enumerate(((noms[0], x["ext"], sd, se), (noms[1], x["dom"], se, sd))):
            if e:
                par.setdefault(e, []).append({"date": d, "adv": adv, "dom": i == 0, "bp": bp, "bc": bc,
                                              "tp": None, "tc": None,
                                              "comp": x.get("ligue") if x.get("type_competition") in ("coupe", "europe") else None})
    HIST_EQ.update({"n": len(h), "par": par})
    return par


def stats_match(m, etat=None):
    """
    Statistiques des deux équipes (10 derniers matchs TOUTES compétitions, classement du championnat)
    pour la fiche du match : championnat (football-data) + coupes et coupes d'Europe suivies par le bot.
    """
    out = {}
    fd = equipes_fd(m)
    code = m["cle"].split("|")[0]
    autres = matchs_autres_competitions(etat) if etat else {}
    for i, cote in enumerate(("dom", "ext")):
        e = fd[i] if fd else None
        if not e:
            continue
        lg = code if code in STATS_EQ and e in STATS_EQ[code] else DERNIER_MATCH.get(e, (None, None))[1]
        base = STATS_EQ.get(lg, {}).get(e) if lg else None
        if not base and e not in autres:
            continue
        st = dict(base or {"ligue": lg})
        jours = {pd.Timestamp(x["date"]).date() for x in st.get("derniers") or []}
        tous = list(st.get("derniers") or []) + [x for x in autres.get(e, []) if x["date"].date() not in jours]
        st["derniers"] = sorted(tous, key=lambda x: pd.Timestamp(x["date"]), reverse=True)[:fiche.N_STATS]
        st["n_coupes"] = sum(1 for x in st["derniers"] if x.get("comp"))
        out[cote] = st
    return out


def detail_espn(m):
    """Complète le détail du match terminé avec la feuille ESPN : buteurs, passeurs, premier but, tirs, mi-temps."""
    if not (m.get("espn_id") and m.get("slug")):
        return
    try:
        f = confrontations.Feuilles(os.path.join(DATA, "cache_espn")).get(m["slug"], m["espn_id"], ttl=60)
    except Exception:
        f = None
    if not f or not f.get("fini"):
        return
    det = m.setdefault("resultat_detail", {"score": m.get("score")})
    det["joueurs"] = {}
    for j in f["joueurs"].values():
        if j.get("minutes"):
            d = det["joueurs"].setdefault(j["nom"], {"buts": 0, "passes": 0})
            d["buts"] += j["buts"]; d["passes"] += j["passes"]
    cote = {tid: e.get("cote") for tid, e in f["equipes"].items()}
    if f.get("premier") in cote:
        det["premier"] = "dom" if cote[f["premier"]] == "home" else "ext"
    elif m.get("score") and sum(m["score"]) == 0:
        det["premier"] = None
    t = {cote.get(tid): e.get("tirs") for tid, e in f["equipes"].items()}
    if "tirs" not in det and t.get("home") is not None and t.get("away") is not None:
        det["tirs"] = [t["home"], t["away"]]
    mt = {cote.get(tid): e.get("mt") for tid, e in f["equipes"].items()}
    if "mt" not in det and mt.get("home") is not None and mt.get("away") is not None:
        det["mt"] = [mt["home"], mt["away"]]


def noter_conseil(m):
    """À la fin du match : le pari conseillé et les paris à 65 % et plus sont-ils gagnés ?"""
    if m.get("score"):
        m.setdefault("resultat_detail", {"score": m["score"]})
        try:
            detail_espn(m)
        except Exception:
            log("Détail du match indisponible :", traceback.format_exc().splitlines()[-1])
        for x in (m.get("paris_surs") or []) + (m.get("joueurs_cles") or []) + (m.get("paris_audacieux") or []):
            if x.get("gagne") is None:
                try:
                    g = paris.gagne_detail(x["cle"], m["resultat_detail"])
                    x["gagne"] = None if g is None else bool(g)
                except Exception:
                    pass
    c, sc = m.get("conseil"), m.get("score")
    if c and sc and c.get("gagne") is None:
        try:
            g = paris.gagne(c["cle"], sc)
            c["gagne"] = None if g is None else bool(g)
        except Exception:
            pass


# ------------------------------------------------------------------ joueurs absents / buteurs
# Championnat ESPN où trouver les buteurs d'une équipe, selon son championnat football-data
SLUG_LEADERS = {info["code"]: s for s, info in calendrier.COMPETITIONS.items() if info.get("code")}
SLUG_LEADERS.update({"E1": "eng.2", "SP2": "esp.2", "I2": "ita.2", "D2": "ger.2", "F2": "fra.2"})
ABSENCES = {"ts": 0}


def maj_buts_saison(lg, res):
    now = datetime.now()
    if lg in ("USA", "BRA"):
        debut = datetime(now.year, 1, 1)
    else:
        debut = datetime(now.year if now.month >= 7 else now.year - 1, 7, 1)
    r = res[res.Date >= pd.Timestamp(debut)]
    for e, g in list(zip(r.HomeTeam, r.FTHG)) + list(zip(r.AwayTeam, r.FTAG)):
        BUTS_SAISON[e] = 0
    for e, g in list(zip(r.HomeTeam, r.FTHG)) + list(zip(r.AwayTeam, r.FTAG)):
        BUTS_SAISON[e] += int(g)


def _chercher(nom, dico):
    """Retrouve une équipe ESPN dans un dictionnaire dont les clés sont des noms ESPN."""
    if not dico:
        return None
    if nom in dico:
        return dico[nom]
    t = equipes.Index({k: k for k in dico}).trouver([nom])
    return dico[t[0]] if t else None


def equipes_fd(m):
    """Noms football-data des deux équipes (ou None)."""
    if m.get("equipes_modele"):
        return m["equipes_modele"]
    if not m["cle"].startswith("ESPN:"):
        return [m["dom"], m["ext"]]
    return [None, None]


def analyser_absences(m, maintenant):
    ke = datetime.fromisoformat(m["coup_envoi"])
    proche = ke - maintenant <= timedelta(minutes=100)
    noms_espn = m.get("noms_espn") or [m["dom"], m["ext"]]
    fd = equipes_fd(m)
    try:
        co = joueurs.compo(m["slug"], m["espn_id"], 300 if proche else 2 * 3600) if m.get("espn_id") else {}
    except Exception:
        co = {}
    facteurs, absents, buteurs = [1.0, 1.0], {}, []
    compo_ok = False
    ba = m.get("buts_attendus")
    for i, cote in enumerate(("dom", "ext")):
        e_fd, e_espn = fd[i], noms_espn[i]
        lg = DERNIER_MATCH.get(e_fd, (None, None))[1] if e_fd else None
        slug = SLUG_LEADERS.get(lg)
        if not slug or e_fd not in BUTS_SAISON:
            continue
        try:
            cles = _chercher(e_espn, joueurs.leaders_ligue(slug)) or {}
        except Exception:
            cles = {}
        if not cles and source_fdorg.disponible():
            # ESPN injoignable (serveur bloqué) : buteurs et passeurs de football-data.org
            try:
                ld = source_fdorg.leaders(slug)
                cles = ld.get(e_fd) or _chercher(e_espn, ld) or {}
            except Exception:
                cles = {}
        if not cles:
            continue
        compo_eq = _chercher(e_espn, co)
        compo_ok = compo_ok or bool(compo_eq)
        buts = BUTS_SAISON[e_fd]
        importants = [j for j, st in cles.items() if (st["buts"] + 0.5 * st["passes"]) / max(buts, 1) >= 0.08]
        articles = {}
        if not compo_eq and importants:
            try:
                articles = joueurs.presse(e_espn, importants)
            except Exception:
                articles = {}
        f, ab = joueurs.analyser_equipe(e_espn, cles, buts, compo_eq, articles)
        facteurs[i] = round(f, 3)
        if ab:
            absents[cote] = ab
        # buteurs probables : part des buts de l'équipe × buts attendus de l'équipe
        if ba:
            lam = ba[i] * f
            for j, st in cles.items():
                if (st["buts"] < 3 and st["passes"] < 3) or any(a["joueur"] == j for a in ab):
                    continue
                if compo_eq and j not in compo_eq["titulaires"]:
                    continue
                part = min(0.5, st["buts"] / max(buts, 1))
                part_p = min(0.4, st["passes"] / max(buts, 1))
                p = 1 - math.exp(-lam * part * 0.9)  # 0,9 : il ne joue pas toujours 90 minutes
                # part_buts / part_passes : le site s'en sert pour les passeurs, joueurs décisifs et duels
                buteurs.append({"joueur": j, "equipe": m[cote], "cote": cote, "buts": st["buts"], "passes": st["passes"],
                                "part_buts": round(part, 3), "part_passes": round(part_p, 3),
                                "p": round(p, 3), "titulaire": bool(compo_eq)})
    m["facteurs_absences"] = facteurs
    m["absents"] = absents
    m["compo_officielle"] = compo_ok
    m["buteurs"] = sorted(buteurs, key=lambda x: -x["p"])[:10]
    m["absences_maj"] = maintenant.strftime("%Y-%m-%d %H:%M")


def maj_absences(etat, forcer=False):
    """Toutes les 10 min : joueurs clés absents/incertains et buteurs probables des matchs des 26 h à venir."""
    if not forcer and time.time() - ABSENCES["ts"] < 600:
        return
    ABSENCES["ts"] = time.time()
    maintenant = datetime.now()
    cibles = []
    for m in etat["a_venir"].values():
        try:
            ke = datetime.fromisoformat(m["coup_envoi"])
        except Exception:
            continue
        if (m.get("espn_id") or source_fdorg.disponible()) and timedelta(minutes=-10) < ke - maintenant <= timedelta(hours=26):
            cibles.append(m)

    def une(m):
        try:
            analyser_absences(m, maintenant)
            return None
        except Exception:
            return traceback.format_exc()
    erreurs = [x for x in joueurs.en_parallele(une, cibles, 4) if x]
    for m in cibles:
        recalculer(m, etat)
    n_abs = sum(1 for m in cibles if m.get("absents"))
    log(f"Absences : {len(cibles)} matchs vérifiés, {n_abs} avec un joueur clé absent ou incertain"
        + (f" ({len(erreurs)} erreurs, ex. {erreurs[0].splitlines()[-1]})" if erreurs else ""))


# ------------------------------------------------------------------ confrontations des attaquants
CONF = {"res": {}, "ts": {}, "fil": None}


def lancer_confrontations(etat):
    """
    Lance en arrière-plan (pour ne pas bloquer le bot) l'analyse des confrontations des attaquants
    des matchs des 26 h à venir : toutes les 3 h, et toutes les 20 min dans les 100 min avant le match
    (pour prendre la compo officielle). Voir confrontations.py.
    """
    if CONF["fil"] and CONF["fil"].is_alive():
        return
    maintenant = datetime.now()
    cibles = []
    for k, m in etat["a_venir"].items():
        try:
            ke = datetime.fromisoformat(m["coup_envoi"])
        except Exception:
            continue
        if not (m.get("espn_id") and m.get("slug")) or not timedelta(minutes=-10) < ke - maintenant <= timedelta(hours=26):
            continue
        attente = 1200 if ke - maintenant <= timedelta(minutes=100) else 3 * 3600
        if time.time() - CONF["ts"].get(k, 0) >= attente:
            cibles.append((k, {x: m.get(x) for x in ("slug", "espn_id", "dom", "ext")}))
    if not cibles:
        return

    def travail():
        t0, n, err = time.time(), 0, None
        for k, m in sorted(cibles, key=lambda x: x[0]):
            CONF["ts"][k] = time.time()
            try:
                r = confrontations.analyser(m, os.path.join(DATA, "cache_espn"))
                if r:
                    CONF["res"][k] = r
                    n += 1
            except Exception:
                err = traceback.format_exc().splitlines()[-1]
        log(f"Confrontations des attaquants : {n}/{len(cibles)} matchs analysés ({time.time() - t0:.0f}s)"
            + (f", erreur : {err}" if err else ""))

    CONF["fil"] = threading.Thread(target=travail, daemon=True)
    CONF["fil"].start()


def appliquer_meta(etat):
    """Quand un nouvel apprentissage du méta-modèle vient de finir : on recalcule tous les matchs à venir."""
    if not META.get("a_appliquer"):
        return
    META["a_appliquer"] = False
    mm = META["modele"]
    etat["meta"] = {k: mm[k] for k in ("actif", "test", "n", "appris_le", "noms", "W")} if mm else None
    for m in etat["a_venir"].values():
        recalculer(m, etat)
    sauver_etat(etat)


def appliquer_confrontations(etat):
    for k, r in list(CONF["res"].items()):
        m = etat["a_venir"].get(k)
        if m is None:
            CONF["res"].pop(k, None)
        elif m.get("confrontations") is not r:
            m["confrontations"] = r


# ------------------------------------------------------------------ pronos saisis sur le site web
F_PRONOS_SITE = os.path.join(DOSSIER, "pronos_site.json")


def importer_pronos_site(etat):
    """Intègre les pronos saisis sur le site (serveur_site.py les écrit dans pronos_site.json)."""
    if not os.path.exists(F_PRONOS_SITE):
        return
    encours = F_PRONOS_SITE + ".traitement"
    try:
        os.replace(F_PRONOS_SITE, encours)
        with open(encours, encoding="utf-8") as f:
            demandes = json.load(f)
        os.remove(encours)
    except Exception:
        log("pronos_site.json illisible :", traceback.format_exc())
        return
    for d in demandes:
        m = next((x for x in etat["a_venir"].values() if x["id"] == d.get("id")), None)
        if not m:
            continue
        cle = "site:" + str(d.get("nom", "")).strip().lower()
        if d.get("action") == "annuler":
            m.get("humains_detail", {}).pop(cle, None)
        elif d.get("issue") in (0, 1, 2):
            m.setdefault("humains_detail", {})[cle] = {"issue": d["issue"], "nom": d.get("nom", ""),
                                                      "confiance": max(1, min(5, int(d.get("confiance", 3))))}
        try:
            recalculer(m, etat)
        except Exception:
            log("Erreur de calcul :", traceback.format_exc())
        log(f"Prono du site : {d.get('nom')} -> match #{d.get('id')} ({d.get('action')})")


def texte_match(m, cfg, titre=True):
    e = lambda s: html.escape(str(s), quote=False)
    t = []
    if titre:
        t.append(f"⚽ <b>{e(m['dom'])} – {e(m['ext'])}</b>  <i>({e(m['ligue'])}, {m['coup_envoi'][11:16]})</i>")
    if m.get("p_modele"):
        t.append(f"📊 Modèle : {fmt_p(m['p_modele'])}"
                 + (f"  (buts attendus {m['buts_attendus'][0]}–{m['buts_attendus'][1]})" if m.get("buts_attendus") else ""))
    if m.get("p_marche"):
        t.append(f"🏦 Marché : {fmt_p(m['p_marche'])}")
    for cote in ("dom", "ext"):
        ab = (m.get("absents") or {}).get(cote)
        if ab:
            t.append(f"🚑 {e(m[cote])} : " + ", ".join(f"{e(a['joueur'])} ({a['buts']} buts, {e(a['statut'])})" for a in ab))
    if m.get("buts_attendus_ajustes"):
        t.append(f"⚖️ Buts attendus avec les absences : {m['buts_attendus_ajustes'][0]}–{m['buts_attendus_ajustes'][1]}")
    bt = [b for b in (m.get("buteurs") or []) if b["p"] >= 0.35]
    if bt:
        t.append("🎯 Buteur probable : " + ", ".join(f"{e(b['joueur'])} {b['p'] * 100:.0f}%" for b in bt[:3]))
    co = m.get("confrontations") or {}
    for c in (co.get("attaquants") or [])[:6]:
        ve = c.get("vs_equipe") or {}
        if ve.get("n", 0) >= 2:
            t.append(f"🆚 {e(c['joueur'])} contre {e(m['ext' if c['cote'] == 'dom' else 'dom'])} : "
                     f"{ve['buts']} but(s), {ve['passes']} passe(s) en {ve['n']} matchs")
    if m.get("humains_detail"):
        av = ", ".join(f"{moteur.ISSUES[v['issue']]} ({v['confiance']}/5)" for v in m["humains_detail"].values())
        t.append(f"🧠 Vos pronos : {av}")
    a = m.get("actu") or {}
    titres = (a.get("dom") or [])[:2] + (a.get("ext") or [])[:2]
    if titres:
        t.append("📰 Actu : " + " | ".join(f"{e(i['titre'][:90])} <i>({e(i['source'])})</i>" for i in titres))
    if a.get("pronos"):
        t.append(f"🗞️ {len(a['pronos'])} article(s) de pronostics trouvés")
    if m.get("ia") and m["ia"].get("consensus") is not None:
        t.append(f"🗳️ Avis des pronostiqueurs : surtout <b>{moteur.ISSUES[m['ia']['consensus']]}</b>"
                 + (f" ({m['ia'].get('nb_pronostiqueurs')} avis)" if m["ia"].get("nb_pronostiqueurs") else ""))
    if m.get("ia") and m["ia"].get("resume"):
        t.append(f"🤖 IA : {e(m['ia']['resume'])}")
    if m.get("p_finale"):
        pf = m["p_finale"]
        t.append(f"➡️ <b>Estimation finale : {fmt_p(pf)}</b>")
        if m.get("cotes"):
            ev = [pf[i] * m["cotes"][i] - 1 for i in range(3)]
            i = max(range(3), key=lambda j: ev[j])
            if ev[i] > cfg["seuil_value"]:
                t.append(f"💡 Cote intéressante : {moteur.ISSUES[i]} à {m['cotes'][i]:.2f} "
                         f"(cote juste {1 / pf[i]:.2f}, écart {ev[i] * 100:+.0f}%)")
            else:
                t.append("💡 Pas d'écart notable avec les cotes")
    return "\n".join(t)


PIED = "\n\n<i>Probabilités, pas des certitudes. Aucun pari n'est sûr — jouez avec modération.</i>"


# ------------------------------------------------------------------ tâches planifiées
def code_ligue(m):
    """Code du championnat (F1, E0…) ; pour un match ESPN, celui de la compétition ou « ESPN:slug »."""
    c = m["cle"].split("|")[0]
    if c.startswith("ESPN:"):
        return calendrier.COMPETITIONS.get(c[5:], {}).get("code") or c
    return c


def publier_jour(etat, cfg, forcer=False):
    auj = str(datetime.now().date())
    maintenant = str(datetime.now())[:16]
    publiees = cfg.get("ligues_publiees") or ["F1"]
    matchs = sorted([m for m in etat["a_venir"].values() if m["coup_envoi"][:10] == auj
                     and code_ligue(m) in publiees
                     and m["coup_envoi"] > maintenant
                     and (forcer or m["cle"] not in etat["publie"]) and m.get("p_finale")],
                    key=lambda m: m["coup_envoi"])
    if not matchs:
        return 0
    for m in matchs:
        if not m.get("actu"):
            recuperer_actu(m)
        if not m.get("ia"):
            m["ia"] = analyse_ia(cfg, m)
            recalculer(m, etat)
    blocs = [texte_match(m, cfg) for m in matchs]
    envoyer(CANAL, f"📅 <b>Analyse du {datetime.now():%d/%m}</b>\n\n" + "\n\n".join(blocs) + PIED)
    for m in matchs:
        if m["cle"] not in etat["publie"]:
            etat["publie"].append(m["cle"])
    sauver_etat(etat)
    return len(matchs)


def maj_avant_match(etat, cfg):
    if not lire_txt("cle_ia.txt"):
        return
    now = datetime.now()
    for m in etat["a_venir"].values():
        try:
            ke = datetime.fromisoformat(m["coup_envoi"])
        except Exception:
            continue
        if m["cle"] in etat["publie"] and m["cle"] not in etat["maj_ia"] \
                and timedelta(0) < ke - now <= timedelta(minutes=cfg["minutes_avant_match_ia"]):
            etat["maj_ia"].append(m["cle"])
            avant = m["p_finale"]
            recuperer_actu(m)
            ia = analyse_ia(cfg, m, avant_match=True)
            if ia:
                m["ia"] = ia
                recalculer(m, etat)
                if max(abs(a - b) for a, b in zip(avant, m["p_finale"])) >= 0.03:
                    envoyer(CANAL, "🔄 <b>Mise à jour avant-match</b>\n" + texte_match(m, cfg) + PIED)
            sauver_etat(etat)


def bilan_veille(etat, cfg):
    deja = set(etat["bilans"])
    jour = [h for h in etat["historique"] if h["cle"] in etat["publie"] and h["cle"] not in deja]
    if not jour:
        return
    lignes = []
    for h in sorted(jour, key=lambda h: h["coup_envoi"]):
        r = h["resultat"]
        ok = "✅" if h.get("p_finale") and max(range(3), key=lambda i: h["p_finale"][i]) == r else "❌"
        lignes.append(f"{ok} {html.escape(h['dom'])} – {html.escape(h['ext'])} : {moteur.ISSUES[r]} "
                      f"(on donnait {h['p_finale'][r] * 100:.0f}% à ce résultat)")
    envoyer(CANAL, "📋 <b>Bilan des derniers matchs</b>\n" + "\n".join(lignes)
            + "\n\n" + texte_stats(etat, court=True))
    etat["bilans"].extend(h["cle"] for h in jour)
    sauver_etat(etat)


def texte_stats(etat, court=False):
    import numpy as np
    H = [h for h in etat["historique"] if h.get("p_finale")]
    if not H:
        return "Pas encore de match terminé suivi par le bot."
    def score(cle):
        hs = [h for h in H if h.get(cle)]
        if not hs:
            return None
        acc = np.mean([max(range(3), key=lambda i: h[cle][i]) == h["resultat"] for h in hs])
        ll = np.mean([-np.log(max(h[cle][h["resultat"]], 1e-6)) for h in hs])
        return len(hs), acc, ll
    t = [f"📈 <b>Suivi sur {len(H)} matchs</b>"]
    for cle, nom in [("p_finale", "Estimation finale"), ("p_modele", "Modèle seul"), ("p_marche", "Marché")]:
        s = score(cle)
        if s:
            t.append(f"{nom} : {s[1]:.0%} de bons résultats (log-loss {s[2]:.3f})")
    hum = [(v["issue"] == h["resultat"]) for h in H for v in h.get("humains_detail", {}).values()]
    if hum:
        t.append(f"Vos pronos : {np.mean(hum):.0%} de réussite sur {len(hum)}")
    pr = [h["presse"] == h["resultat"] for h in H if h.get("presse") is not None]
    if pr:
        t.append(f"Avis des pronostiqueurs (presse/sites) : {np.mean(pr):.0%} de réussite sur {len(pr)}")
    if not court:
        p = etat["poids"]
        t.append(f"\n⚖️ Poids appris : marché {p['marche']:.0%}, vos pronos {p['humain']:.0%}, "
                 f"pronostiqueurs {p.get('presse', 0.05):.0%}, IA {p['ia']:.2f}")
        t.append("<i>(log-loss : plus c'est bas, meilleures sont les probabilités)</i>")
    return "\n".join(t)


# ------------------------------------------------------------------ commandes privées
AIDE = (
    "🤖 <b>Commandes</b>\n"
    "/matchs — prochains matchs avec leur numéro\n"
    "/prono N° 1|N|2 [confiance 1-5] — ex : <code>/prono 12 1 4</code>\n"
    "/annuler N° — retire ton prono\n"
    "/mespronos — tes pronos en attente\n"
    "/match N° — détail d'un match\n"
    "/actu N° — toute l'actualité récente d'un match\n"
    "/sources — vérifie quels sites d'actu répondent\n"
    "/stats — performances (modèle, marché, vos pronos, pronostiqueurs)\n"
    "/maj — force la mise à jour des données\n"
    "/publier — publie maintenant l'analyse du jour\n"
    "/autoriser ID — (admin) autorise un proche à donner ses pronos\n"
    "/id — affiche ton identifiant"
)


def traiter_message(etat, cfg, msg):
    chat = msg["chat"]["id"]
    if msg["chat"].get("type") != "private":
        return
    uid = msg["from"]["id"]; nom = msg["from"].get("first_name", "")
    txt = (msg.get("text") or "").strip()
    parts = txt.split()
    cmd = parts[0].split("@")[0].lower() if parts else ""

    if cmd == "/start" and not etat["admins"]:
        etat["admins"].append(uid); sauver_etat(etat)
        return envoyer(chat, f"✅ {html.escape(nom)}, tu es l'administrateur du bot.\n\n" + AIDE)
    if cmd == "/id":
        return envoyer(chat, f"Ton identifiant : <code>{uid}</code>")
    autorise = uid in etat["admins"] or uid in etat["membres"]
    if not autorise:
        return envoyer(chat, f"Bot privé. Donne cet identifiant à l'administrateur : <code>{uid}</code>")

    if cmd in ("/start", "/aide", "/help"):
        return envoyer(chat, AIDE)
    if cmd == "/autoriser" and uid in etat["admins"] and len(parts) > 1 and parts[1].isdigit():
        etat["membres"].append(int(parts[1])); sauver_etat(etat)
        return envoyer(chat, "✅ Membre autorisé.")
    if cmd == "/matchs":
        ms = sorted(etat["a_venir"].values(), key=lambda m: m["coup_envoi"])[:30]
        if not ms:
            return envoyer(chat, "Aucun match à venir pour l'instant (les calendriers sont mis à jour en semaine).")
        lignes = [f"<b>#{m['id']}</b> {m['coup_envoi'][8:10]}/{m['coup_envoi'][5:7]} {m['coup_envoi'][11:16]} "
                  f"{html.escape(m['dom'])} – {html.escape(m['ext'])}"
                  + (f"  [{fmt_p(m['p_finale'])}]" if m.get("p_finale") else "") for m in ms]
        return envoyer(chat, "📆 <b>Prochains matchs</b> (1 / N / 2)\n" + "\n".join(lignes)
                       + "\n\nPour pronostiquer : <code>/prono N° 1|N|2 confiance</code>")
    if cmd in ("/match", "/prono", "/annuler"):
        if len(parts) < 2 or not parts[1].lstrip("#").isdigit():
            return envoyer(chat, "Indique le numéro du match (voir /matchs).")
        n = int(parts[1].lstrip("#"))
        m = next((x for x in etat["a_venir"].values() if x["id"] == n), None)
        if not m:
            return envoyer(chat, "Match introuvable ou déjà joué.")
        if cmd == "/match":
            return envoyer(chat, texte_match(m, cfg))
        if cmd == "/annuler":
            m.get("humains_detail", {}).pop(str(uid), None); recalculer(m, etat); sauver_etat(etat)
            return envoyer(chat, "Prono retiré.")
        try:
            if datetime.fromisoformat(m["coup_envoi"]) <= datetime.now():
                return envoyer(chat, "Trop tard, le match a commencé.")
        except Exception:
            pass
        if len(parts) < 3 or parts[2].upper().replace("X", "N") not in moteur.ISSUES:
            return envoyer(chat, "Format : <code>/prono 12 1 4</code> (issue 1, N ou 2, confiance 1 à 5)")
        issue = moteur.ISSUES.index(parts[2].upper().replace("X", "N"))
        conf = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 3
        conf = max(1, min(5, conf))
        m.setdefault("humains_detail", {})[str(uid)] = {"issue": issue, "confiance": conf, "nom": nom}
        recalculer(m, etat); sauver_etat(etat)
        return envoyer(chat, f"✅ Prono enregistré : {html.escape(m['dom'])} – {html.escape(m['ext'])} → "
                             f"<b>{moteur.ISSUES[issue]}</b> (confiance {conf}/5)\n\n" + texte_match(m, cfg, titre=False))
    if cmd == "/mespronos":
        ms = [m for m in etat["a_venir"].values() if str(uid) in m.get("humains_detail", {})]
        if not ms:
            return envoyer(chat, "Aucun prono en attente.")
        return envoyer(chat, "\n".join(
            f"#{m['id']} {html.escape(m['dom'])} – {html.escape(m['ext'])} → "
            f"{moteur.ISSUES[m['humains_detail'][str(uid)]['issue']]} ({m['humains_detail'][str(uid)]['confiance']}/5)"
            for m in ms))
    if cmd == "/actu" and len(parts) > 1 and parts[1].lstrip("#").isdigit():
        m = next((x for x in etat["a_venir"].values() if x["id"] == int(parts[1].lstrip("#"))), None)
        if not m:
            return envoyer(chat, "Match introuvable.")
        envoyer(chat, "⏳ Recherche de l'actualité…")
        recuperer_actu(m); sauver_etat(etat)
        a = m.get("actu") or {}
        lignes = []
        for k, nom in (("dom", m["dom"]), ("ext", m["ext"]), ("pronos", "Pronostics")):
            lignes.append(f"\n<b>{html.escape(nom)}</b>")
            lignes += [f"• {html.escape(i['titre'])} <i>({html.escape(i['source'])}, {i['date']})</i>"
                       for i in a.get(k, [])] or ["• rien de récent"]
        return envoyer(chat, "📰 <b>Actualité</b>" + "\n".join(lignes))
    if cmd == "/sources":
        actu.flux_directs(); actu.google_actu("Ligue 1")
        return envoyer(chat, "📡 <b>État des sources</b>\n" + "\n".join(
            f"{'✅' if v == 'ok' else '⚠️'} {html.escape(k)} : {html.escape(v)}" for k, v in actu.etat_flux.items()))
    if cmd == "/stats":
        return envoyer(chat, texte_stats(etat))
    if cmd == "/maj":
        envoyer(chat, "⏳ Mise à jour en cours…")
        maj_complete(etat, cfg)
        return envoyer(chat, f"✅ Données à jour ({len(etat['a_venir'])} matchs à venir).")
    if cmd == "/publier":
        n = publier_jour(etat, cfg, forcer=True)
        return envoyer(chat, f"✅ {n} match(s) publié(s)." if n else "Aucun match aujourd'hui.")
    return envoyer(chat, AIDE)


# ------------------------------------------------------------------ boucle principale
def main():
    if not TOKEN or not CANAL:
        raise SystemExit("token.txt ou canal.txt manquant.")
    cfg = charger_config()
    etat = charger_etat()
    log("Démarrage… première mise à jour des données")
    maj_complete(etat, cfg, forcer_entrainement=True)
    log(f"Prêt. {len(etat['a_venir'])} matchs à venir. Envoie /start au bot en privé.")
    derniere_maj = time.time()
    while True:
        try:
            cfg = charger_config()
            r = tg("getUpdates", {"offset": etat["offset"], "timeout": 25,
                                  "allowed_updates": json.dumps(["message"])}, timeout=35)
            for u in r.get("result", []):
                etat["offset"] = u["update_id"] + 1
                if "message" in u:
                    try:
                        traiter_message(etat, cfg, u["message"])
                    except Exception:
                        log("Erreur commande :", traceback.format_exc())
            importer_pronos_site(etat)
            try:
                maj_absences(etat)
            except Exception:
                log("Absences : erreur", traceback.format_exc())
            try:
                appliquer_meta(etat)
                appliquer_confrontations(etat)
                lancer_confrontations(etat)
            except Exception:
                log("Confrontations : erreur", traceback.format_exc())
            sauver_etat(etat)

            if time.time() - derniere_maj > cfg["maj_toutes_les_minutes"] * 60:
                maj_complete(etat, cfg); derniere_maj = time.time()
            now = datetime.now()
            if now.strftime("%H:%M") >= cfg["heure_bilan"]:
                bilan_veille(etat, cfg)
            if now.strftime("%H:%M") >= cfg["heure_publication"]:
                publier_jour(etat, cfg)
            maj_avant_match(etat, cfg)
        except KeyboardInterrupt:
            log("Arrêt."); break
        except Exception:
            log("Erreur :", traceback.format_exc()); time.sleep(30)


if __name__ == "__main__":
    main()
