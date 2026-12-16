"""
Bot de gestion du canal Telegram @rlpronoofficiel (même bot que le bot prono, version simple).

Tu lui parles EN PRIVÉ (seuls les admins du canal sont acceptés), et lui publie dans le canal :
  - tout message envoyé au bot (texte, photo, vidéo, fichier…) -> aperçu + bouton « Publier »
  - /prono Match | Pari | Cote [| Confiance 1-5]        -> fiche prono mise en forme
  - /programmer [JJ/MM] HH:MM texte ou /prono …         -> publication à l'heure voulue
  - /gagne, /perdu, /rembourse N°                       -> ajoute le résultat sous le prono
  - /bilan [jours]                                      -> publie le taux de réussite
  - /modifier, /supprimer, /epingler N°                 -> gestion des messages du canal
  - /pronoajd                                           -> panneau des pronos du jour (boutons) : on y ajoute
    les pronos publiés à la main ; le bot les retrouve sur ESPN (gratuit, sans clé), suit les matchs et
    annonce dans le canal chaque prono gagné / perdu (textes variés), puis le bilan de la soirée.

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
try:
    import carte_score
except Exception:  # sans Pillow : annonces en texte seul
    carte_score = None

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ETAT = os.path.join(DOSSIER, "etat_canal.json")
CANAL_DEFAUT = "@avisfootofficiel"  # ancien nom : @rlpronoofficiel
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
                 "n": 1, "auto": True, "derniers_msgs": {}, "jours": {}, "attente": {}}.items():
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


def envoyer_photo(chat, png, legende):
    """sendPhoto avec une image en mémoire (envoi multipart, sans dépendance)."""
    limite = "----PronoSur" + os.urandom(8).hex()
    corps = b""
    for k, v in (("chat_id", str(chat)), ("caption", legende), ("parse_mode", "HTML")):
        corps += f"--{limite}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    corps += (f"--{limite}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"score.png\"\r\n"
              "Content-Type: image/png\r\n\r\n").encode() + png + f"\r\n--{limite}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/sendPhoto", data=corps,
                                 headers={"Content-Type": f"multipart/form-data; boundary={limite}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as ex:
        try:
            return json.loads(ex.read().decode())
        except Exception:
            return {"ok": False, "description": f"HTTP {ex.code}"}
    except Exception as ex:
        return {"ok": False, "description": str(ex)}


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


# ------------------------------------------------------------------ pronos du jour (/pronoajd) et suivi automatique
# Textes des annonces : tirés au hasard (jamais deux fois le même de suite). Pour les changer, crée
# messages_canal.json à côté de ce fichier avec les mêmes clés. {match}, {pari}, {cote} sont remplacés
# (les textes avec {cote} ne servent que si une cote a été donnée).
MESSAGES = {
    "gagne_suite": [
        "💥 <b>BOOM !</b> {pari} ✅\nUn de bon pour le moment, on continue la soirée pour les suivants 🔥",
        "✅ <b>VALIDÉ !</b> {pari} sur {match}, c'est dans la poche 💰\nOn enchaîne, la soirée n'est pas finie 👀",
        "🚀 <b>Et de un !</b> {pari} passe (cote {cote}) ✅\nOn reste concentrés pour la suite 🎯",
        "🔥 <b>ÇA PASSE !</b> {match} : {pari} ✅\nOn garde le rythme pour les prochains 💪",
        "💸 <b>Encaissé !</b> {pari} à {cote} ✅\nOn attend les autres matchs de la soirée ⏳",
        "🎯 <b>Dans le mille !</b> {match} : {pari} ✅\nBelle entrée en matière, la suite arrive 👇",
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
        "😬 Pas cette fois pour {pari} ({match}) ❌\nOn ne lâche rien, d'autres matchs arrivent 👇",
        "🙃 {match} ne nous sourit pas ({pari}) ❌\nOn reste calmes et on regarde la suite ⏳",
    ],
    "perdu_fin": [
        "❌ Malheureusement {pari} ne passe pas ({match}).\nC'était le dernier de la soirée, on revient demain avec de nouvelles analyses 🧠",
        "😤 Raté pour le dernier prono ({match} : {pari}) ❌\nOn analyse et on revient plus préparés 📊",
        "🙃 Pas de chance sur {match} ({pari}) ❌\nFin de soirée, merci à tous d'avoir suivi 🙏",
    ],
    "rembourse": ["↩️ {match} : {pari} est remboursé."],
}
STATUT = {None: "⏳", "gagne": "✅", "perdu": "❌", "rembourse": "↩️"}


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


def choisir(etat, cle, cote=None, **v):
    lst = [(i, t) for i, t in enumerate(textes(cle)) if cote or "{cote}" not in t] or list(enumerate(textes(cle)))
    dernier = etat["derniers_msgs"].get(cle)
    i, t = random.choice([x for x in lst if x[0] != dernier] or lst)
    etat["derniers_msgs"][cle] = i
    return t.format(cote=f"{cote:.2f}" if cote else "", **{k: e(x) for k, x in v.items()})


def jour_soiree(quand=None):
    """Date de la « soirée » : un match à 1 h du matin compte pour la veille."""
    return ((quand or datetime.now()) - timedelta(hours=6)).date().isoformat()


def le_jour(etat, j):
    """Un groupe de pronos : un jour (/pronoajd, clé « 2026-12-16 ») ou une sélection du site (clé « sel-… »)."""
    d = etat["jours"].setdefault(j, {"items": [], "panneaux": [], "n": 0})
    d.setdefault("cree", datetime.now().strftime("%Y-%m-%d"))
    limite = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
    for k in [k for k, v in etat["jours"].items() if (v.get("cree") or k[:10]) < limite]:
        etat["jours"].pop(k, None)  # on garde deux semaines
    return d


def lire_ligne(ligne):
    """« PSG - OM | Victoire PSG | 1.85 » (cote facultative ; « : » accepté à la place de « | »)."""
    morceaux = [x.strip() for x in ligne.split("|")]
    if len(morceaux) < 2 and " : " in ligne:
        morceaux = [x.strip() for x in ligne.split(" : ", 1)]
    if len(morceaux) < 2 or not morceaux[0] or not morceaux[1]:
        return None
    cote = None
    if len(morceaux) > 2:
        try:
            cote = float(morceaux[2].replace(",", "."))
            cote = cote if cote > 1 else None
        except ValueError:
            cote = None
    return {"match": morceaux[0], "pari": morceaux[1], "cote": cote}


def ajouter_prono(etat, j, p):
    """Ajoute un prono au jour : cherche le match sur ESPN et traduit le pari. Renvoie le prono ajouté."""
    d = le_jour(etat, j)
    d["n"] += 1
    it = {"id": d["n"], **p, "resultat": None, "suivi": None, "souci": None}
    if not suivi_auto:
        it["souci"] = "suivi auto indisponible"
    else:
        try:
            m = suivi_auto.trouver_match(p["match"])
            conds = suivi_auto.comprendre_pari(p["pari"], m) if m else None
            if not m:
                it["souci"] = "match introuvable"
            elif not conds:
                it["souci"] = "pari pas compris"
                it["trouve"] = f"{m['dom']} – {m['ext']}"
            else:
                it["suivi"] = {**m, "conditions": conds,
                               "compris": " ET ".join(suivi_auto.decrire(c, m) for c in conds)}
        except Exception as ex:
            it["souci"] = f"ESPN injoignable ({ex})"
    d["items"].append(it)
    sauver_etat(etat)
    return it


def texte_panneau(etat, j):
    d = le_jour(etat, j)
    date = datetime.fromisoformat(j)
    t = [f"📋 <b>Pronos du {date:%d/%m}</b>"]
    if not d["items"]:
        t.append("\nAucun prono pour l'instant. Appuie sur ➕ Ajouter.")
    for it in d["items"]:
        s = it.get("suivi")
        ligne = f"\n<b>{it['id']}.</b> {STATUT[it['resultat']]} <b>{e(it['match'])}</b> · {e(it['pari'])}"
        if it.get("cote"):
            ligne += f" · {it['cote']:.2f}"
        if s:
            ligne += (f"\n      🔎 {e(s['dom'])} – {e(s['ext'])}, {s['coup_envoi'][11:16]} · compris : <i>{e(s['compris'])}</i>")
            if s.get("score") and it["resultat"]:
                ligne += f" · {s['score'][0]}-{s['score'][1]}"
            if s.get("abandon") and not it["resultat"]:
                ligne += "\n      ⚠️ résultat introuvable : mets-le avec les boutons"
        elif not it["resultat"]:
            ligne += f"\n      ⚠️ {e(it.get('souci') or 'pas suivi')}" + (f" ({e(it['trouve'])})" if it.get("trouve") else "") \
                     + " : résultat à mettre avec les boutons"
        t.append(ligne)
    regles = [x for x in d["items"] if x["resultat"] in ("gagne", "perdu")]
    if regles:
        g = sum(1 for x in regles if x["resultat"] == "gagne")
        t.append(f"\n📊 {g}/{len(regles)} ✅ pour l'instant")
    t.append("\n<i>Annonces dans le canal : " + ("activées" if etat.get("auto", True) else "désactivées (/auto on)") + "</i>")
    return "\n".join(t)


def boutons_panneau(etat, j):
    d = le_jour(etat, j)
    k = j.replace("-", "")[2:]  # 261214 : court, pour la limite de 64 caractères de Telegram
    lignes = []
    for it in d["items"][-12:]:
        i = it["id"]
        lignes.append([{"text": f"{i}. ✅", "callback_data": f"j:g:{k}:{i}"},
                       {"text": "❌", "callback_data": f"j:p:{k}:{i}"},
                       {"text": "↩️", "callback_data": f"j:r:{k}:{i}"},
                       {"text": "🗑", "callback_data": f"j:x:{k}:{i}"}])
    lignes.append([{"text": "➕ Ajouter", "callback_data": f"j:a:{k}:0"},
                   {"text": "🔄 Actualiser", "callback_data": f"j:u:{k}:0"}])
    return lignes


def maj_panneaux(etat, j):
    """Met à jour tous les panneaux ouverts de ce jour (chez chaque associé)."""
    if j.startswith("sel-"):
        return  # sélection du site : pas de panneau Telegram
    d = le_jour(etat, j)
    t, b = texte_panneau(etat, j), json.dumps({"inline_keyboard": boutons_panneau(etat, j)})
    garder = []
    for chat, mid in d["panneaux"]:
        r = tg("editMessageText", {"chat_id": chat, "message_id": mid, "text": t, "parse_mode": "HTML",
                                   "reply_markup": b, "disable_web_page_preview": "true"})
        if r.get("ok") or "not modified" in (r.get("description") or ""):
            garder.append([chat, mid])
    d["panneaux"] = garder
    sauver_etat(etat)


def ouvrir_panneau(etat, chat, j):
    d = le_jour(etat, j)
    r = envoyer(chat, texte_panneau(etat, j), boutons_panneau(etat, j))
    if r.get("ok"):
        d["panneaux"] = [x for x in d["panneaux"] if x[0] != chat][-5:] + [[chat, r["result"]["message_id"]]]
        sauver_etat(etat)


def ajouter_lignes(etat, chat, j, texte):
    """Une ou plusieurs lignes « Match | Pari | cote » -> pronos ajoutés au jour."""
    ajoutes, erreurs = [], []
    lignes = [x.strip() for x in texte.splitlines() if x.strip()]
    if lignes:
        envoyer(chat, "🔎 Je cherche " + ("le match…" if len(lignes) == 1 else f"les {len(lignes)} matchs…"))
    for ligne in lignes:
        p = lire_ligne(ligne)
        if p:
            ajoutes.append(ajouter_prono(etat, j, p))
        else:
            erreurs.append(ligne)
    maj_panneaux(etat, j)
    t = []
    for it in ajoutes:
        s = it.get("suivi")
        t.append(f"✅ {e(it['match'])} : suivi auto, compris « {e(s['compris'])} »" if s
                 else f"⚠️ {e(it['match'])} : {e(it['souci'])}, résultat à mettre à la main")
    for x in erreurs:
        t.append(f"❓ Pas compris : <code>{e(x)}</code> (format : <code>PSG - OM | Victoire PSG | 1.85</code>)")
    if t:
        envoyer(chat, "\n".join(t))
    ouvrir_panneau(etat, chat, j)


def regler(etat, j, it, res, auto=False):
    """Note le résultat d'un prono du jour et l'annonce dans le canal (si les annonces sont actives)."""
    deja = it["resultat"] is not None
    it["resultat"] = res
    sauver_etat(etat)
    d = le_jour(etat, j)
    if etat.get("auto", True) and not deja:
        reste = [x for x in d["items"] if x["resultat"] is None]
        cle = "rembourse" if res == "rembourse" else f"{res}_{'suite' if reste else 'fin'}"
        texte = choisir(etat, cle, it.get("cote"), match=it["match"], pari=it["pari"])
        s = it.get("suivi") or {}
        png = None
        if carte_score and s.get("score") and s.get("fini"):
            try:
                png = carte_score.carte(s.get("ligue"), s["dom"], s["ext"], s["score"], it["pari"], res,
                                        it.get("cote"), s.get("logos") or (None, None))
            except Exception:
                log("Carte du score : échec", traceback.format_exc())
        r = envoyer_photo(CANAL, png, texte) if png else {"ok": False}
        if not r.get("ok"):
            if png:
                log("Carte du score non envoyée :", r.get("description"))
            tg("sendMessage", {"chat_id": CANAL, "parse_mode": "HTML", "text": texte})
        regles = [x for x in d["items"] if x["resultat"] in ("gagne", "perdu")]
        if not reste and len(regles) >= 2 and not d.get("bilan_publie"):
            g = [x for x in regles if x["resultat"] == "gagne"]
            quoi = f"Bilan de la sélection « {e(d['titre'])} »" if d.get("titre") else (
                "Bilan de la sélection" if j.startswith("sel-") else "Bilan de la soirée")
            t = f"📊 <b>{quoi}</b> : {len(g)}/{len(regles)} ✅"
            if all(x.get("cote") for x in regles):
                u = sum(x["cote"] - 1 for x in g) - (len(regles) - len(g))
                t += f"  ({u:+.2f} u avec une mise de 1 par prono)"
            tg("sendMessage", {"chat_id": CANAL, "parse_mode": "HTML", "text": t + PIED})
            d["bilan_publie"] = True
    sauver_etat(etat)
    maj_panneaux(etat, j)
    if auto:
        s = it["suivi"]
        for a in etat["admins"]:
            envoyer(a, f"{STATUT[res]} Prono {it['id']} ({e(it['match'])} · {e(it['pari'])}) réglé tout seul : "
                       f"{s['score'][0]}-{s['score'][1]} (match terminé)"
                       + (" et annoncé dans le canal." if etat.get("auto", True) else "."))


VERIF = {"t": 0}
D_SELECTIONS = os.path.join(DOSSIER, "selections_attente")


def boutons_resultat(j, it):
    """Boutons pour mettre à la main le résultat d'un prono (sélections du site)."""
    return [[{"text": "✅ Gagné", "callback_data": f"s:g:{j}:{it['id']}"},
             {"text": "❌ Perdu", "callback_data": f"s:p:{j}:{it['id']}"},
             {"text": "↩️ Remboursé", "callback_data": f"s:r:{j}:{it['id']}"}]]


def demander_resultat(etat, j, it, pourquoi):
    """Prévient les admins qu'un prono doit être réglé à la main (boutons pour une sélection)."""
    t = f"{pourquoi}\n<b>{e(it['match'])}</b> · {e(it['pari'])}"
    for a in etat["admins"]:
        if j.startswith("sel-"):
            envoyer(a, t + "\nRésultat :", boutons_resultat(j, it))
        else:
            envoyer(a, t + "\nMets le résultat avec les boutons de /pronoajd.")


def bouton_selection(etat, q):
    _, action, j, i = q["data"].split(":")
    rep = lambda t: tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": t})
    d = etat["jours"].get(j)
    it = next((x for x in (d or {}).get("items", []) if str(x["id"]) == i), None)
    if not it:
        return rep("Prono introuvable (sélection trop ancienne ?)")
    res = {"g": "gagne", "p": "perdu", "r": "rembourse"}[action]
    if it["resultat"] == res:
        return rep("C'est déjà noté")
    rep("Noté" + (" et annoncé dans le canal" if etat.get("auto", True) and it["resultat"] is None else ""))
    regler(etat, j, it, res)
    tg("editMessageText", {"chat_id": q["message"]["chat"]["id"], "message_id": q["message"]["message_id"],
                           "parse_mode": "HTML", "text": f"{STATUT[res]} <b>{e(it['match'])}</b> · {e(it['pari'])} : résultat enregistré."})


def texte_selection(d):
    """Message publié dans le canal quand une sélection est validée sur le site."""
    t = [f"⚽🔥 <b>{e(d.get('titre') or 'LES PRONOS DU JOUR')}</b> 🔥⚽", ""]
    for it in d["items"]:
        s = it.get("suivi") or {}
        heure = f" · {s['coup_envoi'][11:16]}" if s.get("coup_envoi") else ""
        t.append(f"🎯 <b>{e(it['match'])}</b>{heure}")
        t.append(f"➡️ {e(it['pari'])}" + (f" · cote {it['cote']:.2f}" if it.get("cote") else ""))
        t.append("")
    t.append("On revient après les matchs avec les résultats ✅❌")
    return "\n".join(t) + PIED


def importer_selections(etat):
    """Sélections validées sur le site : publiées dans le canal, puis suivies comme les pronos du jour."""
    if not os.path.isdir(D_SELECTIONS):
        return
    for nom in sorted(os.listdir(D_SELECTIONS)):
        if not nom.endswith(".json") or nom.startswith("."):
            continue
        f = os.path.join(D_SELECTIONS, nom)
        try:
            with open(f, encoding="utf-8") as fh:
                sel = json.load(fh)
        except Exception:
            log("Sélection illisible :", nom)
            os.replace(f, f + ".erreur")
            continue
        cle = "sel-" + nom[:-5]
        if cle in etat["jours"]:
            os.remove(f)
            continue
        d = le_jour(etat, cle)
        d["titre"] = (sel.get("titre") or "").strip()
        for p in sel.get("pronos") or []:
            ajouter_prono(etat, cle, {"match": p["match"], "pari": p["pari"], "cote": p.get("cote")})
        texte = e(sel["texte"]) + PIED if sel.get("texte") else texte_selection(d)  # le message validé sur le site
        r = tg("sendMessage", {"chat_id": CANAL, "parse_mode": "HTML", "text": texte,
                               "disable_web_page_preview": "true"})
        d["publie"] = bool(r.get("ok"))
        if r.get("ok"):
            d["message"] = r["result"]["message_id"]
        sauver_etat(etat)
        os.remove(f)
        suivis = sum(1 for it in d["items"] if it.get("suivi"))
        log(f"Sélection {cle} : {len(d['items'])} pronos, {suivis} suivis automatiquement, publiée : {d['publie']}")
        lignes = [f"{'🔎' if it.get('suivi') else '⚠️'} {e(it['match'])} · {e(it['pari'])}"
                  + ("" if it.get("suivi") else f" ({e(it.get('souci') or 'pas suivi')} : résultat à la main)") for it in d["items"]]
        for it in d["items"]:
            if not it.get("suivi"):
                demander_resultat(etat, cle, it, f"⚠️ Je ne peux pas suivre ce prono tout seul ({e(it.get('souci') or 'pas suivi')}) : "
                                               "mets le résultat après le match.")
        for a in etat["admins"]:
            envoyer(a, ("✅ Sélection publiée dans le canal" if d["publie"]
                        else f"⚠️ Sélection reçue du site mais pas publiée ({e(r.get('description'))})")
                    + (f" : <b>{e(d['titre'])}</b>" if d["titre"] else "") + "\n" + "\n".join(lignes))


def verifier_suivis(etat, intervalle=90):
    """Regarde les matchs en cours des pronos du jour ; règle et annonce dès que le pari est décidé."""
    if not suivi_auto or time.time() - VERIF["t"] < intervalle:
        return
    VERIF["t"] = time.time()
    maintenant = datetime.now()
    for j, d in list(etat["jours"].items()):
        for it in d["items"]:
            s = it.get("suivi")
            if not s or it["resultat"] is not None or s.get("abandon"):
                continue
            ke = datetime.fromisoformat(s["coup_envoi"])
            if maintenant < ke:
                continue
            if maintenant > ke + timedelta(hours=12):
                s["abandon"] = True
                maj_panneaux(etat, j)
                demander_resultat(etat, j, it, "⚠️ Pas de résultat trouvé 12 h après le match.")
                continue
            try:
                m = suivi_auto.lire_match(s["slug"], s["id"])
            except Exception as ex:
                log("Suivi : lecture du match impossible", it["match"], ex)
                continue
            if m["annule"]:
                s["abandon"] = True
                maj_panneaux(etat, j)
                demander_resultat(etat, j, it, f"⚠️ Match {e(m['detail'])} (reporté ou annulé ?).")
                continue
            if not m["fini"]:
                continue  # on attend la fin du match pour régler et annoncer
            v = suivi_auto.evaluer(s["conditions"], m)
            if v is None:
                if m["fini"] and not s.get("alerte"):
                    s["alerte"] = s["abandon"] = True
                    s["score"], s["fini"], s["ligue"], s["logos"] = m["score"], True, m.get("ligue"), m.get("logos")
                    maj_panneaux(etat, j)
                    demander_resultat(etat, j, it, f"🤔 Match fini {m['score'][0]}-{m['score'][1]}, mais je ne peux pas trancher "
                                                   "(joueur introuvable sur la feuille de match ?).")
                continue
            s["score"], s["fini"], s["ligue"], s["logos"] = m["score"], m["fini"], m.get("ligue"), m.get("logos")
            log(f"Suivi : {it['match']} / {it['pari']} -> {'gagné' if v else 'perdu'} ({m['score'][0]}-{m['score'][1]}, {m['detail']})")
            regler(etat, j, it, "gagne" if v else "perdu", auto=True)


def bouton_jour(etat, q, action, k, i):
    """Boutons du panneau /pronoajd."""
    j = f"20{k[:2]}-{k[2:4]}-{k[4:6]}"
    d = le_jour(etat, j)
    chat = q["message"]["chat"]["id"]
    rep = lambda t: tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": t})
    if action == "a":
        rep("Envoie le ou les pronos")
        etat["attente"][str(q["from"]["id"])] = j
        sauver_etat(etat)
        return tg("sendMessage", {"chat_id": chat, "parse_mode": "HTML", "text":
                  "✍️ Envoie le prono, un par ligne si tu en as plusieurs :\n"
                  "<code>PSG - OM | Victoire PSG | 1.85</code>\n"
                  "(la cote est facultative ; /annuler pour laisser tomber)",
                  "reply_markup": json.dumps({"force_reply": True, "input_field_placeholder": "PSG - OM | Victoire PSG | 1.85"})})
    if action == "u":
        rep("À jour")
        if [chat, q["message"]["message_id"]] not in d["panneaux"]:
            d["panneaux"].append([chat, q["message"]["message_id"]])
        return maj_panneaux(etat, j)
    it = next((x for x in d["items"] if str(x["id"]) == i), None)
    if not it:
        return rep("Prono introuvable")
    if action == "x":
        d["items"].remove(it)
        rep("Supprimé")
        return maj_panneaux(etat, j)
    res = {"g": "gagne", "p": "perdu", "r": "rembourse"}[action]
    if it["resultat"] == res:
        return rep("C'est déjà noté")
    rep({"gagne": "Gagné", "perdu": "Perdu", "rembourse": "Remboursé"}[res]
        + (" : annoncé dans le canal" if etat.get("auto", True) and it["resultat"] is None else ""))
    regler(etat, j, it, res)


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
    "<b>Pronos du jour (suivi automatique)</b>\n"
    "• /pronoajd — ouvre le panneau des pronos d'aujourd'hui : ➕ pour ajouter (<code>PSG - OM | Victoire PSG | 1.85</code>), "
    "✅ ❌ ↩️ 🗑 pour corriger. À la fin de chaque match, j'annonce le résultat dans le canal, puis le bilan de la soirée.\n"
    "• <code>/auto off</code> / <code>/auto on</code> — couper / remettre les annonces dans le canal\n\n"
    "<b>Publier</b>\n"
    "• Envoie-moi n'importe quel message (texte, photo, vidéo…) : je te montre un aperçu avec un bouton Publier.\n"
    "• <code>/prono PSG - OM | Victoire PSG | 1.85 | 4</code> — fiche prono (match | pari | cote | confiance 1-5)\n"
    "• <code>/publier texte</code> — publie un texte (mise en forme HTML possible : &lt;b&gt;gras&lt;/b&gt;)\n"
    "• <code>/programmer 18:30 texte</code> ou <code>/programmer 14/12 18:30 /prono …</code>\n"
    "• /programmes — publications en attente   • <code>/deprogrammer N°</code>\n\n"
    "<b>Résultats</b>\n"
    "• <code>/gagne N°</code>  <code>/perdu N°</code>  <code>/rembourse N°</code> — ajoute le résultat sous le prono\n"
    "• <code>/bilan</code> ou <code>/bilan 7</code> — aperçu du bilan (tout / 7 derniers jours) à publier\n\n"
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

    # ---- pronos du jour
    if cmd == "/annuler" and str(uid) in etat["attente"]:
        etat["attente"].pop(str(uid)); sauver_etat(etat)
        return envoyer(chat, "OK, rien n'a été ajouté.")
    if not cmd and str(uid) in etat["attente"] and txt:
        j = etat["attente"].pop(str(uid)); sauver_etat(etat)
        return ajouter_lignes(etat, chat, j, txt)
    if cmd in ("/pronoajd", "/pronosajd"):
        j = jour_soiree()
        if reste:  # « /pronoajd PSG - OM | Victoire PSG » : ajout direct
            return ajouter_lignes(etat, chat, j, reste)
        return ouvrir_panneau(etat, chat, j)
    if cmd == "/auto":
        if reste.lower() in ("on", "off"):
            etat["auto"] = reste.lower() == "on"; sauver_etat(etat)
        return envoyer(chat, "📣 Annonces automatiques dans le canal : <b>"
                       + ("activées" if etat.get("auto", True) else "désactivées") + "</b>.\n"
                       "<code>/auto on</code> ou <code>/auto off</code> pour changer.")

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
        return proposer(etat, chat, {"type": "texte", "texte": t, "prono": p, "apercu": p["match"]}, t)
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
            b = {"type": "texte", "texte": texte_prono(p), "prono": p, "apercu": p["match"]}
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
        corps = info["texte"].replace(PIED, "")
        r = tg("editMessageText", {**base, "text": f"{corps}\n\n{ligne}{PIED}", "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"})
        if not r.get("ok") and "not modified" not in (r.get("description") or ""):
            return envoyer(chat, f"⚠️ {e(r.get('description'))}")
        info["resultat"] = res; sauver_etat(etat)
        return envoyer(chat, f"{ligne} ajouté sous le prono n° {mid}.")
    return envoyer(chat, AIDE)


def traiter_bouton(etat, q):
    uid = q["from"]["id"]
    if (q.get("data") or "").startswith("s:"):
        if not est_admin(etat, uid):
            return tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Réservé aux admins."})
        return bouton_selection(etat, q)
    if (q.get("data") or "").startswith("j:"):
        if not est_admin(etat, uid):
            return tg("answerCallbackQuery", {"callback_query_id": q["id"], "text": "Réservé aux admins."})
        _, action, k, i = q["data"].split(":")
        return bouton_jour(etat, q, action, k, i)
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
            ("pronoajd", "Pronos du jour : ajouter, suivre, annoncer"),
            ("prono", "Publier un prono : match | pari | cote | confiance"),
            ("programmer", "Programmer une publication"), ("derniers", "Derniers messages publiés"),
            ("gagne", "Marquer un prono gagné"), ("perdu", "Marquer un prono perdu"),
            ("bilan", "Aperçu du bilan à publier"), ("auto", "Annonces automatiques on/off"),
            ("verifier", "Vérifier les droits du bot"),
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
                importer_selections(etat)
            except Exception:
                log("Sélections du site : erreur", traceback.format_exc())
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
