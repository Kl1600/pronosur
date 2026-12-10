"""Télécharge les résultats + cotes de Ligue 1 (football-data.co.uk) dans le dossier data/."""
import os
import urllib.request

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(DOSSIER, exist_ok=True)

SAISONS = ["1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526", "2627"]

for s in SAISONS:
    url = f"https://www.football-data.co.uk/mmz4281/{s}/F1.csv"
    dest = os.path.join(DOSSIER, f"F1_{s}.csv")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            contenu = r.read()
        with open(dest, "wb") as f:
            f.write(contenu)
        lignes = contenu.count(b"\n")
        print(f"✅ Saison 20{s[:2]}-20{s[2:]} : {lignes} matchs")
    except Exception as e:
        print(f"⚠️  Saison 20{s[:2]}-20{s[2:]} : {e}")

print("\nTerminé ! Tu peux revenir dans la conversation.")
