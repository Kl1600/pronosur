"""Teste toutes les sources (actu, pronostics, calendriers) et écrit le résultat dans test_sources.txt."""
import io
import os
import sys
import traceback
from contextlib import redirect_stdout

import actu
import calendrier
import veille

sortie = io.StringIO()
with redirect_stdout(sortie):
    print("=== Flux d'actualité directs ===")
    try:
        items = actu.flux_directs()
        par_source = {}
        for i in items:
            par_source[i["source"]] = par_source.get(i["source"], 0) + 1
        for k, v in actu.etat_flux.items():
            print(f"  {k} : {v} ({par_source.get(k, 0)} articles)")
    except Exception:
        traceback.print_exc()

    print("\n=== Google Actualités ===")
    for q, lg in (("pronostic PSG Monaco", "fr"), ("Arsenal vs Chelsea prediction", "en"), ("compo probable OM", "fr")):
        r = actu.google_actu(q, jours=7, langue=lg)
        print(f"  « {q} » : {len(r)} articles — {actu.etat_flux.get('Google Actualités')}")
        for a in r[:4]:
            c = veille.lire_choix(a["titre"], "Paris SG", "Monaco") if "PSG" in q else {}
            print(f"     - {a['titre'][:110]} ({a['source']})" + (f"  → {c.get('libelle')}" if c.get("libelle") else ""))

    print("\n=== Calendrier complémentaire (ESPN) ===")
    try:
        ms = calendrier.tous_les_matchs()
        for k, v in calendrier.etat_sources.items():
            print(f"  {k} : {v['n']} match(s) dans les {v['jours']} jours" + ("" if v["ok"] else " (indisponible)"))
        print(f"  Total : {len(ms)} matchs")
        for m in ms[:10]:
            print(f"     {m['coup_envoi']} {m['ligue']} : {m['dom']} – {m['ext']}")
    except Exception:
        traceback.print_exc()

    print("\n=== Autres championnats (football-data « new ») ===")
    import urllib.request
    import moteur
    for c in moteur.LIGUES_NEW:
        try:
            req = urllib.request.Request(f"https://www.football-data.co.uk/new/{c}.csv", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                lignes = r.read().decode("latin1").splitlines()
            print(f"  {c} : ok ({len(lignes)} lignes) — colonnes : {lignes[0][:80]}")
        except Exception as ex:
            print(f"  {c} : indisponible ({ex})")

texte = sortie.getvalue()
print(texte)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_sources.txt"), "w", encoding="utf-8") as f:
    f.write(texte)
print("\n✅ Résultat enregistré dans test_sources.txt (Claude peut le lire).")
