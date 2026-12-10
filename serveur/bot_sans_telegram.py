"""
Lance le moteur PronoSur (bot.py) SANS Telegram : données, entraînement, pronos, paris notés après
les matchs, stats... tout est calculé pour le site, mais rien n'est lu ni envoyé sur Telegram.
Utilisé sur le serveur quand le bot Telegram reste sur le Mac.
"""
import os
import sys

DOSSIER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(DOSSIER)
sys.path.insert(0, DOSSIER)

import bot  # noqa: E402

bot.TOKEN = bot.TOKEN or "sans-telegram"
bot.CANAL = bot.CANAL or "sans-telegram"
_attente = {"t": 0}


def tg_muet(methode, params=None, timeout=40):
    # pas de Telegram : on simule « aucun message reçu » et on attend 25 s comme getUpdates
    if methode == "getUpdates":
        import time
        time.sleep(25)
    return {"ok": True, "result": []}


bot.tg = tg_muet
bot.envoyer = lambda chat, texte: None
bot.main()
