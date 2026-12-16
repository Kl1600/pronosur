"""
Petit serveur pour le site web PronoSur IA (aucune installation nécessaire, Python 3.9+).

- Affiche le site (dossier site/dist) sur http://localhost:8777
- /api/etat     : renvoie les données du bot (etat.json), sans les identifiants Telegram
- /api/prono    : enregistre un prono saisi sur le site dans pronos_site.json
- /api/annuler  : demande le retrait d'un prono
- /api/chat     : l'assistant (questions, avis), voir chat.py
- /api/veille   : pronostics publiés sur Internet et compos, mis à jour en continu (voir veille.py)

Le bot (bot.py) reste le moteur : il lit pronos_site.json à chaque tour de boucle
et intègre ces pronos comme ceux envoyés par Telegram.
Le serveur n'écoute que sur cet ordinateur (127.0.0.1) : il n'est pas visible sur Internet.
"""
import json
import mimetypes
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import chat
import veille as module_veille

DOSSIER = os.path.dirname(os.path.abspath(__file__))
F_ETAT = os.path.join(DOSSIER, "etat.json")
F_CONFIG = os.path.join(DOSSIER, "config.json")
F_PRONOS_SITE = os.path.join(DOSSIER, "pronos_site.json")
F_PARIES = os.path.join(DOSSIER, "paries.json")
# sélections de pronos validées sur le site, en attente de publication par le bot du canal (bot_canal.py)
D_SELECTIONS = os.path.join(DOSSIER, "selections_attente")
F_ENVOYES = os.path.join(DOSSIER, "selections_envoyees.json")  # pronos déjà publiés : {clé du site: date}  # matchs cochés « j'ai parié » sur le site : {clé: date}
SITE = os.path.join(DOSSIER, "site", "dist")
PORT = int(os.environ.get("PORT_SITE", "8777"))
VERROU = threading.Lock()
VEILLE = None


def log(*a):
    print(datetime.now().strftime("%d/%m %H:%M:%S"), *a, flush=True)


def lire_json(chemin, defaut):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defaut


def ecrire_json(chemin, donnees):
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(donnees, f, ensure_ascii=False, indent=1)
    os.replace(tmp, chemin)


def match_public(m, leger=False):
    m = dict(m)
    m.pop("actu", None)  # titres d'actu : volumineux, pas affichés
    m.pop("actu_brut", None)
    if leger:  # matchs terminés : pas besoin de l'explication de chaque pari
        m.pop("explications", None)
    # les clés de humains_detail sont des identifiants Telegram : on ne les envoie pas au navigateur
    m["humains_detail"] = {str(i): v for i, v in enumerate((m.get("humains_detail") or {}).values())}
    return m


def limite_a_venir():
    from datetime import timedelta
    return (datetime.now() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")


def dans_3_jours():
    from datetime import timedelta
    return (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d %H:%M")


def etat_public():
    etat = lire_json(F_ETAT, {})
    cfg = lire_json(F_CONFIG, {})
    age = None
    if os.path.exists(F_ETAT):
        age = int(time.time() - os.path.getmtime(F_ETAT))
    return {
        # les matchs commencés depuis plus de 2 h ne sont plus « à venir » (le bot les garde pour les noter)
        # explication de chaque pari : seulement pour les matchs des 3 prochains jours (sinon la page est trop lourde)
        "a_venir": [match_public(m, leger=str(m.get("coup_envoi", "")) > dans_3_jours())
                    for m in (etat.get("a_venir") or {}).values()
                    if str(m.get("coup_envoi", "")) >= limite_a_venir()],
        "historique": [match_public(m, leger=True) for m in etat.get("historique") or []],
        "poids": etat.get("poids") or {"marche": 0.8, "humain": 0.15, "ia": 0.5, "presse": 0.05},
        "derniere_maj": etat.get("derniere_maj"),
        # le bot réécrit etat.json à chaque tour de boucle (~30 s) : s'il est récent, le bot tourne
        "bot_actif": age is not None and age < 180,
        "etat_modifie_il_y_a_s": age,
        "seuil_value": cfg.get("seuil_value", 0.05),
        "ligues": cfg.get("ligues", ["F1"]),
        "en_attente_site": lire_json(F_PRONOS_SITE, []),
        # matchs des compétitions hors modèle (coupes, Europe, autres championnats) : sans probabilités
        "autres_matchs": VEILLE.extras_a_venir() if VEILLE else [],
        "competitions": competitions_suivies(etat, cfg),
        # entraînement : corrections apprises par type de pari, réussite des paris conseillés, avis du chat
        "calibration": etat.get("calibration") or {},
        "suivi_conseils": etat.get("suivi_conseils") or {},
        "test_conseils": etat.get("test_conseils"),
        "suivi_surs": etat.get("suivi_surs") or {},
        "test_surs": etat.get("test_surs"),
        "suivi_joueurs": etat.get("suivi_joueurs") or {},
        "suivi_audacieux": etat.get("suivi_audacieux") or {},
        "meta": etat.get("meta"),
        "bilan_avis": chat.bilan_avis(DOSSIER, etat.get("historique") or []),
    }


def reglages_paris():
    return lire_json(os.path.join(DOSSIER, "reglages_paris.json"), {})


NOMS_FD = {"E0": "Premier League", "SP1": "Liga", "I1": "Serie A", "D1": "Bundesliga", "F1": "Ligue 1",
           "T1": "Süper Lig (Turquie)", "P1": "Liga Portugal", "N1": "Eredivisie (Pays-Bas)", "B1": "Pro League (Belgique)"}


def competitions_suivies(etat, cfg):
    """Toutes les compétitions suivies, même sans match à venir (pour que le site les liste)."""
    try:
        import calendrier
        sources = etat.get("sources_calendrier") or {}
        out = []
        for slug, info in calendrier.COMPETITIONS.items():
            s = sources.get(info["nom"]) or {}
            out.append({"nom": info["nom"], "type": info["type"], "jours": s.get("jours"),
                        "ok": s.get("ok", True) if isinstance(s, dict) else True})
        noms = {c["nom"] for c in out}
        for code in cfg.get("ligues", []):
            if NOMS_FD.get(code) and NOMS_FD[code] not in noms:
                out.append({"nom": NOMS_FD[code], "type": "ligue", "jours": 10, "ok": True})
        for nom in calendrier.NON_DISPONIBLES:
            out.append({"nom": nom, "type": "coupe", "jours": None, "ok": False, "non_disponible": True})
        return out
    except Exception:
        return []


def trouver_match(id_match):
    etat = lire_json(F_ETAT, {})
    return next((m for m in (etat.get("a_venir") or {}).values() if m.get("id") == id_match), None)


class Gestion(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def repondre(self, code, corps, type_="application/json; charset=utf-8"):
        if isinstance(corps, (dict, list)):
            corps = json.dumps(corps, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corps)

    def do_GET(self):
        chemin = self.path.split("?")[0]
        if chemin == "/api/etat":
            return self.repondre(200, etat_public())
        if chemin == "/api/paries":
            return self.repondre(200, {"paries": sorted(lire_json(F_PARIES, {}))})
        if chemin == "/api/selections":
            return self.repondre(200, {"envoyes": sorted(lire_json(F_ENVOYES, {}))})
        if chemin == "/api/veille":
            return self.repondre(200, VEILLE.public() if VEILLE else {"matchs": {}, "statut": "arrêtée"})
        if chemin == "/":
            chemin = "/index.html"
        fichier = os.path.realpath(os.path.join(SITE, chemin.lstrip("/")))
        if not fichier.startswith(os.path.realpath(SITE) + os.sep) or not os.path.isfile(fichier):
            fichier = os.path.join(SITE, "index.html")
        if not os.path.isfile(fichier):
            return self.repondre(500, "Site introuvable : le dossier site/dist manque.".encode("utf-8"),
                                 "text/plain; charset=utf-8")
        with open(fichier, "rb") as f:
            contenu = f.read()
        self.repondre(200, contenu, mimetypes.guess_type(fichier)[0] or "application/octet-stream")

    def selection(self):
        """Sélection de pronos validée sur le site : déposée pour le bot du canal, qui la publie sur Telegram."""
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 50000)
            d = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            pronos, cles = [], []
            for x in (d.get("pronos") or [])[:20]:
                match, pari = str(x.get("match") or "").strip()[:120], str(x.get("pari") or "").strip()[:200]
                if not match or not pari:
                    continue
                try:
                    cote = round(float(str(x.get("cote") or "").replace(",", ".")), 2) or None
                except ValueError:
                    cote = None
                if x.get("k"):
                    cles.append(str(x["k"])[:200])
                pronos.append({"match": match, "pari": pari, "cote": cote if cote and cote > 1 else None,
                               "coup_envoi": str(x.get("coup_envoi") or "")[:16] or None,
                               "competition": str(x.get("competition") or "")[:60] or None})
            titre = str(d.get("titre") or "").strip()[:80]
            texte = str(d.get("texte") or "").strip()[:3500]  # message tel que validé (et modifié) sur le site
        except Exception:
            return self.repondre(400, {"erreur": "Demande invalide."})
        if not pronos:
            return self.repondre(400, {"erreur": "Aucun prono dans la sélection."})
        os.makedirs(D_SELECTIONS, exist_ok=True)
        nom = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        tmp = os.path.join(D_SELECTIONS, f".{nom}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"titre": titre, "texte": texte, "pronos": pronos, "cree": datetime.now().strftime("%Y-%m-%d %H:%M")}, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(D_SELECTIONS, f"{nom}.json"))
        with VERROU:  # pour que les pronos publiés restent cochés sur le site (chez les deux associés)
            env = lire_json(F_ENVOYES, {})
            env.update({k: datetime.now().strftime("%Y-%m-%d %H:%M") for k in cles})
            limite = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
            env = {k: v for k, v in env.items() if v >= limite}
            with open(F_ENVOYES + ".tmp", "w", encoding="utf-8") as f:
                json.dump(env, f, ensure_ascii=False)
            os.replace(F_ENVOYES + ".tmp", F_ENVOYES)
        return self.repondre(200, {"ok": True, "n": len(pronos)})

    def do_POST(self):
        # refuse les requêtes venant d'autres sites ouverts dans le navigateur
        origine = self.headers.get("Origin")
        meme_site = origine and origine.split("://", 1)[-1] == (self.headers.get("X-Forwarded-Host") or "").split(",")[0].strip()
        if origine and not meme_site and not origine.startswith(("http://localhost:", "http://127.0.0.1:")):
            return self.repondre(403, {"erreur": "Origine refusée."})
        if self.path == "/api/selection":
            return self.selection()
        if self.path == "/api/parie":
            try:
                n = min(int(self.headers.get("Content-Length") or 0), 2000)
                d = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                cle, on = str(d.get("cle") or "")[:200], bool(d.get("parie"))
            except Exception:
                return self.repondre(400, {"erreur": "Demande invalide."})
            if not cle:
                return self.repondre(400, {"erreur": "Match manquant."})
            with VERROU:
                p = lire_json(F_PARIES, {})
                if on:
                    p[cle] = datetime.now().strftime("%Y-%m-%d %H:%M")
                else:
                    p.pop(cle, None)
                # on oublie les matchs cochés il y a plus de 60 jours
                limite = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d %H:%M")
                p = {k: v for k, v in p.items() if v >= limite}
                tmp = F_PARIES + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(p, f, ensure_ascii=False)
                os.replace(tmp, F_PARIES)
            return self.repondre(200, {"paries": sorted(p)})
        if self.path == "/api/chat":
            try:
                n = min(int(self.headers.get("Content-Length") or 0), 10000)
                d = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                question = str(d.get("message") or "").strip()[:500]
                nom = str(d.get("nom") or "").strip()[:30]
            except Exception:
                return self.repondre(400, {"erreur": "Demande invalide."})
            try:
                with VERROU:
                    rep = chat.traiter(question, nom, lire_json(F_ETAT, {}), reglages_paris(), DOSSIER,
                                       lire_json(F_CONFIG, {}))
            except Exception as ex:
                log("Chat : erreur", ex)
                return self.repondre(500, {"erreur": "Le chat a eu un problème, réessaie."})
            if rep.get("avis"):
                log(f"Avis du chat : {nom} -> {rep['avis']['libelle']} ({rep['avis']['match']})")
            rep.pop("avis", None)
            return self.repondre(200, rep)
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 10000)
            d = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            id_match = int(d.get("id"))
            nom = str(d.get("nom") or "").strip()[:30]
        except Exception:
            return self.repondre(400, {"erreur": "Demande invalide."})
        if not nom:
            return self.repondre(400, {"erreur": "Indique ton prénom."})
        m = trouver_match(id_match)
        if not m:
            return self.repondre(404, {"erreur": "Match introuvable ou déjà joué."})
        try:
            if datetime.fromisoformat(m["coup_envoi"]) <= datetime.now():
                return self.repondre(400, {"erreur": "Trop tard, le match a commencé."})
        except Exception:
            pass
        demande = {"id": id_match, "nom": nom, "quand": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        if self.path == "/api/prono":
            try:
                issue = int(d.get("issue"))
                conf = max(1, min(5, int(d.get("confiance", 3))))
            except Exception:
                return self.repondre(400, {"erreur": "Issue invalide."})
            if issue not in (0, 1, 2):
                return self.repondre(400, {"erreur": "Issue invalide (1, N ou 2)."})
            demande.update({"action": "prono", "issue": issue, "confiance": conf})
            texte = "Prono enregistré. Le bot l'intègre à son prochain tour (moins d'une minute s'il tourne)."
        elif self.path == "/api/annuler":
            demande["action"] = "annuler"
            texte = "Demande de retrait enregistrée."
        else:
            return self.repondre(404, {"erreur": "Inconnu."})
        with VERROU:
            liste = lire_json(F_PRONOS_SITE, [])
            # un seul prono en attente par personne et par match : le dernier compte
            liste = [x for x in liste if not (x.get("id") == id_match and str(x.get("nom", "")).lower() == nom.lower())]
            liste.append(demande)
            ecrire_json(F_PRONOS_SITE, liste)
        self.repondre(200, {"message": texte})


def main():
    global VEILLE
    if not os.path.isdir(SITE):
        sys.exit("Le dossier site/dist est introuvable.")
    try:
        serveur = ThreadingHTTPServer(("127.0.0.1", PORT), Gestion)
    except OSError:
        print(f"Le site semble déjà ouvert : http://localhost:{PORT}")
        webbrowser.open(f"http://localhost:{PORT}")
        return
    url = f"http://localhost:{PORT}"
    VEILLE = module_veille.Veille(DOSSIER, log=log)
    if "--sans-veille" not in sys.argv:
        VEILLE.demarrer()
    print(f"🌐 Site AvisFoot : {url}")
    print("   Laisse cette fenêtre ouverte tant que tu utilises le site (Ctrl+C pour arrêter).")
    if "--sans-navigateur" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print("\nSite arrêté.")


if __name__ == "__main__":
    main()
