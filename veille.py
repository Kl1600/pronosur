"""
Veille des pronostics et des compositions pour le site (tourne dans serveur_site.py).

Toutes les minutes, pour les matchs des 48 prochaines heures (calendrier du bot + calendrier ESPN) :
  - cherche les articles de pronostics publiés (Google Actualités : presse, sites de pronos…)
  - cherche les compos probables / officielles et l'annonce des matchs
  - essaie de lire dans le titre le prono donné (1, N, 2) quand il y est écrit
Quand un match est terminé, chaque source est notée (a-t-elle eu raison ?) : on mesure ainsi
sa fiabilité réelle au fil du temps (fichier fiabilite_sources.json).
"""
import json
import os
import re
import threading
import time
import traceback
from datetime import datetime, timedelta

import actu
import calendrier

try:
    from prono_texte import SURNOMS
except Exception:  # pragma: no cover
    SURNOMS = {}

LIGUES_FR = {"Ligue 1", "Ligue 2", "Coupe de France", "Trophée des champions"}
HORIZON_H = 48
REQUETES_PAR_MINUTE = 5


def _lire(chemin, defaut):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defaut


def _ecrire(chemin, d):
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, chemin)


# ------------------------------------------------------------------ lecture du prono dans un titre
def _positions(t, equipe, autre):
    """Positions (dans le titre normalisé) où l'équipe est citée, sans les mots communs aux deux équipes."""
    def tous(e):
        return actu._mots_cles(e) | {k for k, v in SURNOMS.items() if v == e}
    mots = tous(equipe) - tous(autre)
    pos = []
    for m in mots:
        for x in re.finditer(rf"\b{re.escape(m)}\b", t):
            pos.append(x.start())
    return sorted(pos)


def lire_choix(titre, dom, ext):
    """Renvoie {"choix": 0/1/2 ou None, "marche": "1N2"/"buts"/None, "libelle": str} d'après le titre."""
    t = actu._norm(titre).replace("’", "'")
    pd_, pe = _positions(t, dom, ext), _positions(t, ext, dom)
    res = {"choix": None, "marche": None, "libelle": ""}

    def equipe_proche(p, apres=True, portee=45):
        cands = [(x - p if apres else p - x, i) for i, ps in ((0, pd_), (2, pe)) for x in ps
                 if (0 <= x - p <= portee if apres else 0 <= p - x <= portee)]
        return min(cands)[1] if cands else None

    # 1. victoire / défaite explicite
    for mt in re.finditer(r"\b(victoire|succes|qualification|win for|victory for)\b", t):
        e = equipe_proche(mt.end())
        if e is not None:
            res.update(choix=e, marche="1N2")
            break
    if res["choix"] is None:
        for mt in re.finditer(r"\b(gagne|gagner|s'impose|s impose|l'emporte|l emporte|bat |vainqueur|to win|to beat|wins|beats|se qualifie)\b", t):
            e = equipe_proche(mt.start(), apres=False)
            if e is not None:
                res.update(choix=e, marche="1N2")
                break
    # 2. nul
    if res["choix"] is None and re.search(r"\b(match nul|nul\b|partage des points|se neutralis|draw\b)", t):
        res.update(choix=1, marche="1N2")
    # 3. score annoncé "2-1" quand les deux équipes sont citées dans l'ordre
    if res["choix"] is None and pd_ and pe:
        sc = re.compile(r"(?<!\d)(\d)\s*[-–: ]\s*(\d)(?!\d)").search(t, max(pd_[0], pe[0]))
        if sc:
            a, b = int(sc.group(1)), int(sc.group(2))
            if pd_[0] > pe[0]:
                a, b = b, a
            res.update(choix=0 if a > b else 1 if a == b else 2, marche="1N2")
    # 4. autres paris (buts)
    if res["choix"] is None and re.search(r"(deux equipes marquent|btts|both teams to score|plus de \d|moins de \d|over \d|under \d)", t):
        res["marche"] = "buts"
    noms = {0: f"Victoire {dom}", 1: "Match nul", 2: f"Victoire {ext}"}
    if res["choix"] is not None:
        res["libelle"] = noms[res["choix"]]
    elif res["marche"] == "buts":
        res["libelle"] = "Pari sur les buts"
    return res


# ------------------------------------------------------------------ veille
class Veille:
    def __init__(self, dossier, log=print):
        self.dossier = dossier
        self.f_etat = os.path.join(dossier, "etat.json")
        self.f_veille = os.path.join(dossier, "veille_site.json")
        self.f_fiab = os.path.join(dossier, "fiabilite_sources.json")
        self.f_cal = os.path.join(dossier, "calendrier_site.json")
        self.log = log
        self.verrou = threading.Lock()
        self.donnees = _lire(self.f_veille, {"matchs": {}, "maj": None})
        self.fiab = _lire(self.f_fiab, {})
        cal = _lire(self.f_cal, {"matchs": [], "maj": 0, "sources": {}})
        self.extras, self.maj_cal, self.sources_cal = cal.get("matchs", []), cal.get("maj", 0), cal.get("sources", {})
        self.pause_jusqua = 0
        self.statut = "démarrage"

    # -- calendrier complémentaire
    def maj_calendrier(self):
        # le calendrier des coupes est maintenant géré par le bot (bot.maj_coupes) : rien à faire ici
        return
        if time.time() - self.maj_cal < 2 * 3600:
            return
        ms = calendrier.tous_les_matchs(7)
        self.extras, self.maj_cal, self.sources_cal = ms, time.time(), dict(calendrier.etat_sources)
        _ecrire(self.f_cal, {"matchs": ms, "maj": self.maj_cal, "sources": self.sources_cal})
        self.log(f"Calendrier complémentaire : {len(ms)} matchs (coupes, Europe, autres championnats)")

    def extras_a_venir(self):
        return []  # les coupes sont dans etat.json (ajoutées par le bot)
        maintenant = datetime.now().strftime("%Y-%m-%d %H:%M")
        return [m for m in self.extras if m["coup_envoi"] > maintenant]

    # -- choix des matchs à rafraîchir
    def _a_rafraichir(self, etat):
        now = datetime.now()
        cibles = []
        for m in list((etat.get("a_venir") or {}).values()) + self.extras_a_venir():
            try:
                ke = datetime.fromisoformat(m["coup_envoi"])
            except Exception:
                continue
            reste_h = (ke - now).total_seconds() / 3600
            if reste_h < -0.25 or reste_h > HORIZON_H:
                continue
            info = self.donnees["matchs"].get(m["cle"], {})
            intervalle = 30 if reste_h < 6 else 120 if reste_h < 24 else 360  # minutes
            age = (time.time() - info.get("maj_ts", 0)) / 60
            if age >= intervalle:
                cibles.append((age / intervalle, -reste_h, m))
        cibles.sort(key=lambda c: (-c[0], -c[1]))
        return [c[2] for c in cibles]

    def _chercher(self, m):
        dom, ext = actu.ALIAS.get(m["dom"], m["dom"]), actu.ALIAS.get(m["ext"], m["ext"])
        fr = m.get("ligue") in LIGUES_FR
        req = 0
        articles = actu.google_actu(f"pronostic {dom} {ext}", jours=4, ttl=600); req += 1
        if not fr:
            articles += [dict(a, langue="en") for a in actu.google_actu(f"{dom} vs {ext} prediction", jours=4, langue="en", ttl=600)]
            req += 1
        compos = actu.google_actu(f"{dom} {ext} compo OR composition OR \"groupe convoqué\"", jours=3, ttl=600); req += 1
        if not fr:
            compos += actu.google_actu(f"{dom} {ext} team news OR lineup", jours=3, langue="en", ttl=600); req += 1

        def garder(items, verifier_les_deux):
            vus, out = set(), []
            for a in sorted(items, key=lambda x: x["date"], reverse=True):
                k = actu._norm(a["titre"])[:70]
                c1, c2 = actu._concerne(a["titre"], m["dom"]), actu._concerne(a["titre"], m["ext"])
                if k in vus or not (c1 and c2 if verifier_les_deux else c1 or c2):
                    continue
                vus.add(k)
                out.append({"titre": a["titre"], "source": a["source"], "lien": a["lien"],
                            "date": a["date"].strftime("%Y-%m-%d %H:%M"), "langue": a.get("langue", "fr")})
            return out

        pronos = garder(articles, True)[:15]
        for p in pronos:
            p.update(lire_choix(p["titre"], m["dom"], m["ext"]))
        return {"pronos": pronos, "compos": garder(compos, False)[:8], "maj_ts": time.time(),
                "maj": datetime.now().strftime("%Y-%m-%d %H:%M"), "coup_envoi": m["coup_envoi"],
                "dom": m["dom"], "ext": m["ext"], "ligue": m.get("ligue")}, req

    # -- notation des sources quand le match est terminé
    def noter(self, etat):
        termines = {h["cle"]: h for h in etat.get("historique", []) if h.get("resultat") is not None}
        change = False
        for cle, info in self.donnees["matchs"].items():
            if info.get("note") or cle not in termines:
                continue
            r = termines[cle]["resultat"]
            for p in info.get("pronos", []):
                if p.get("choix") is None:
                    continue
                s = self.fiab.setdefault(p["source"], {"n": 0, "ok": 0})
                s["n"] += 1
                s["ok"] += int(p["choix"] == r)
            info["note"] = True
            info["resultat"] = r
            change = True
        if change:
            _ecrire(self.f_fiab, self.fiab)
        # on oublie les matchs passés depuis plus de 4 jours
        limite = (datetime.now() - timedelta(days=4)).strftime("%Y-%m-%d %H:%M")
        for cle in [c for c, i in self.donnees["matchs"].items() if i.get("coup_envoi", "") < limite]:
            self.donnees["matchs"].pop(cle)

    def cycle(self):
        etat = _lire(self.f_etat, {})
        try:
            self.maj_calendrier()
        except Exception as ex:
            self.log("Calendrier complémentaire indisponible :", ex)
        self.noter(etat)
        if time.time() < self.pause_jusqua:
            self.statut = "en pause (Google Actualités limite les requêtes)"
            return
        budget = REQUETES_PAR_MINUTE
        for m in self._a_rafraichir(etat):
            if budget <= 0:
                break
            info, req = self._chercher(m)
            budget -= req
            if str(actu.etat_flux.get("Google Actualités", "ok")).startswith("erreur"):
                self.pause_jusqua = time.time() + 15 * 60
                self.log("Google Actualités ne répond plus : pause de 15 minutes.", actu.etat_flux.get("Google Actualités"))
                break
            with self.verrou:
                ancien = self.donnees["matchs"].get(m["cle"], {})
                # on garde les articles déjà vus (ils peuvent sortir des résultats de recherche)
                deja = {p["lien"] for p in info["pronos"]}
                info["pronos"] += [p for p in ancien.get("pronos", []) if p["lien"] not in deja][: max(0, 20 - len(info["pronos"]))]
                self.donnees["matchs"][m["cle"]] = info
            time.sleep(1)
        self.donnees["maj"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.statut = "active"
        with self.verrou:
            _ecrire(self.f_veille, self.donnees)

    def boucle(self):
        while True:
            try:
                self.cycle()
            except Exception:
                self.log("Erreur de veille :", traceback.format_exc())
            time.sleep(60)

    def demarrer(self):
        threading.Thread(target=self.boucle, daemon=True).start()

    def public(self):
        with self.verrou:
            return {"matchs": self.donnees.get("matchs", {}), "maj": self.donnees.get("maj"),
                    "statut": self.statut, "fiabilite": self.fiab, "sources_calendrier": self.sources_cal,
                    "sources_actu": dict(actu.etat_flux)}
