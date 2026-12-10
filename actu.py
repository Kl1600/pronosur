"""
Récupération de l'actualité foot sur de nombreux sites, gratuitement (flux RSS) :
  - Google Actualités : agrège L'Équipe, RMC Sport, Foot Mercato, Le Parisien, So Foot,
    Maxifoot, les sites des clubs, la presse régionale, et des milliers d'autres sources
  - quelques flux directs de sites foot français
  - les articles de pronostics publiés pour chaque match (sites de pronos, presse)
Aucune clé n'est nécessaire.
"""
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120 Safari/537.36"}

# Flux directs (ceux qui ne répondent pas sont simplement ignorés)
FLUX_DIRECTS = {
    "L'Équipe": "https://dwh.lequipe.fr/api/edito/rss?path=/Football/",
    "RMC Sport": "https://rmcsport.bfmtv.com/rss/football/",
    "Foot Mercato": "https://www.footmercato.net/flux-rss",
    "Maxifoot": "https://www.maxifoot.fr/rss.xml",
    "So Foot": "https://www.sofoot.com/rss.xml",
    "Le Parisien Sport": "https://feeds.leparisien.fr/leparisien/rss/sports/football",
    "Le Figaro Football": "https://www.lefigaro.fr/rss/figaro_football.xml",
    "Le Monde Football": "https://www.lemonde.fr/football/rss_full.xml",
    "France Info Foot": "https://www.francetvinfo.fr/sports/foot.rss",
    "20 Minutes Sport": "https://www.20minutes.fr/feeds/rss-sport.xml",
    "Eurosport": "https://www.eurosport.fr/football/rss.xml",
    "Ouest-France Sport": "https://www.ouest-france.fr/rss/sport",
    "Goal France": "https://www.goal.com/feeds/fr/news",
    "Foot01": "https://www.foot01.com/rss",
    "Le 10 Sport": "https://le10sport.com/rss",
    "BBC Football": "https://feeds.bbci.co.uk/sport/football/rss.xml",
    "The Guardian Football": "https://www.theguardian.com/football/rss",
    "Sky Sports Football": "https://www.skysports.com/rss/12040",
}

# Noms courts du fichier de données -> noms utilisés dans la presse
ALIAS = {"Paris SG": "PSG", "St Etienne": "Saint-Étienne", "Marseille": "OM Marseille",
         "Lyon": "OL Lyon", "Paris FC": "Paris FC", "Le Havre": "Le Havre AC",
         "Lens": "RC Lens", "Nice": "OGC Nice", "Lille": "LOSC Lille", "Rennes": "Stade Rennais",
         "Brest": "Stade Brestois", "Lorient": "FC Lorient", "Auxerre": "AJ Auxerre",
         "Angers": "SCO Angers", "Toulouse": "Toulouse FC", "Monaco": "AS Monaco",
         "Strasbourg": "RC Strasbourg", "Nantes": "FC Nantes", "Metz": "FC Metz",
         "Le Mans": "Le Mans FC", "Troyes": "ESTAC Troyes", "Reims": "Stade de Reims"}

_cache = {}
_echecs = {}  # url -> heure du dernier échec : on ne réessaie pas avant 1 h (évite d'attendre un site en panne)
etat_flux = {}


def _get(url, ttl=3600):
    now = time.time()
    if url in _cache and now - _cache[url][0] < ttl:
        return _cache[url][1]
    if now - _echecs.get(url, 0) < 3600:
        raise IOError("en panne récemment, nouvel essai plus tard")
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
    except Exception:
        _echecs[url] = now
        raise
    _cache[url] = (now, data)
    return data


def _parse(data, source_defaut=""):
    items = []
    root = ET.fromstring(data)
    for it in root.iter("item"):
        titre = (it.findtext("title") or "").strip()
        source = (it.findtext("source") or source_defaut).strip()
        date = it.findtext("pubDate")
        try:
            d = parsedate_to_datetime(date)
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
        except Exception:
            d = datetime.now(timezone.utc)
        # Google Actualités ajoute " - Source" à la fin du titre
        if source and titre.endswith(" - " + source):
            titre = titre[: -len(source) - 3]
        items.append({"titre": titre, "source": source, "date": d, "lien": it.findtext("link") or ""})
    return items


def google_actu(requete, jours=3, langue="fr", ttl=3600):
    q = urllib.parse.quote(f"{requete} when:{jours}d")
    if langue == "en":
        url = f"https://news.google.com/rss/search?q={q}&hl=en-GB&gl=GB&ceid=GB:en"
    else:
        url = f"https://news.google.com/rss/search?q={q}&hl=fr&gl=FR&ceid=FR:fr"
    try:
        items = _parse(_get(url, ttl=ttl))
        etat_flux["Google Actualités"] = "ok"
        return items
    except Exception as ex:
        etat_flux["Google Actualités"] = f"erreur : {ex}"
        return []


def flux_directs():
    tout = []
    for nom, url in FLUX_DIRECTS.items():
        try:
            tout += _parse(_get(url), nom)
            etat_flux[nom] = "ok"
        except Exception as ex:
            etat_flux[nom] = f"indisponible ({type(ex).__name__})"
    return tout


def _norm(s):
    s = s.lower()
    for a, b in (("é", "e"), ("è", "e"), ("ê", "e"), ("à", "a"), ("ç", "c"), ("ô", "o"), ("-", " ")):
        s = s.replace(a, b)
    return s


def _mots_cles(equipe):
    noms = {equipe, ALIAS.get(equipe, equipe)}
    mots = set()
    for n in noms:
        n = _norm(n)
        mots.add(n)
        for m in n.split():
            if len(m) >= 4 and m not in {"stade", "olympique", "racing", "club"}:
                mots.add(m)
    return mots


def _concerne(titre, equipe):
    t = _norm(titre)
    return any(re.search(rf"\b{re.escape(m)}\b", t) for m in _mots_cles(equipe))


def actu_match(dom, ext, max_par_equipe=5, max_pronos=6):
    """Renvoie les titres récents sur les 2 équipes + les articles de pronostics du match."""
    limite = datetime.now(timezone.utc) - timedelta(days=3)
    directs = flux_directs()
    resultat = {"dom": [], "ext": [], "pronos": []}
    for cle, eq in (("dom", dom), ("ext", ext)):
        nom = ALIAS.get(eq, eq)
        items = google_actu(f'"{nom}" football') + [i for i in directs if _concerne(i["titre"], eq)]
        vus, garde = set(), []
        for i in sorted(items, key=lambda x: x["date"], reverse=True):
            k = _norm(i["titre"])[:60]
            if i["date"] >= limite and k not in vus and _concerne(i["titre"], eq):
                vus.add(k); garde.append(i)
        resultat[cle] = garde[:max_par_equipe]
    pr = google_actu(f'pronostic {ALIAS.get(dom, dom)} {ALIAS.get(ext, ext)}', jours=4)
    vus = set()
    for i in pr:
        k = _norm(i["titre"])[:60]
        if k not in vus and (_concerne(i["titre"], dom) or _concerne(i["titre"], ext)):
            vus.add(k); resultat["pronos"].append(i)
    resultat["pronos"] = resultat["pronos"][:max_pronos]
    return resultat


def texte_pour_ia(a):
    lignes = []
    for cle, nom in (("dom", "Équipe à domicile"), ("ext", "Équipe à l'extérieur"), ("pronos", "Articles de pronostics")):
        lignes.append(f"{nom} :")
        for i in a.get(cle, []):
            lignes.append(f"- [{i['date']:%d/%m %Hh}] {i['titre']} ({i['source']})")
        if not a.get(cle):
            lignes.append("- (rien trouvé)")
    return "\n".join(lignes)


if __name__ == "__main__":
    a = actu_match("Paris SG", "Monaco")
    print(texte_pour_ia(a))
    print("\nÉtat des sources :")
    for k, v in etat_flux.items():
        print(f"  {k} : {v}")
