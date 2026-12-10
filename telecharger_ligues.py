"""Télécharge résultats + cotes de plusieurs championnats moins suivis (football-data.co.uk)."""
import os
import urllib.request

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
os.makedirs(DOSSIER, exist_ok=True)

LIGUES = {"F2": "Ligue 2", "E1": "Championship (Angleterre D2)", "I2": "Serie B (Italie D2)",
          "D2": "2. Bundesliga (Allemagne D2)", "SP2": "Segunda (Espagne D2)", "N1": "Eredivisie (Pays-Bas)",
          "P1": "Liga Portugal", "B1": "Pro League (Belgique)"}
SAISONS = ["1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526", "2627"]

for code, nom in LIGUES.items():
    total = 0
    for s in SAISONS:
        url = f"https://www.football-data.co.uk/mmz4281/{s}/{code}.csv"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                contenu = r.read()
            with open(os.path.join(DOSSIER, f"{code}_{s}.csv"), "wb") as f:
                f.write(contenu)
            total += contenu.count(b"\n") - 1
        except Exception:
            pass
    print(f"✅ {nom} : {total} matchs")

print("\nTerminé ! Tu peux revenir dans la conversation.")
