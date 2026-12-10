"""Télécharge les xG des matchs de Ligue 1 depuis Understat dans data/xg/."""
import codecs
import json
import os
import re
import urllib.request

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "xg")
os.makedirs(DOSSIER, exist_ok=True)
SAISONS = range(2018, 2027)  # 2018 = saison 2018-2019 ... 2026 = 2026-2027
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120 Safari/537.36",
      "X-Requested-With": "XMLHttpRequest"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def matchs_saison(annee):
    # Méthode 1 : API JSON (site récent)
    try:
        txt = get(f"https://understat.com/getLeagueData/Ligue_1/{annee}")
        data = json.loads(txt)
        if isinstance(data, dict) and "dates" in data:
            return data["dates"]
    except Exception:
        pass
    # Méthode 2 : JSON intégré dans la page (ancien site)
    html = get(f"https://understat.com/league/Ligue_1/{annee}")
    m = re.search(r"datesData\s*=\s*JSON\.parse\('(.+?)'\)", html)
    if not m:
        raise RuntimeError("données introuvables dans la page")
    return json.loads(codecs.decode(m.group(1), "unicode_escape"))


for a in SAISONS:
    try:
        matchs = matchs_saison(a)
        joues = [m for m in matchs if m.get("isResult")]
        with open(os.path.join(DOSSIER, f"xg_{a}.json"), "w", encoding="utf-8") as f:
            json.dump(matchs, f)
        print(f"✅ Saison {a}-{a+1} : {len(joues)} matchs avec xG")
    except Exception as e:
        print(f"⚠️  Saison {a}-{a+1} : {e}")

print("\nTerminé ! Tu peux revenir dans la conversation.")
