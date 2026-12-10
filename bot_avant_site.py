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
import html
import json
import os
import time
import traceback
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import pandas as pd

import actu
import moteur

DOSSIER = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(DOSSIER, "data")
F_ETAT = os.path.join(DOSSIER, "etat.json")
F_CONFIG = os.path.join(DOSSIER, "config.json")

CONFIG_DEFAUT = {
    "ligues": ["F1"],
    "heure_publication": "11:00",
    "heure_bilan": "09:30",
    "maj_toutes_les_minutes": 60,
    "minutes_avant_match_ia": 60,
    "modele_ia": "claude-sonnet-5-5",
    "seuil_value": 0.05,
}
NOMS_LIGUES = {"F1": "Ligue 1", "F2": "Ligue 2", "E0": "Premier League", "E1": "Championship",
               "SP1": "Liga", "I1": "Serie A", "D1": "Bundesliga"}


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


def maj_complete(etat, cfg, forcer_entrainement=False):
    try:
        moteur.maj_donnees(DATA, cfg["ligues"])
    except Exception as ex:
        log("Téléchargement impossible :", ex)
    # 1. ré-entraînement si nouveaux résultats
    for lg in cfg["ligues"]:
        try:
            res = moteur.charger_resultats(DATA, lg)
        except Exception as ex:
            log("Pas de données pour", lg, ex); continue
        n = len(res)
        if forcer_entrainement or lg not in MODELES or etat["n_resultats"].get(lg) != n:
            t0 = time.time()
            debut = pd.Timestamp(datetime.now()) - pd.Timedelta(days=365 * 4)
            MODELES[lg] = moteur.entrainer(res[res.Date >= debut], pd.Timestamp(datetime.now()))
            etat["n_resultats"][lg] = n
            log(f"Modèle {lg} ré-entraîné sur {MODELES[lg]['n_matchs']} matchs ({time.time() - t0:.1f}s)")
        # 2. règlement des matchs terminés
        res_idx = {f"{lg}|{d.date()}|{h}|{a}": r for d, h, a, r in
                   zip(res.Date, res.HomeTeam, res.AwayTeam, res.FTR)}
        for k in list(etat["a_venir"].keys()):
            if k in res_idx:
                m = etat["a_venir"].pop(k)
                m["resultat"] = {"H": 0, "D": 1, "A": 2}[res_idx[k]]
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
        m["p_marche"] = moteur.proba_marche(r) or m.get("p_marche")
        m["cotes"] = moteur.meilleures_cotes(r) or m.get("cotes")
        etat["a_venir"][k] = m
    limite = str(datetime.now() - timedelta(days=10))[:16]
    for k in [k for k, m in etat["a_venir"].items() if m["coup_envoi"] < limite]:
        etat["a_venir"].pop(k)
    for m in etat["a_venir"].values():
        recalculer(m, etat)
    # 4. apprentissage des poids
    nouveaux, n, ll = moteur.apprendre_poids(etat["historique"], etat["poids"])
    if ll is not None and nouveaux != etat["poids"]:
        log(f"Nouveaux poids appris sur {n} matchs : {nouveaux}")
        etat["poids"] = nouveaux
    etat["derniere_maj"] = str(datetime.now())[:16]
    sauver_etat(etat)


def recalculer(m, etat):
    m["humains"] = [[v["issue"], v["confiance"]] for v in m.get("humains_detail", {}).values()]
    m["ia_delta"] = m["ia"]["ajustement"] if m.get("ia") else None
    m["presse"] = m["ia"].get("consensus") if m.get("ia") else None
    if m.get("p_modele") or m.get("p_marche"):
        m["p_finale"] = moteur.combiner(m.get("p_modele"), m.get("p_marche"),
                                        [tuple(x) for x in m["humains"]], m["ia_delta"], etat["poids"],
                                        m["presse"])
    else:
        m["p_finale"] = None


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
def publier_jour(etat, cfg, forcer=False):
    auj = str(datetime.now().date())
    maintenant = str(datetime.now())[:16]
    matchs = sorted([m for m in etat["a_venir"].values() if m["coup_envoi"][:10] == auj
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
