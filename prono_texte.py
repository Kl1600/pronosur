"""
Comprend un prono écrit en français libre, par exemple :
  "/prono je pense par rapport à deux amis à moi que le psg gagne 2-0 avec dembele buteur"
  "/prono nul entre Lyon et Monaco, 1-1"
  "/prono l'OM perd à Lens, je suis sûr"
"""
import re
import unicodedata

SURNOMS = {
    "psg": "Paris SG", "paris sg": "Paris SG", "paris saint germain": "Paris SG",
    "paris fc": "Paris FC", "pfc": "Paris FC",
    "om": "Marseille", "olympique de marseille": "Marseille", "marseille": "Marseille",
    "ol": "Lyon", "olympique lyonnais": "Lyon", "lyon": "Lyon",
    "losc": "Lille", "lille": "Lille",
    "asse": "St Etienne", "saint etienne": "St Etienne", "st etienne": "St Etienne", "sainte": "St Etienne",
    "asm": "Monaco", "monaco": "Monaco",
    "rcl": "Lens", "lens": "Lens",
    "ogcn": "Nice", "nice": "Nice",
    "tfc": "Toulouse", "toulouse": "Toulouse",
    "hac": "Le Havre", "le havre": "Le Havre", "havre": "Le Havre",
    "sco": "Angers", "angers": "Angers",
    "fcl": "Lorient", "lorient": "Lorient",
    "aja": "Auxerre", "auxerre": "Auxerre",
    "srfc": "Rennes", "rennes": "Rennes", "stade rennais": "Rennes",
    "fcn": "Nantes", "nantes": "Nantes",
    "rcsa": "Strasbourg", "strasbourg": "Strasbourg",
    "estac": "Troyes", "troyes": "Troyes",
    "brest": "Brest", "sb29": "Brest",
    "reims": "Reims", "metz": "Metz", "montpellier": "Montpellier", "mhsc": "Montpellier",
    "le mans": "Le Mans", "caen": "Caen", "bordeaux": "Bordeaux", "girondins": "Bordeaux",
}
NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
           "huit": 8, "neuf": 9, "dix": 10}


def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9: -]", " ", s.replace("-", " - ")).replace("'", " ")


def trouver_equipes(texte, equipes_connues):
    """Renvoie les équipes citées, dans l'ordre d'apparition."""
    t = " " + norm(texte) + " "
    dico = dict(SURNOMS)
    for e in equipes_connues:
        dico.setdefault(norm(e).strip(), e)
    trouves = []
    pris = [False] * len(t)
    for alias in sorted(dico, key=len, reverse=True):
        for mt in re.finditer(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", t):
            if any(pris[mt.start():mt.end()]):
                continue
            for i in range(mt.start(), mt.end()):
                pris[i] = True
            if dico[alias] not in [x[1] for x in trouves]:
                trouves.append((mt.start(), dico[alias]))
    return [e for _, e in sorted(trouves)]


def analyser(texte, equipes_connues):
    t = norm(texte)
    r = {"equipes": trouver_equipes(texte, equipes_connues), "sens": None, "score": None,
         "buteur": None, "confiance": 3, "nb_avis": 1}

    # score "2-0", "2 0", "2:0", "2 a 0"
    m = re.search(r"(?<!\d)(\d{1,2})\s*(?:-|:|a|à)\s*(\d{1,2})(?!\d)", t)
    if m:
        r["score"] = (int(m.group(1)), int(m.group(2)))

    # sens du prono pour la 1re équipe citée
    if re.search(r"\b(match )?nul\b|\begalite\b|\bx\b", t):
        r["sens"] = "nul"
    elif re.search(r"\b(perd|perdre|perdent|defaite|tombe|chute)\b", t):
        r["sens"] = "perd"
    elif re.search(r"\b(gagne|gagner|gagnent|victoire|bat|battre|l emporte|s impose|passe|win)\b", t):
        r["sens"] = "gagne"
    elif r["score"]:
        a, b = r["score"]
        r["sens"] = "nul" if a == b else "gagne" if a > b else "perd"
    if r["score"] and r["sens"] == "gagne" and r["score"][0] < r["score"][1]:
        r["score"] = (r["score"][1], r["score"][0])   # "le PSG gagne 0-2" -> 2-0 pour le PSG

    # buteur : "avec dembele buteur", "dembele buteur", "but de dembele", "dembele marque"
    for motif in (r"avec ([a-z][a-z ]{1,25}?) (?:buteur|qui marque|qui score)",
                  r"([a-z][a-z]{2,20}) (?:buteur|marque|scorer|score)\b",
                  r"(?:but de|buteur ?:?) ([a-z][a-z]{2,20})"):
        mb = re.search(motif, t)
        if mb:
            nom = mb.group(1).strip().split()[-1]
            if nom not in {"le", "la", "un", "avec", "qui", "et", "je", "il"}:
                r["buteur"] = nom.capitalize()
                break

    # confiance
    mc = re.search(r"confiance\s*(\d)", t)
    if mc:
        r["confiance"] = max(1, min(5, int(mc.group(1))))
    elif re.search(r"\b(sur a 100|certain|sans doute possible|obligatoire|banco)\b", t) or re.search(r"\bsur\b(?! la| le| les)", t):
        r["confiance"] = 5
    elif re.search(r"\b(tres probable|largement|facile|facilement)\b", t):
        r["confiance"] = 4
    elif re.search(r"\b(peut etre|hesite|pas sur|risque|petit|coup de poker)\b", t):
        r["confiance"] = 2

    # nombre d'avis : "par rapport à deux amis", "avec 2 potes", "on est 3"
    ma = re.search(r"(\d+|" + "|".join(NOMBRES) + r") (?:amis?|potes?|copains?|proches?|personnes?)", t)
    if ma:
        n = ma.group(1)
        r["nb_avis"] = 1 + (int(n) if n.isdigit() else NOMBRES[n])
    mo = re.search(r"on est (\d+|" + "|".join(NOMBRES) + r")", t)
    if mo:
        n = mo.group(1)
        r["nb_avis"] = int(n) if n.isdigit() else NOMBRES[n]
    r["nb_avis"] = min(r["nb_avis"], 10)
    return r


def appliquer_au_match(r, dom, ext):
    """Traduit le prono (exprimé pour l'équipe citée) en issue 0/1/2 et score dom-ext."""
    if not r["equipes"] or r["sens"] is None:
        return None
    cible = r["equipes"][0]
    if cible not in (dom, ext):
        cible = next((e for e in r["equipes"] if e in (dom, ext)), None)
        if cible is None:
            return None
    est_dom = cible == dom
    if r["sens"] == "nul":
        issue = 1
    elif (r["sens"] == "gagne") == est_dom:
        issue = 0
    else:
        issue = 2
    score = None
    if r["score"]:
        a, b = r["score"]                      # a = buts de l'équipe citée
        if r["sens"] == "perd" and a > b:
            a, b = b, a
        score = (a, b) if est_dom else (b, a)
    return {"issue": issue, "score": score}


if __name__ == "__main__":
    eq = ["Paris SG", "Monaco", "Lyon", "Marseille", "Lens", "Paris FC"]
    for s in ["je pense par rapport à deux amis à moi que le psg gagne 2-0 avec dembele buteur",
              "nul entre Lyon et Monaco, 1-1", "l'OM perd à Lens, je suis sûr", "Paris FC 1-3 Lyon",
              "Monaco s'impose 0-2 confiance 4", "on est 3 à dire que Lens gagne"]:
        r = analyser(s, eq)
        print(s, "\n  ->", r, appliquer_au_match(r, "Paris SG", "Monaco") if "psg" in s.lower() else "")
