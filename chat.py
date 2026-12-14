"""
Assistant du site : on lui demande « sur quel match parier ce soir ? », « et le PSG ? », et on peut
lui donner son avis (« je pense que Lens gagne », « les deux vont marquer »).

- Les réponses viennent des calculs du bot (etat.json) : pas d'invention.
- Un avis 1 / N / 2 devient un prono (pronos_site.json) : le bot l'intègre et apprend tout seul
  quel poids donner à vos pronos.
- Tous les avis sont gardés dans avis_chat.json, notés gagné / perdu à la fin du match, et comparés au bot.
- Si une question n'est pas comprise et qu'une clé IA existe, l'IA répond à partir des mêmes données.

Compatible Python 3.9.
"""
import json
import os
import re
import urllib.request
from datetime import datetime, timedelta

import paris
from equipes import norm

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
ISSUES = ["1", "N", "2"]
AVIS = re.compile(r"\b(je pense|je crois|je sens|je mise|je parie|je joue|je vois|pour moi|mon avis|a mon avis|"
                  r"selon moi|moi je|j ai l intuition|je le sens|je prends|je prend)\b")
MOTS_COURANTS = {"le", "la", "les", "de", "du", "des", "et", "ou", "un", "une", "match", "ce", "soir", "ca", "va",
                 "gagne", "gagner", "nul", "plus", "moins", "buts", "but", "pour", "moi", "je", "pense", "sur",
                 "quel", "quoi", "parier", "demain", "il", "y", "a", "en", "au", "aux", "que", "qui", "est", "pas"}
SURNOMS = {"psg": "paris sg", "om": "marseille", "ol": "lyon", "losc": "lille", "asse": "st etienne",
           "barca": "barcelona", "real": "real madrid", "atletico": "ath madrid", "city": "man city",
           "united": "man united", "spurs": "tottenham", "inter": "inter", "juve": "juventus", "bayern": "bayern munich",
           "bvb": "dortmund", "forest": "nott m forest", "villa": "aston villa", "palace": "crystal palace"}


def heure(m):
    return m["coup_envoi"][11:16].replace(":", "h")


def jour_txt(m, maintenant):
    d = datetime.fromisoformat(m["coup_envoi"]).date()
    if d == maintenant.date():
        return "ce soir" if m["coup_envoi"][11:13] >= "17" else "aujourd'hui"
    if d == maintenant.date() + timedelta(days=1):
        return "demain"
    return JOURS[d.weekday()] + " " + d.strftime("%d/%m")


def pct(p):
    return f"{round(p * 100)} %"


# ------------------------------------------------------------------ données
def matchs_a_venir(etat, maintenant):
    out = []
    for m in (etat.get("a_venir") or {}).values():
        try:
            if datetime.fromisoformat(m["coup_envoi"]) > maintenant - timedelta(minutes=5) and m.get("p_finale"):
                out.append(m)
        except Exception:
            continue
    return sorted(out, key=lambda m: m["coup_envoi"])


def conseil_de(m, reglages):
    c = m.get("conseil")
    if c:
        return c
    try:
        return paris.conseil(m, reglages)
    except Exception:
        return None


def fenetre(q, maintenant):
    """Période demandée : (début, fin, mots) ou None."""
    aujourdhui = datetime.combine(maintenant.date(), datetime.min.time())
    if "ce soir" in q or "cette nuit" in q:
        return max(maintenant, aujourdhui + timedelta(hours=17)), aujourdhui + timedelta(days=1, hours=4), "ce soir"
    if "aujourd" in q or "today" in q:
        return maintenant, aujourdhui + timedelta(days=1, hours=4), "aujourd'hui"
    if "apres demain" in q:
        return aujourdhui + timedelta(days=2), aujourdhui + timedelta(days=3), "après-demain"
    if "demain" in q:
        return aujourdhui + timedelta(days=1), aujourdhui + timedelta(days=2), "demain"
    if "week end" in q or "weekend" in q:
        d = (4 - maintenant.weekday()) % 7  # vendredi
        debut = aujourdhui + timedelta(days=d, hours=17)
        return max(maintenant, debut), debut + timedelta(days=3), "ce week-end"
    if "semaine" in q:
        return maintenant, aujourdhui + timedelta(days=7), "cette semaine"
    for i, j in enumerate(JOURS):
        if re.search(r"\b" + j + r"\b", q):
            d = (i - maintenant.weekday()) % 7
            return aujourdhui + timedelta(days=d), aujourdhui + timedelta(days=d + 1), j
    return None


def trouver_equipes(q, matchs):
    """Matchs dont une équipe est citée dans la question, avec le côté cité : [(match, 'dom'|'ext', position)]."""
    trouves = []
    for alias, nom in SURNOMS.items():
        q = re.sub(r"\b" + alias + r"\b", " " + nom + " ", q)
    for m in matchs:
        for cote in ("dom", "ext"):
            n = norm(m[cote])
            mots = [x for x in n.split() if len(x) >= 3 and x not in MOTS_COURANTS]
            pos = -1
            if re.search(r"\b" + re.escape(n) + r"\b", q):
                pos = q.find(n)
            else:
                for x in mots:
                    r = re.search(r"\b" + re.escape(x) + r"\b", q)
                    if r:
                        pos = r.start()
                        break
            if pos >= 0:
                trouves.append((m, cote, pos))
    return trouves


# ------------------------------------------------------------------ avis
def lire_avis(pari_q, m, cote_cite):
    """Le pari que décrit l'avis : (cle, libellé) ou None."""
    D, E = m["dom"], m["ext"]
    autre = "ext" if cote_cite == "dom" else "dom"
    nom = lambda c: D if c == "dom" else E
    if re.search(r"\b(pas les deux|une seule equipe|un des deux ne marque|clean sheet|aucun but)\b", pari_q):
        return "btts_non", "Une équipe au moins ne marque pas"
    if re.search(r"\b(les deux (equipes )?(vont )?marque|btts|deux equipes marquent)", pari_q):
        return "btts_oui", "Les deux équipes marquent"
    r = re.search(r"\b(plus|moins|over|under)\s*(de\s*)?([0-4])\s?5\b", pari_q)
    if r:
        n = int(r.group(3))
        if r.group(1) in ("plus", "over", "+"):
            return f"plus_{n}", f"Plus de {n},5 buts"
        return f"moins_{n}", f"Moins de {n},5 buts"
    if re.search(r"\b(beaucoup de buts|festival|match ouvert)\b", pari_q):
        return "plus_2", "Plus de 2,5 buts"
    if re.search(r"\b(peu de buts|match ferme|serre)\b", pari_q):
        return "moins_2", "Moins de 2,5 buts"
    if cote_cite and re.search(r"\bou (le )?(match )?nul\b|\bne perd pas\b|\bpas perdre\b", pari_q):
        return f"dc_{cote_cite}", f"{nom(cote_cite)} ou match nul"
    if re.search(r"\b(match nul|nul|egalite|1 1|0 0|2 2)\b", pari_q):
        return "nul", "Match nul"
    if cote_cite:
        if re.search(r"\b(perd|perdre|va perdre|chute|tombe)\b", pari_q):
            return f"v_{autre}", f"Victoire {nom(autre)}"
        return f"v_{cote_cite}", f"Victoire {nom(cote_cite)}"
    return None


def avis_du_bot(m, cle, reglages):
    """Probabilité que le bot donne au pari de l'avis."""
    ba = m.get("buts_attendus_ajustes") or m.get("buts_attendus")
    total = (ba[0] + ba[1]) if ba else 2.7
    ms = paris.marches(m["p_finale"], total, m["dom"], m["ext"])
    p1, pN, p2 = m["p_finale"]
    extra = {"dc_dom": p1 + pN, "dc_ext": p2 + pN}
    for x in ms:
        if x["cle"] == cle:
            return paris.appliquer(x["p"], (reglages or {}).get(x["groupe"]))
    if cle in extra:
        return paris.appliquer(extra[cle], (reglages or {}).get("Double chance"))
    return None


# ------------------------------------------------------------------ réponses
def ligne_conseil(m, c, maintenant):
    return f"• {m['dom']} – {m['ext']} ({jour_txt(m, maintenant)} {heure(m)}) : **{c['libelle']}**, {pct(c['p'])}"


def repondre_match(m, reglages, maintenant):
    c = conseil_de(m, reglages)
    p1, pN, p2 = m["p_finale"]
    t = [f"**{m['dom']} – {m['ext']}** ({m.get('ligue', '')}, {jour_txt(m, maintenant)} {heure(m)})"]
    if c:
        t.append(f"Le pari conseillé : **{c['libelle']}** ({pct(c['p'])} de chances selon le bot).")
    t.append(f"Victoire {m['dom']} {pct(p1)} · nul {pct(pN)} · victoire {m['ext']} {pct(p2)}.")
    abs_ = [a["joueur"] for c_ in ("dom", "ext") for a in ((m.get("absents") or {}).get(c_) or [])][:3]
    if abs_:
        t.append("À savoir : " + ", ".join(abs_) + (" absent." if len(abs_) == 1 else " absents ou incertains."))
    for a in ((m.get("confrontations") or {}).get("attaquants") or []):
        ve = a.get("vs_equipe") or {}
        if ve.get("n", 0) >= 3 and ve.get("buts", 0) + ve.get("passes", 0) >= 2:
            adv = m["ext"] if a["cote"] == "dom" else m["dom"]
            t.append(f"{a['joueur']} : {ve['buts']} but(s) et {ve['passes']} passe(s) décisive(s) lors de ses {ve['n']} derniers matchs contre {adv}.")
            break
    st = ((m.get("confrontations") or {}).get("style") or {})
    for c in ("dom", "ext"):
        if st.get(c) and st[c].get("type") == "bloc bas":
            t.append(f"{m[c]} joue plutôt en bloc bas ({round(st[c]['possession'])} % de possession en moyenne).")
    hum = list((m.get("humains_detail") or {}).values())
    if hum:
        t.append("Vos pronos : " + ", ".join(f"{h.get('nom') or '?'} {ISSUES[h['issue']]}" for h in hum[:5]) + ".")
    return "\n".join(t)


def repondre_liste(matchs, reglages, maintenant, quand, n=3):
    lst = []
    for m in matchs:
        c = conseil_de(m, reglages)
        if c:
            lst.append((c["p"], m, c))
    if not lst:
        return f"Je n'ai aucun match calculé {quand}.", []
    lst.sort(key=lambda x: -x[0])
    tete = lst[:n]
    t = [f"Les paris les plus sûrs {quand}, selon le bot :"]
    t += [ligne_conseil(m, c, maintenant) for _, m, c in tete]
    if len(lst) > n:
        t.append(f"({len(lst)} matchs {quand} en tout. Demande « tous les matchs {quand} » pour la liste.)")
    return "\n".join(t), [m["id"] for _, m, _ in tete]


AIDE = ("Tu peux me demander :\n"
        "• « Sur quel match parier ce soir ? » (ou demain, ce week-end, samedi…)\n"
        "• « Et le PSG ? » ou « Lens – Lille ? » pour le pari conseillé sur un match\n"
        "• Ton avis : « je pense que Lens gagne », « pour moi les deux vont marquer à Lyon », "
        "« je sens plus de 2,5 buts sur Chelsea ». Je le garde, je le compare au bot, et on verra qui avait raison.")


def traiter(question, nom, etat, reglages, dossier, cfg=None, maintenant=None):
    """Réponse à un message : {"reponse": texte, "matchs": [ids], "avis": {...} ou absent}."""
    maintenant = maintenant or datetime.now()
    q = norm(re.sub(r"[’'`]", " ", question))
    matchs = matchs_a_venir(etat, maintenant)
    if not q:
        return {"reponse": AIDE, "matchs": []}
    if re.fullmatch(r"(aide|help|\?|salut|bonjour|hello|coucou|yo|cc|slt)( .*)?", q) and len(q) < 20:
        return {"reponse": "Salut ! " + AIDE, "matchs": []}

    cites = trouver_equipes(q, matchs)
    est_avis = bool(AVIS.search(q))

    # ---- un avis sur un match
    if est_avis and cites:
        # le match le plus proche parmi ceux cités ; le côté cité en premier dans la phrase
        premier = min(cites, key=lambda x: (x[0]["coup_envoi"], x[2]))
        m = premier[0]
        cotes = sorted([x for x in cites if x[0] is m], key=lambda x: x[2])
        cote = cotes[0][1]  # l'équipe citée en premier (« Lens gagne contre Lille » : Lens)
        pari = lire_avis(q, m, cote)
        if not pari:
            return {"reponse": f"Je n'ai pas compris ton avis sur {m['dom']} – {m['ext']}. Dis par exemple « {m['dom']} gagne », "
                               "« match nul », « les deux marquent » ou « plus de 2,5 buts ».", "matchs": [m["id"]]}
        if not nom:
            return {"reponse": "Indique ton prénom (en bas à gauche, ou dans « Filtres et prénom ») pour que je garde ton avis.",
                    "matchs": [m["id"]]}
        cle, libelle = pari
        p_bot = avis_du_bot(m, cle, reglages)
        c = conseil_de(m, reglages)
        avis = {"quand": maintenant.strftime("%Y-%m-%d %H:%M:%S"), "nom": nom, "id": m["id"], "cle_match": m["cle"],
                "match": f"{m['dom']} – {m['ext']}", "coup_envoi": m["coup_envoi"], "pari": cle, "libelle": libelle,
                "p_bot": round(p_bot, 4) if p_bot is not None else None,
                "conseil_bot": {"cle": c["cle"], "libelle": c["libelle"], "p": c["p"]} if c else None,
                "texte": question[:300]}
        enregistrer_avis(dossier, avis)
        issue = {"v_dom": 0, "nul": 1, "v_ext": 2}.get(cle)
        if issue is not None:
            ajouter_prono(dossier, m["id"], issue, nom)
        t = [f"C'est noté, {nom} : **{libelle}** sur {m['dom']} – {m['ext']}."]
        if p_bot is not None:
            if p_bot >= 0.55:
                t.append(f"Le bot est d'accord : il donne {pct(p_bot)} de chances à ce pari.")
            elif p_bot >= 0.4:
                t.append(f"Le bot est partagé : il donne {pct(p_bot)} de chances à ce pari.")
            else:
                t.append(f"Le bot n'est pas d'accord : il ne donne que {pct(p_bot)} de chances à ce pari.")
        if c and c["cle"] != cle:
            t.append(f"Son conseil à lui : {c['libelle']} ({pct(c['p'])}).")
        t.append("Je compte ton avis à la fin du match. " +
                 ("Comme c'est un prono 1 / N / 2, le bot l'intègre aussi à son calcul, avec le poids qu'il a appris pour vos pronos."
                  if issue is not None else "Si les avis du groupe s'avèrent meilleurs que le bot sur ce type de pari, on corrigera le bot."))
        return {"reponse": "\n".join(t), "matchs": [m["id"]], "avis": avis}

    # ---- question sur un match précis
    if cites:
        vus = []
        for m, _, _ in sorted(cites, key=lambda x: x[0]["coup_envoi"]):
            if m not in vus:
                vus.append(m)
        if len(vus) > 1:
            # deux équipes citées du même match : ce match
            for m in vus:
                if sum(1 for x in cites if x[0] is m) >= 2:
                    vus = [m]
                    break
        texte = "\n\n".join(repondre_match(m, reglages, maintenant) for m in vus[:2])
        return {"reponse": texte + "\n\nAucun pari n'est sûr.", "matchs": [m["id"] for m in vus[:2]]}

    # ---- quel match ? (sur une période)
    f = fenetre(q, maintenant)
    demande_liste = re.search(r"\b(conseil|conseille|conseilles|parier|pari|paris|jouer|miser|bon plan|plus sur|plus surs|"
                              r"safe|combine|matchs?|tous|programme)\b", q)
    if f or demande_liste:
        if f:
            debut, fin, quand = f
            sel = [m for m in matchs if debut <= datetime.fromisoformat(m["coup_envoi"]) < fin]
        else:
            sel = [m for m in matchs if datetime.fromisoformat(m["coup_envoi"]) < maintenant + timedelta(hours=24)]
            quand = "dans les 24 h"
            if not sel:
                sel, quand = matchs[:15], "dans les prochains jours"
        if not sel:
            prochain = matchs[0] if matchs else None
            t = f"Aucun match suivi {quand}."
            if prochain:
                t += f" Le prochain : {prochain['dom']} – {prochain['ext']} ({jour_txt(prochain, maintenant)} {heure(prochain)})."
            return {"reponse": t, "matchs": [prochain["id"]] if prochain else []}
        n = 20 if re.search(r"\b(tous|toute|liste)\b", q) else 3
        texte, ids = repondre_liste(sel, reglages, maintenant, quand, n)
        if re.search(r"\bcombine", q):
            texte += "\n\nUn combiné multiplie les risques : si chaque pari a 70 % de chances, trois ensemble n'en ont que 34 %."
        return {"reponse": texte + "\n\nAucun pari n'est sûr.", "matchs": ids}

    if est_avis:
        return {"reponse": "Sur quel match ? Cite une équipe, par exemple « je pense que Lens gagne ».", "matchs": []}

    # ---- pas compris : l'IA, si elle est disponible
    rep = repondre_ia(question, matchs, reglages, dossier, cfg or {}, maintenant)
    if rep:
        return {"reponse": rep, "matchs": [], "ia": True}
    return {"reponse": "Je n'ai pas compris. " + AIDE, "matchs": []}


# ------------------------------------------------------------------ fichiers
def enregistrer_avis(dossier, avis):
    f = os.path.join(dossier, "avis_chat.json")
    try:
        with open(f, encoding="utf-8") as h:
            liste = json.load(h)
    except Exception:
        liste = []
    liste.append(avis)
    tmp = f + ".tmp"
    with open(tmp, "w", encoding="utf-8") as h:
        json.dump(liste, h, ensure_ascii=False, indent=1)
    os.replace(tmp, f)


def ajouter_prono(dossier, id_match, issue, nom):
    """Même format que le formulaire du site : le bot le lit à son prochain tour."""
    f = os.path.join(dossier, "pronos_site.json")
    try:
        with open(f, encoding="utf-8") as h:
            liste = json.load(h)
    except Exception:
        liste = []
    liste = [x for x in liste if not (x.get("id") == id_match and str(x.get("nom", "")).lower() == nom.lower())]
    liste.append({"id": id_match, "nom": nom, "quand": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                  "action": "prono", "issue": issue, "confiance": 3})
    tmp = f + ".tmp"
    with open(tmp, "w", encoding="utf-8") as h:
        json.dump(liste, h, ensure_ascii=False, indent=1)
    os.replace(tmp, f)


def bilan_avis(dossier, historique):
    """
    Avis du chat notés avec les scores finaux : par personne, réussite de ses avis et, sur les mêmes matchs,
    réussite du conseil du bot. Sert à voir qui a raison, et à corriger le bot.
    """
    try:
        with open(os.path.join(dossier, "avis_chat.json"), encoding="utf-8") as h:
            liste = json.load(h)
    except Exception:
        return {}
    scores = {h["cle"]: h.get("score") for h in historique if h.get("score")}
    par = {}
    for a in liste:
        sc = scores.get(a.get("cle_match"))
        if not sc:
            continue
        g = paris.gagne(a["pari"], sc)
        if g is None:
            continue
        d = par.setdefault(a["nom"], {"n": 0, "gagnes": 0, "bot_n": 0, "bot_gagnes": 0, "desaccords": 0, "desaccords_gagnes": 0})
        d["n"] += 1
        d["gagnes"] += int(bool(g))
        cb = a.get("conseil_bot")
        if cb:
            gb = paris.gagne(cb["cle"], sc)
            if gb is not None:
                d["bot_n"] += 1
                d["bot_gagnes"] += int(bool(gb))
        if a.get("p_bot") is not None and a["p_bot"] < 0.45:
            d["desaccords"] += 1
            d["desaccords_gagnes"] += int(bool(g))
    return par


# ------------------------------------------------------------------ IA (facultative)
def repondre_ia(question, matchs, reglages, dossier, cfg, maintenant):
    if not cfg.get("chat_ia", True):
        return None
    chemin = os.path.join(dossier, "cle_ia.txt")
    if not os.path.exists(chemin):
        return None
    with open(chemin, encoding="utf-8") as h:
        cle = h.read().strip()
    if not cle:
        return None
    lignes = []
    for m in matchs[:40]:
        c = conseil_de(m, reglages)
        p = m["p_finale"]
        lignes.append(f"- {m['coup_envoi']} {m.get('ligue', '')} : {m['dom']} – {m['ext']} | 1/N/2 = "
                      f"{pct(p[0])}/{pct(p[1])}/{pct(p[2])}" + (f" | conseil : {c['libelle']} ({pct(c['p'])})" if c else ""))
    systeme = ("Tu es l'assistant du site AvisFoot. Tu réponds en français, simplement, en 4 phrases au plus. "
               "Tu n'utilises que les données ci-dessous (calculs du bot) : n'invente aucun chiffre ni aucune info. "
               "Si la question sort du football ou des paris sportifs, dis poliment que tu ne sais répondre qu'aux questions "
               "sur les matchs. Ne promets jamais de gain ; rappelle quand c'est utile qu'aucun pari n'est sûr. "
               f"Nous sommes le {maintenant.strftime('%d/%m/%Y %H:%M')}.\n\nMatchs à venir :\n" + "\n".join(lignes))
    try:
        body = json.dumps({"model": cfg.get("modele_ia", "claude-sonnet-5-5"), "max_tokens": 500, "system": systeme,
                           "messages": [{"role": "user", "content": question[:500]}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
            "x-api-key": cle, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=40) as r:
            rep = json.loads(r.read().decode())
        texte = "".join(b.get("text", "") for b in rep.get("content", []) if b.get("type") == "text").strip()
        return texte or None
    except Exception:
        return None
