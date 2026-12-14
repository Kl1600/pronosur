"""
Bot de gestion du canal Telegram @rlpronoofficiel (même bot que le bot prono, version simple).

Tu lui parles EN PRIVÉ (seuls les admins du canal sont acceptés), et lui publie dans le canal :
  - tout message envoyé au bot (texte, photo, vidéo, fichier…) -> aperçu + bouton « Publier »
  - /prono Match | Pari | Cote [| Confiance 1-5]        -> fiche prono mise en forme
  - /programmer [JJ/MM] HH:MM texte ou /prono …         -> publication à l'heure voulue
  - /gagne, /perdu, /rembourse N°                       -> ajoute le résultat sous le prono
  - /bilan [jours]                                      -> publie le taux de réussite
  - /modifier, /supprimer, /epingler N°                 -> gestion des messages du canal
  - suivi automatique : chaque /prono est retrouvé sur ESPN (gratuit, sans clé) ; quand le pari passe
    (ou ne passe pas), le bot l'écrit sous le prono et publie un message dans le canal (textes variés,
    modifiables dans messages_canal.json), puis le bilan de la soirée après le dernier prono.

Le token n'est JAMAIS écrit dans ce fichier : il est lu dans la variable d'environnement
TELEGRAM_TOKEN, sinon dans token.txt (le même fichier que l'ancien bot prono).
Aucune bibliothèque à installer : Python 3 suffit.
"""
import html
import json
import os
import random
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

try:
    import suivi_auto
except Exception:  # le bot marche aussi sans (pas de suivi automatique)
    suivi_auto = None

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ETAT = os.path.join(DOSSIER, "etat_canal.json")
CANAL_DEFAUT = "@rlpronoofficiel"
PIED = "\n\n<i>🔞 Aucun pari n'est sûr. Jouez avec modération.</i>"


def lire_txt(nom):
    p = os.path.join(DOSSIER, nom)
    if not os.path.exists(p):
        return ""
    with open(p, encoding="utf-8") as f:
        t = f.read().strip()
    return "" if "COLLE" in t else t


def log(*a):
    print(datetime.now().strftime("%d/%m %H:%M:%S"), *a, flush=True)


TOKEN = os.environ.get("TELEGRAM_TOKEN") or lire_txt("token.txt")
# canal.txt de l'ancien bot vise un autre canal : on ne le lit pas ici
CANAL = os.environ.get("TELEGRAM_CANAL") or lire_txt("canal_public.txt") or CANAL_DEFAUT


# ------------------------------------------------------------------ état
def charger_etat():
    e = {}
    if os.path.exists(F_ETAT):
        with open(F_ETAT, encoding="utf-8") as f:
            e = json.load(f)
    for k, v in {"offset": 0, "admins": [], "brouillons": {}, "publies": {}, "programmes": [],
                 "n": 1, "auto": True, "derniers_msgs": {}}.items():
        e.setdefault(k, v)
    return e


def sauver_etat(e):
    tmp = F_ETAT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)
    os.replace(tmp, F_ETAT)


# ------------------------------------------------------------------ Telegram
def tg(methode, params=None, timeout=40):
    url = f"https://api.telegram.org/bot{TOKEN}/{methode}"
    data = urllib.parse.urlencode(params).encode() if params is not None else None
    try:
        with urllib.request.urlopen(url, data=data, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"ok": False, "description": f"HTTP {e.code}"}
    except Exception as e:
        return {"ok": False, "description": str(e)}


def envoyer(chat, texte, boutons=None):
    p = {"chat_id": chat, "text": texte, "parse_mode": "HTML", "disable_web_page_preview": "true"}
    if boutons:
        p["reply_markup"] = json.dumps({"inline_keyboard": boutons})
    r = tg("sendMessage", p)
    if not r.get("ok") and "parse" in (r.get("description") or "").lower():
        p.pop("parse_mode")  # HTML mal formé : on envoie en texte brut
        r = tg("sendMessage", p)
    if not r.get("ok"):
        log("Erreur Telegram :", r.get("description"))
    return r


def e(s):
    return html.escape(str(s), quote=False)


# ------------------------------------------------------------------ droits
_cache_admin = {}


def est_admin(etat, uid):
    """Admin du bot = admin (ou créateur) du canal, ou ajouté à la main dans etat_canal.json."""
    if uid in etat["admins"]:
        return True
    ok, quand = _cache_admin.get(uid, (False, 0))
    if time.time() - quand > 600:
        r = tg("getChatMember", {"chat_id": CANAL, "user_id": uid})
        ok = r.get("ok") and r["result"].get("status") in ("creator", "administrator")
        _cache_admin[uid] = (ok, time.time())
    return ok


def verifier_droits():
    moi = tg("getMe")
    if not moi.get("ok"):
        if "error_code" not in moi:
            return False, "❌ Impossible de joindre Telegram (internet ?) : " + e(moi.get("description"))
        return False, "❌ Token refusé par Telegram : " + e(moi.get("description"))
    r = tg("getChatMember", {"chat_id": CANAL, "user_id": moi["result"]["id"]})
    if not r.get("ok"):
        return False, (f"❌ Le bot ne voit pas le canal {e(CANAL)} ({e(r.get('description'))}).\n"
                       "Ajoute-le comme administrateur du canal.")
    m = r["result"]
    if m.get("status") != "administrator":
        return False, f"❌ Le bot n'est pas administrateur de {e(CANAL)}."
    droits = [("can_post_messages", "publier"), ("can_edit_messages", "modifier"),
              ("can_delete_messages", "supprimer")]
    lignes = [f"{'✅' if m.get(k) else '❌'} {nom}" for k, nom in droits]
    tout = all(m.get(k) for k, _ in droits)
    return tout, f"🤖 @{e(moi['result'].get('username'))} dans {e(CANAL)} :\n" + "\n".join(lignes)


# ------------------------------------------------------------------ pronos
ETOILES = lambda n: "⭐" * n + "☆" * (5 - n)


def lire_prono(texte):
    """« PSG - OM | Victoire PSG | 1.85 | 4 » -> dict, ou message d'erreur (str)."""
    morceaux = [x.strip() for x in texte.split("|")]
    if len(morceaux) < 3 or not morceaux[0] or not morceaux[1]:
        return ("Format : <code>/prono PSG - OM | Victoire PSG | 1.85 | 4</code>\n"
                "(match | pari | cote | confiance 1 à 5, facultative)")
    try:
        cote = float(morceaux[2].replace(",", "."))
        assert cote > 1
    except Exception:
        return "La cote doit être un nombre supérieur à 1 (ex : 1.85)."
    conf = None
    if len(morceaux) > 3 and morceaux[3].isdigit():
        conf = max(1, min(5, int(morceaux[3])))
    return {"match": morceaux[0], "pari": morceaux[1], "cote": cote, "confiance": conf}


def texte_prono(p):
    t = [f"⚽ <b>{e(p['match'])}</b>", f"🎯 Pari : <b>{e(p['pari'])}</b>", f"💰 Cote : <b>{p['cote']:.2f}</b>"]
    if p.get("confiance"):
        t.append(f"📊 Confiance : {ETOILES(p['confiance'])}")
    return "\n".join(t) + PIED


RESULTATS = {"/gagne": ("gagne", "✅ <b>GAGNÉ</b>"), "/perdu": ("perdu", "❌ <b>PERDU</b>"),
             "/rembourse": ("rembourse", "↩️ <b>REMBOURSÉ</b>")}


def texte_bilan(etat, jours=None):
    depuis = (datetime.now() - timedelta(days=jours)).isoformat() if jours else ""
    ps = [p for p in etat["publies"].values()
          if p.get("prono") and p.get("resultat") and p["date"] >= depuis]
    if not ps:
        return None
    g = [p for p in ps if p["resultat"] == "gagne"]
    pe = [p for p in ps if p["resultat"] == "perdu"]
    r = [p for p in ps if p["resultat"] == "rembourse"]
    joues = len(g) + len(pe)
    unites = sum(p["prono"]["cote"] - 1 for p in g) - len(pe)
    periode = f"sur {jours} jours" if jours else "depuis le début"
    t = [f"📋 <b>Bilan {periode}</b>",
         f"✅ {len(g)} gagné(s)   ❌ {len(pe)} perdu(s)" + (f"   ↩️ {len(r)} remboursé(s)" if r else "")]
    if joues:
        t.append(f"🎯 Réussite : <b>{len(g) / joues:.0%}</b>")
        mise = joues + len(r)
        t.append(f"💰 Bilan (mise de 1 par prono) : <b>{unites:+.2f} u</b>  (ROI {unites / mise:+.0%})")
    return "\n".join(t) + PIED


# ------------------------------------------------------------------ suivi automatique des pronos
# Textes des annonces : tirés au hasard (jamais deux fois le même de suite). Pour les changer, crée
# messages_canal.json à côté de ce fichier avec les mêmes clés. {match}, {pari}, {cote} sont remplacés.
MESSAGES = {
    "gagne_suite": [
        "💥 <b>BOOM !</b> {pari} ✅\nUn de bon pour le moment, on continue la soirée pour les suivants 🔥",
        "✅ <b>VALIDÉ !</b> {pari} sur {match}, c'est dans la poche 💰\nOn enchaîne, la soirée n'est pas finie 👀",
        "🚀 <b>Et de un !</b> {pari} passe (cote {cote}) ✅\nOn reste concentrés pour la suite 🎯",
        "🔥 <b>ÇA PASSE !</b> {match} : {pari} ✅\nOn garde le rythme pour les prochains 💪",
        "💸 <b>Encaissé !</b> {pari} à {cote} ✅\nOn attend les autres matchs de la soirée ⏳",
        "🎯 <b>Dans le mille !</b> {pari} ✅\nBelle entrée en matière, la suite arrive 👇",
    ],
    "gagne_fin": [
        "💥 <b>BOOM !</b> {pari} ✅\nOn termine la soirée sur une bonne note 🙌",
        "✅ <b>VALIDÉ !</b> {pari} sur {match} 💰\nDernier prono de la soirée dans la poche, à demain 👋",
        "🏁 <b>Et ça finit bien !</b> {pari} passe (cote {cote}) ✅",
        "🔥 <b>Le dernier passe !</b> {match} : {pari} ✅\nMerci à tous d'avoir suivi la soirée 🙏",
    ],
    "perdu_suite": [
        "😤 Malheureusement celui-ci n'est pas passé ({match} : {pari}) ❌\nMais c'est pas fini, on reste concentrés pour les suivants 👊",
        "❌ Raté pour {pari} sur {match}.\nÇa fait partie du jeu, la soirée continue 💪",
        "😬 Pas cette fois pour {pari} ❌\nOn ne lâche rien, d'autres matchs arrivent 👇",
        "🙃 {match} ne nous sourit pas ({pari}) ❌\nOn reste calmes et on regarde la suite ⏳",
    ],
    "perdu_fin": [
        "❌ Malheureusement {pari} ne passe pas ({match}).\nC'était le dernier de la soirée, on revient demain avec de nouvelles analyses 🧠",
        "😤 Raté pour le dernier prono ({pari}) ❌\nOn analyse et on revient plus préparés 📊",
        "🙃 Pas de chance sur {match} ({pari}) ❌\nFin de soirée, merci à tous d'avoir suivi 🙏",
    ],
    "rembourse": ["↩️ {match} : {pari} est remboursé (match annulé ou joueur absent)."],
}


def textes(cle):
    perso = os.path.join(DOSSIER, "messages_canal.json")
    if os.path.exists(perso):
        try:
            with open(perso, encoding="utf-8") as f:
                t = json.load(f).get(cle)
            if t:
                return t
        except Exception:
            log("messages_canal.json illisible : textes par défaut utilisés.")
    return MESSAGES[cle]


def choisir(etat, cle, **v):
    lst = textes(cle)
    dernier = etat["derniers_msgs"].get(cle)
    choix = [i for i in range(len(lst)) if i != dernier] or [0]
    i = random.choice(choix)
    etat["derniers_msgs"][cle] = i
    return lst[i].format(**{k: e(x) for k, x in v.items()})


def preparer_suivi(p):
    """Cherche le match du prono sur ESPN et traduit le pari. Renvoie (suivi ou None, texte pour l'admin)."""
    if not suivi_auto:
        return None, ""
    try:
        m = suivi_auto.trouver_match(p["match"])
    except Exception as ex:
        return None, f"\n\n🔎 Suivi auto indisponible ({e(ex)}) : résultat à mettre avec /gagne ou /perdu."
    if not m:
        return None, ("\n\n🔎 <b>Match introuvable</b> sur ESPN (écris-le comme « PSG - OM »). "
                      "Résultat à mettre à la main avec /gagne ou /perdu.")
    conds = suivi_auto.comprendre_pari(p["pari"], m)
    titre = f"{e(m['dom'])} – {e(m['ext'])} ({m['coup_envoi'][8:10]}/{m['coup_envoi'][5:7]} à {m['coup_envoi'][11:16]})"
    if not conds:
        return None, (f"\n\n🔎 Match trouvé : {titre}, mais <b>pari pas compris</b>. "
                      "Écris-le par exemple « Victoire PSG », « Plus de 2,5 buts », « Mbappé buteur », "
                      "« PSG ou nul », « Les deux équipes marquent ». Sinon : /gagne ou /perdu à la main.")
    compris = " ET ".join(suivi_auto.decrire(c, m) for c in conds)
    return ({**m, "conditions": conds, "compris": compris},
            f"\n\n🔎 <b>Suivi auto</b> : {titre}\nPari compris : <b>{e(compris)}</b>\n"
            "Je vérifierai le résultat tout seul et l'annoncerai dans le canal.")


def soiree(info):
    """Jour de la « soirée » d'un prono : un match à 1 h du matin compte pour la veille."""
    quand = (info.get("suivi") or {}).get("coup_envoi") or info["date"].replace("T", " ")
    return (datetime.fromisoformat(quand[:16]) - timedelta(hours=6)).date().isoformat()


def avertir_admins(etat, texte):
    for a in etat["admins"]:
        envoyer(a, texte)


def marquer_resultat(etat, mid, res, annoncer=True):
    """Ajoute le résultat sous le prono, puis (si l'annonce est active) un message dans le canal."""
    info = etat["publies"].get(str(mid))
    if not info or not info.get("prono"):
        return "Ce N° n'est pas un prono publié avec /prono (voir /derniers)."
    ligne = {"gagne": RESULTATS["/gagne"][1], "perdu": RESULTATS["/perdu"][1], "rembourse": RESULTATS["/rembourse"][1]}[res]
    corps = info["texte"].replace(PIED, "")
    r = tg("editMessageText", {"chat_id": CANAL, "message_id": mid, "text": f"{corps}\n\n{ligne}{PIED}",
                               "parse_mode": "HTML", "disable_web_page_preview": "true"})
    if not r.get("ok") and "not modified" not in (r.get("description") or ""):
        return f"⚠️ {e(r.get('description'))}"
    deja = info.get("resultat") is not None
    info["resultat"] = res
    sauver_etat(etat)
    if annoncer and etat.get("auto", True) and not deja:
        annoncer_resultat(etat, mid, info)
    return None


def annoncer_resultat(etat, mid, info):
    p = info["prono"]
    v = {"match": p["match"], "pari": p["pari"], "cote": f"{p['cote']:.2f}"}
    jour = soiree(info)
    du_soir = [x for x in etat["publies"].values() if x.get("prono") and soiree(x) == jour]
    reste = [x for x in du_soir if x.get("resultat") is None]
    res = info["resultat"]
    cle = "rembourse" if res == "rembourse" else f"{res}_{'suite' if reste else 'fin'}"
    tg("sendMessage", {"chat_id": CANAL, "text": choisir(etat, cle, **v), "parse_mode": "HTML",
                       "reply_to_message_id": mid, "allow_sending_without_reply": "true"})
    regles = [x for x in du_soir if x.get("resultat") in ("gagne", "perdu")]
    if not reste and len(regles) >= 2:
        g = [x for x in regles if x["resultat"] == "gagne"]
        unites = sum(x["prono"]["cote"] - 1 for x in g) - (len(regles) - len(g))
        tg("sendMessage", {"chat_id": CANAL, "parse_mode": "HTML", "text":
                           f"📊 <b>Bilan de la soirée</b> : {len(g)}/{len(regles)} ✅  "
                           f"({unites:+.2f} u avec une mise de 1 par prono)" + PIED})
    sauver_etat(etat)


VERIF = {"t": 0}


def verifier_suivis(etat, intervalle=90):
    """Regarde les matchs en cours des pronos suivis ; annonce dès que le pari est gagné ou perdu."""
    if not suivi_auto or time.time() - VERIF["t"] < intervalle:
        return
    VERIF["t"] = time.time()
    maintenant = datetime.now()
    for mid, info in list(etat["publies"].items()):
        s = info.get("suivi")
        if not s or info.get("resultat") is not None or s.get("abandon"):
            continue
        ke = datetime.fromisoformat(s["coup_envoi"])
        if maintenant < ke:
            continue
        if maintenant > ke + timedelta(hours=12):
            s["abandon"] = True; sauver_etat(etat)
            avertir_admins(etat, f"⚠️ Prono N° {mid} ({e(info['prono']['match'])}) : pas de résultat trouvé "
                                 "12 h après le match. Mets-le à la main : /gagne, /perdu ou /rembourse " + mid)
            continue
        try:
            m = suivi_auto.lire_match(s["slug"], s["id"])
        except Exception as ex:
            log("Suivi : lecture du match impossible", mid, ex)
            continue
        if m["annule"]:
            s["abandon"] = True; sauver_etat(etat)
            avertir_admins(etat, f"⚠️ {e(info['prono']['match'])} : match {e(m['detail'])} (reporté ou annulé ?). "
                                 f"Prono N° {mid} : à régler à la main (/rembourse {mid}).")
            continue
        verdict = suivi_auto.evaluer(s["conditions"], m)
        if verdict is None:
            if m["fini"] and not s.get("alerte"):
                s["alerte"] = True; sauver_etat(etat)
                avertir_admins(etat, f"🤔 Prono N° {mid} ({e(info['prono']['pari'])}) : match fini "
                                     f"({m['score'][0]}-{m['score'][1]}) mais je ne peux pas trancher "
                                     f"(joueur introuvable sur la feuille de match ?). /gagne, /perdu ou /rembourse {mid}")
            continue
        s["score"] = m["score"]
        err = marquer_resultat(etat, int(mid), "gagne" if verdict else "perdu")
        log(f"Suivi : prono N° {mid} {'gagné' if verdict else 'perdu'} ({m['score'][0]}-{m['score'][1]}, {m['detail']})"
            + (f" — {err}" if err else ""))
        avertir_admins(etat, f"{'✅' if verdict else '❌'} Prono N° {mid} ({e(info['prono']['match'])}, "
                             f"{e(info['prono']['pari'])}) réglé automatiquement : {m['score'][0]}-{m['score'][1]}"
                             + ("" if m["fini"] else f" ({e(m['detail'])}, pari déjà décidé)") + ".")


# ------------------------------------------------------------------ publication
def nouveau_brouillon(etat, b):
    cle = str(etat["n"]); etat["n"] += 1
    etat["brouillons"][cle] = b
    if len(etat["brouillons"]) > 50:  # on ne garde que les 50 derniers aperçus
        for k in list(etat["brouillons"])[:-50]:
            etat["brouillons"].pop(k)
    return cle


def publier(etat, b):
    """Publie un brouillon dans le canal. Renvoie (message_id, erreur)."""
    if b["type"] == "copie":
        r = tg("copyMessage", {"chat_id": CANAL, "from_chat_id": b["chat"], "message_id": b["msg"]})
    else:
        r = tg("sendMessage", {"chat_id": CANAL, "text": b["texte"], "parse_mode": "HTML",
                               "disable_web_page_preview": "true"})
    if not r.get("ok"):
        return None, r.get("description")
    mid = r["result"]["message_id"]
    etat["publies"][str(mid)] = {"date": datetime.now().isoformat(timespec="minutes"),
                                 "texte": b.get("texte"), "prono": b.get("prono"), "resultat": None,
                                 "suivi": b.get("suivi"),
                                 "apercu": (b.get("apercu") or b.get("texte") or "")[:60]}
    sauver_etat(etat)
    return mid, None


def proposer(etat, chat, b, apercu_html):
    cle = nouveau_brouillon(etat, b)
    sauver_etat(etat)
    envoyer(chat, "👀 <b>Aperçu</b> — à publier dans " + e(CANAL) + " ?\n\n" + apercu_html,
            [[{"text": "✅ Publier", "callback_data": f"pub:{cle}"},
              {"text": "❌ Annuler", "callback_data": f"ann:{cle}"}]])


def lire_heure(mots):
    """['14/12', '18:30', …] ou ['18:30', …] -> (datetime, mots restants) ou (None, None)."""
    try:
        maintenant = datetime.now()
        if "/" in mots[0]:
            j, m = (int(x) for x in mots[0].split("/"))
            h, mi = (int(x) for x in mots[1].replace("h", ":").split(":"))
            quand = maintenant.replace(month=m, day=j, hour=h, minute=mi, second=0, microsecond=0)
            if quand < maintenant - timedelta(days=1):
                quand = quand.replace(year=quand.year + 1)
            return quand, mots[2:]
        h, mi = (int(x) for x in mots[0].replace("h", ":").split(":"))
        quand = maintenant.replace(hour=h, minute=mi, second=0, microsecond=0)
        if quand <= maintenant:
            quand += timedelta(days=1)
        return quand, mots[1:]
    except Exception:
        return None, None


def publier_programmes(etat):
    maintenant = datetime.now().isoformat()
    for p in [p for p in etat["programmes"] if p["quand"] <= maintenant]:
        etat["programmes"].remove(p)
        mid, err = publier(etat, p["brouillon"])
        if p.get("auteur"):
            envoyer(p["auteur"], f"⏰ Publication programmée envoyée (N° {mid})." if mid
                    else f"⚠️ Publication programmée refusée : {e(err)}")
        sauver_etat(etat)


# ------------------------------------------------------------------ commandes
AIDE = (
    f"🤖 <b>Gestion du canal {e(CANAL)}</b>\n\n"
    "<b>Publier</b>\n"
    "• Envoie-moi n'importe quel message (texte, photo, vidéo…) : je te montre un aperçu avec un bouton Publier.\n"
    "• <code>/prono PSG - OM | Victoire PSG | 1.85 | 4</code> — fiche prono (match | pari | cote | confiance 1-5)\n"
    "• <code>/publier texte</code> — publie un texte (mise en forme HTML possible : &lt;b&gt;gras&lt;/b&gt;)\n"
    "• <code>/programmer 18:30 texte</code> ou <code>/programmer 14/12 18:30 /prono …</code>\n"
    "• /programmes — publications en attente   • <code>/deprogrammer N°</code>\n\n"
    "<b>Résultats</b>\n"
    "• <code>/gagne N°</code>  <code>/perdu N°</code>  <code>/rembourse N°</code> — ajoute le résultat sous le prono\n"
    "• <code>/bilan</code> ou <code>/bilan 7</code> — aperçu du bilan (tout / 7 derniers jours) à publier\n\n"
    "<b>Suivi automatique</b>\n"
    "• Chaque /prono est retrouvé sur ESPN : dès que le pari passe (ou pas), j'ajoute ✅/❌ sous le prono "
    "et j'annonce le résultat dans le canal, puis le bilan de la soirée après le dernier.\n"
    "• /suivis — pronos en attente   • <code>/suivre N°</code> — relancer le suivi d'un prono\n"
    "• <code>/auto off</code> / <code>/auto on</code> — couper / remettre les annonces dans le canal\n\n"
    "<b>Gérer</b>\n"
    "• /derniers — derniers messages publiés avec leur N°\n"
    "• <code>/modifier N° nouveau texte</code>  • <code>/supprimer N°</code>  • <code>/epingler N°</code>  • <code>/desepingler N°</code>\n"
    "• /verifier — vérifie que le bot a bien les droits dans le canal\n\n"
    "Le N° est donné à chaque publication et dans /derniers."
)


def traiter_message(etat, msg):
    chat = msg["chat"]["id"]
    if msg["chat"].get("type") != "private":
        return
    uid = msg["from"]["id"]
    txt = (msg.get("text") or "").strip()
    mots = txt.split()
    cmd = mots[0].split("@")[0].lower() if mots and mots[0].startswith("/") else ""
    reste = txt[len(mots[0]):].strip() if cmd else ""

    if cmd == "/id":
        return envoyer(chat, f"Ton identifiant : <code>{uid}</code>")
    if not est_admin(etat, uid):
        return envoyer(chat, "Ce bot est réservé aux administrateurs du canal " + e(CANAL) + ".")
    if uid not in etat["admins"]:
        etat["admins"].append(uid); sauver_etat(etat)

    if cmd in ("/start", "/aide", "/help"):
        return envoyer(chat, AIDE)
    if cmd == "/verifier":
        return envoyer(chat, verifier_droits()[1])

    # ---- publication
    if not cmd:
        return proposer(etat, chat, {"type": "copie", "chat": chat, "msg": msg["message_id"],
                                     "apercu": txt or msg.get("caption") or "[média]"},
                        "<i>(ton message ci-dessus, tel quel)</i>")
    if cmd == "/publier":
        if not reste:
            return envoyer(chat, "Écris le texte après /publier, ou envoie-moi simplement le message.")
        return proposer(etat, chat, {"type": "texte", "texte": reste}, reste)
    if cmd == "/prono":
        p = lire_prono(reste)
        if isinstance(p, str):
            return envoyer(chat, p)
        t = texte_prono(p)
        envoyer(chat, "🔎 Je cherche le match…")
        suivi, info = preparer_suivi(p)
        return proposer(etat, chat, {"type": "texte", "texte": t, "prono": p, "apercu": p["match"], "suivi": suivi},
                        t + "\n\n———" + info)
    if cmd == "/programmer":
        quand, suite = lire_heure(mots[1:]) if len(mots) > 2 else (None, None)
        if not quand or not suite:
            return envoyer(chat, "Format : <code>/programmer 18:30 texte</code> ou "
                                 "<code>/programmer 14/12 18:30 /prono PSG - OM | Victoire PSG | 1.85</code>")
        corps = " ".join(suite)
        if suite[0].lower() == "/prono":
            p = lire_prono(corps[len(suite[0]):].strip())
            if isinstance(p, str):
                return envoyer(chat, p)
            suivi, info = preparer_suivi(p)
            b = {"type": "texte", "texte": texte_prono(p), "prono": p, "apercu": p["match"], "suivi": suivi}
            envoyer(chat, info.strip() or "Suivi auto indisponible.")
        else:
            b = {"type": "texte", "texte": corps}
        n = etat["n"]; etat["n"] += 1
        etat["programmes"].append({"id": n, "quand": quand.isoformat(), "brouillon": b, "auteur": chat})
        sauver_etat(etat)
        return envoyer(chat, f"⏰ Programmé (n° {n}) pour le {quand:%d/%m à %H:%M} :\n\n" + b["texte"])
    if cmd == "/programmes":
        if not etat["programmes"]:
            return envoyer(chat, "Aucune publication programmée.")
        return envoyer(chat, "⏰ <b>Programmées</b>\n" + "\n".join(
            f"n° {p['id']} — {datetime.fromisoformat(p['quand']):%d/%m %H:%M} — "
            f"{e((p['brouillon'].get('apercu') or p['brouillon']['texte'])[:50])}"
            for p in sorted(etat["programmes"], key=lambda p: p["quand"])))
    if cmd == "/deprogrammer":
        avant = len(etat["programmes"])
        etat["programmes"] = [p for p in etat["programmes"] if str(p["id"]) != reste.lstrip("#")]
        sauver_etat(etat)
        return envoyer(chat, "✅ Retiré." if len(etat["programmes"]) < avant else "N° introuvable (voir /programmes).")
    if cmd == "/bilan":
        t = texte_bilan(etat, int(reste) if reste.isdigit() else None)
        if not t:
            return envoyer(chat, "Pas encore de prono avec un résultat (utilise /gagne ou /perdu N°).")
        return proposer(etat, chat, {"type": "texte", "texte": t, "apercu": "Bilan"}, t)
    if cmd == "/auto":
        if reste.lower() in ("on", "off"):
            etat["auto"] = reste.lower() == "on"; sauver_etat(etat)
        return envoyer(chat, "📣 Annonces automatiques dans le canal : <b>" + ("activées" if etat.get("auto", True) else "désactivées")
                       + "</b>.\n<code>/auto on</code> ou <code>/auto off</code> pour changer (les résultats restent ajoutés sous les pronos).")
    if cmd == "/suivis":
        ps = [(k, p) for k, p in etat["publies"].items() if p.get("suivi") and p.get("resultat") is None]
        if not ps:
            return envoyer(chat, "Aucun prono en attente de résultat.")
        return envoyer(chat, "🔎 <b>Pronos suivis</b>\n" + "\n".join(
            f"<b>N° {k}</b> {p['suivi']['coup_envoi'][11:16]} — {e(p['suivi']['dom'])} – {e(p['suivi']['ext'])} : "
            f"{e(p['suivi']['compris'])}" + (" ⚠️ à régler à la main" if p["suivi"].get("abandon") else "")
            for k, p in sorted(ps, key=lambda kv: kv[1]["suivi"]["coup_envoi"])))
    if cmd == "/suivre":
        # /suivre N° [Match | Pari] : (re)lance le suivi d'un prono déjà publié
        morceaux = reste.split(None, 1)
        if not morceaux or not morceaux[0].lstrip("#").isdigit():
            return envoyer(chat, "Format : <code>/suivre 123</code> ou <code>/suivre 123 PSG - OM | Victoire PSG</code>")
        mid = morceaux[0].lstrip("#")
        info = etat["publies"].get(mid)
        if not info or not info.get("prono"):
            return envoyer(chat, "Ce N° n'est pas un prono publié avec /prono (voir /derniers).")
        p = dict(info["prono"])
        if len(morceaux) > 1 and "|" in morceaux[1]:
            p["match"], p["pari"] = [x.strip() for x in morceaux[1].split("|", 1)]
        envoyer(chat, "🔎 Je cherche le match…")
        suivi, texte = preparer_suivi(p)
        if suivi:
            info["suivi"] = suivi; sauver_etat(etat)
        return envoyer(chat, f"Prono N° {mid} :" + texte)
    if cmd == "/derniers":
        ps = sorted(etat["publies"].items(), key=lambda kv: int(kv[0]))[-15:]
        if not ps:
            return envoyer(chat, "Rien de publié par le bot pour l'instant.")
        return envoyer(chat, "🗂 <b>Derniers messages</b>\n" + "\n".join(
            f"<b>N° {k}</b> {p['date'][8:10]}/{p['date'][5:7]} — {e(p.get('apercu') or '')}"
            + (" " + RESULTATS['/' + p['resultat']][1] if p.get("resultat") else "") for k, p in ps))

    # ---- commandes sur un message du canal : /cmd N° …
    if cmd in ("/modifier", "/supprimer", "/epingler", "/desepingler") or cmd in RESULTATS:
        if len(mots) < 2 or not mots[1].lstrip("#").isdigit():
            return envoyer(chat, f"Indique le N° du message : <code>{cmd} 123</code> (voir /derniers).")
        mid = mots[1].lstrip("#")
        info = etat["publies"].get(mid)
        base = {"chat_id": CANAL, "message_id": mid}
        if cmd == "/supprimer":
            r = tg("deleteMessage", base)
            if r.get("ok"):
                etat["publies"].pop(mid, None); sauver_etat(etat)
            return envoyer(chat, "🗑 Supprimé." if r.get("ok") else f"⚠️ {e(r.get('description'))}")
        if cmd == "/epingler":
            r = tg("pinChatMessage", {**base, "disable_notification": "true"})
            return envoyer(chat, "📌 Épinglé." if r.get("ok") else f"⚠️ {e(r.get('description'))}")
        if cmd == "/desepingler":
            r = tg("unpinChatMessage", base)
            return envoyer(chat, "Désépinglé." if r.get("ok") else f"⚠️ {e(r.get('description'))}")
        if cmd == "/modifier":
            nouveau = txt.split(None, 2)[2] if len(mots) > 2 else ""
            if not nouveau:
                return envoyer(chat, "Format : <code>/modifier 123 nouveau texte</code>")
            r = tg("editMessageText", {**base, "text": nouveau, "parse_mode": "HTML",
                                       "disable_web_page_preview": "true"})
            if not r.get("ok") and "no text" in (r.get("description") or ""):
                r = tg("editMessageCaption", {**base, "caption": nouveau, "parse_mode": "HTML"})
            if r.get("ok") and info is not None:
                info["texte"] = nouveau; info["prono"] = None; sauver_etat(etat)
            return envoyer(chat, "✏️ Modifié." if r.get("ok") else f"⚠️ {e(r.get('description'))}")
        # résultat d'un prono
        if not info or not info.get("prono"):
            return envoyer(chat, "Ce N° n'est pas un prono publié avec /prono (voir /derniers).")
        res, ligne = RESULTATS[cmd]
        err = marquer_resultat(etat, int(mid), res)
        if err:
            return envoyer(chat, err)
        return envoyer(chat, f"{ligne} ajouté sous le prono n° {mid}"
                       + (" et annoncé dans le canal." if etat.get("auto", True) else "."))
    return envoyer(chat, AIDE)


def traiter_bouton(etat, q):
    uid = q["from"]["id"]
    action, _, cle = (q.get("data") or "").partition(":")
    chat = q["message"]["chat"]["id"]; mid_apercu = q["message"]["message_id"]
    if not est_admin(etat, uid):
        return tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Réservé aux admins."})
    b = etat["brouillons"].pop(cle, None)
    sauver_etat(etat)
    if not b:
        tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Aperçu expiré."})
    elif action == "ann":
        tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Annulé."})
        tg("editMessageReplyMarkup", {"chat_id": chat, "message_id": mid_apercu})
        envoyer(chat, "❌ Annulé, rien n'a été publié.")
    else:
        mid, err = publier(etat, b)
        tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Publié !" if mid else "Erreur"})
        tg("editMessageReplyMarkup", {"chat_id": chat, "message_id": mid_apercu})
        envoyer(chat, f"✅ Publié dans {e(CANAL)} — <b>N° {mid}</b>" if mid
                else f"⚠️ Telegram a refusé : {e(err)}\nVérifie avec /verifier.")


# ------------------------------------------------------------------ boucle
def main():
    if not TOKEN:
        raise SystemExit("Token manquant : mets-le dans token.txt (à côté de ce fichier) "
                         "ou dans la variable d'environnement TELEGRAM_TOKEN.")
    etat = charger_etat()
    ok, rapport = verifier_droits()
    log(html.unescape(rapport.replace("<b>", "").replace("</b>", "")))
    if not ok:
        log("⚠️ Le bot tourne quand même, mais ne pourra pas tout faire dans le canal.")
    tg("deleteWebhook")
    tg("setMyCommands", {"commands": json.dumps([
        {"command": c, "description": d} for c, d in [
            ("prono", "Publier un prono : match | pari | cote | confiance"),
            ("programmer", "Programmer une publication"), ("derniers", "Derniers messages publiés"),
            ("gagne", "Marquer un prono gagné"), ("perdu", "Marquer un prono perdu"),
            ("bilan", "Aperçu du bilan à publier"), ("suivis", "Pronos en attente de résultat"),
            ("auto", "Annonces automatiques on/off"), ("verifier", "Vérifier les droits du bot"),
            ("aide", "Toutes les commandes")]])})
    log(f"Prêt. Écris /start au bot en privé (canal : {CANAL}).")
    while True:
        try:
            r = tg("getUpdates", {"offset": etat["offset"], "timeout": 25,
                                  "allowed_updates": json.dumps(["message", "callback_query"])}, timeout=35)
            if r.get("error_code") == 409:
                log("⚠️ Un autre programme utilise déjà ce bot (l'ancien bot.py ?). Arrête-le.")
                time.sleep(15)
            for u in r.get("result", []):
                etat["offset"] = u["update_id"] + 1
                sauver_etat(etat)
                try:
                    if "message" in u:
                        traiter_message(etat, u["message"])
                    elif "callback_query" in u:
                        traiter_bouton(etat, u["callback_query"])
                except Exception:
                    log("Erreur :", traceback.format_exc())
            publier_programmes(etat)
            try:
                verifier_suivis(etat)
            except Exception:
                log("Suivi : erreur", traceback.format_exc())
            if not r.get("ok") and r.get("error_code") != 409:
                log("Telegram :", r.get("description")); time.sleep(5)
        except KeyboardInterrupt:
            log("Arrêt."); break
        except Exception:
            log("Erreur :", traceback.format_exc()); time.sleep(30)


if __name__ == "__main__":
    main()
