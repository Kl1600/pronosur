"""
Retrouve, pour un nom d'équipe ESPN (« Paris Saint-Germain »), le nom utilisé dans les
données football-data (« Paris SG ») et son championnat. Sert aux coupes et aux coupes d'Europe.
"""
import re
import unicodedata

# noms ESPN (normalisés) -> noms football-data
ALIAS = {
    "paris saint germain": "Paris SG", "psg": "Paris SG", "inter milan": "Inter", "internazionale": "Inter", "ac milan": "Milan",
    "manchester united": "Man United", "manchester city": "Man City", "nottingham forest": "Nott'm Forest",
    "wolverhampton wanderers": "Wolves", "tottenham hotspur": "Tottenham", "newcastle united": "Newcastle",
    "west ham united": "West Ham", "brighton hove albion": "Brighton", "sheffield wednesday": "Sheffield Weds",
    "queens park rangers": "QPR", "atletico madrid": "Ath Madrid", "athletic club": "Ath Bilbao",
    "athletic bilbao": "Ath Bilbao", "real sociedad": "Sociedad", "real betis": "Betis", "celta vigo": "Celta",
    "espanyol": "Espanol", "rayo vallecano": "Vallecano", "deportivo alaves": "Alaves",
    "borussia dortmund": "Dortmund", "borussia monchengladbach": "M'gladbach", "bayer leverkusen": "Leverkusen",
    "eintracht frankfurt": "Ein Frankfurt", "fc cologne": "FC Koln", "1 fc koln": "FC Koln",
    "as roma": "Roma", "sporting cp": "Sp Lisbon", "sporting lisbon": "Sp Lisbon", "sc braga": "Sp Braga",
    "braga": "Sp Braga", "vitoria guimaraes": "Guimaraes", "ajax amsterdam": "Ajax",
    "feyenoord rotterdam": "Feyenoord", "az alkmaar": "AZ Alkmaar", "union st gilloise": "St. Gilloise",
    "union saint gilloise": "St. Gilloise", "olympiacos": "Olympiakos", "paok salonika": "PAOK",
    "aek athens": "AEK", "olympique lyonnais": "Lyon", "olympique de marseille": "Marseille",
    "stade brestois 29": "Brest", "saint etienne": "St Etienne", "rc strasbourg alsace": "Strasbourg",
    "stade rennais": "Rennes", "losc lille": "Lille",
    # noms courts de football-data.org et noms ESPN vus sur le serveur
    "hamburger sv": "Hamburg", "hsv": "Hamburg", "hamburg sv": "Hamburg", "atleti": "Ath Madrid",
    "nottingham": "Nott'm Forest", "barca": "Barcelona", "deportivo": "La Coruna", "deportivo la coruna": "La Coruna",
    "acad viseu": "Academico Viseu", "vitoria sc": "Guimaraes", "vitoria de guimaraes": "Guimaraes",
    "estrela da amadora": "Estrela", "amadora": "Estrela", "nec": "Nijmegen", "nec nijmegen": "Nijmegen",
    "psv": "PSV Eindhoven", "sittard": "For Sittard", "fortuna sittard": "For Sittard",
    "goztepe": "Goztep", "istanbul basaksehir": "Buyuksehyr", "basaksehir": "Buyuksehyr", "amed sfk": "Amedspor",
    "erzurum bb": "Erzurumspor", "caykur rizespor": "Rizespor", "corum fk": "Corum", "gaziantep fk": "Gaziantep",
    "sint truiden": "St Truiden", "stvv": "St Truiden", "royal antwerp": "Antwerp", "zulte waregem": "Waregem",
    "standard liege": "Standard", "oh leuven": "Oud-Heverlee Leuven", "raal la louviere": "RAAL La Louviere",
    "la louviere": "RAAL La Louviere", "lommel": "Lommel SK", "sk beveren": "Beveren",
    "olympique lyon": "Lyon", "stade rennais fc 1901": "Rennes", "rc lens": "Lens",
    "hull city": "Hull", "coventry city": "Coventry", "leeds united": "Leeds", "ipswich town": "Ipswich",

}

MOTS_VIDES = {"fc", "afc", "cf", "sc", "ac", "as", "club", "de", "del", "the", "cd", "sv", "sk", "fk", "bk",
              "if", "ss", "ssc", "us", "rc", "sl", "ud", "cp", "vfl", "vfb", "tsg", "rcd", "ca", "sd", "ogc",
              "kaa", "krc", "rsc", "calcio", "1", "04", "05", "1899", "1909", "1846", "29"}


def norm(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.replace("'", "")).split())


def _mots(s):
    return {m for m in norm(s).split() if m not in MOTS_VIDES}


def cle_courte(s):
    """Nom normalisé sans les mots vides (« Paris Saint-Germain FC » -> « paris saint germain »)."""
    return " ".join(m for m in norm(s).split() if m not in MOTS_VIDES)


ALIAS_COURT = {cle_courte(k): v for k, v in ALIAS.items()}


def meme_equipe(a, b):
    """Deux noms désignent-ils la même équipe ? (sert à relier un résultat à un match du calendrier)"""
    if norm(a) == norm(b) or cle_courte(a) == cle_courte(b):
        return True
    fa, fb = ALIAS_COURT.get(cle_courte(a), a), ALIAS_COURT.get(cle_courte(b), b)
    if norm(fa) == norm(fb):
        return True
    ma, mb = _mots(fa), _mots(fb)
    return bool(ma and mb) and len(ma & mb) / len(ma | mb) >= 0.67


class Index:
    """equipes : {nom football-data: code championnat}"""

    def __init__(self, equipes):
        self.equipes = equipes
        self.par_norm = {norm(e): e for e in equipes}
        self.par_court = {}
        for e in equipes:
            self.par_court.setdefault(cle_courte(e), e)
        self.mots = {e: _mots(e) for e in equipes}
        self._cache = {}

    def trouver(self, noms):
        """noms : variantes ESPN (nom complet, nom court…). Renvoie (nom football-data, championnat) ou None."""
        cle = tuple(noms)
        if cle in self._cache:
            return self._cache[cle]
        res = self._trouver(noms)
        self._cache[cle] = res
        return res

    def _trouver(self, noms):
        for n in noms:
            a = ALIAS.get(norm(n)) or ALIAS_COURT.get(cle_courte(n))
            if a in self.equipes:
                return a, self.equipes[a]
        for n in noms:
            if norm(n) in self.par_norm:
                e = self.par_norm[norm(n)]
                return e, self.equipes[e]
        for n in noms:
            c = cle_courte(n)
            if c and c in self.par_court:
                e = self.par_court[c]
                return e, self.equipes[e]
        meilleur, score, second = None, 0.0, 0.0
        for n in noms:
            mn = _mots(n)
            if not mn:
                continue
            for e, me in self.mots.items():
                if not me:
                    continue
                inter = len(mn & me)
                if not inter:
                    continue
                s = inter / len(mn | me)
                if s > score:
                    meilleur, second, score = e, score, s
                elif s > second and e != meilleur:
                    second = s
        if meilleur and score >= 0.5 and score > second:
            return meilleur, self.equipes[meilleur]
        return None
