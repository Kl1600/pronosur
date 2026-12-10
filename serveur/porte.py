"""
Porte d'entrée du site PronoSur IA : une vraie page de connexion (au lieu de la fenêtre du navigateur).

- Caddy (HTTPS) -> porte.py (127.0.0.1:8778) -> serveur_site.py (127.0.0.1:8777)
- Mot de passe : le même qu'avant (son empreinte bcrypt est dans /etc/caddy/pronosur.conf).
- « Rester connecté » : cookie valable 30 jours ; sinon, jusqu'à la fermeture du navigateur.
- Les cookies sont signés (clé secrète du serveur) : impossible à fabriquer sans le mot de passe.
- Trop d'essais ratés depuis une même adresse : attente de 15 minutes.
"""
import base64
import hashlib
import hmac
import html
import http.client
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import bcrypt

PORT = int(os.environ.get("PORT_PORTE", "8778"))
SITE = ("127.0.0.1", int(os.environ.get("PORT_SITE", "8777")))
F_CONF = os.environ.get("CONF_PORTE", "/etc/pronosur/porte.conf")
COOKIE = "pronosur_session"
DUREE_LONGUE = 30 * 24 * 3600
DUREE_COURTE = 24 * 3600  # validité max d'une session « sans rester connecté »
ESSAIS = {}  # ip -> [horodatages des échecs]
VERROU = threading.Lock()
SAUTS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
         "transfer-encoding", "upgrade", "host", "content-length"}


def lire_conf():
    conf = {}
    with open(F_CONF, encoding="utf-8") as f:
        for ligne in f:
            if "=" in ligne:
                k, v = ligne.strip().split("=", 1)
                conf[k] = v.strip().strip("'")
    return conf


CONF = lire_conf()
EMPREINTE = CONF["HASH"].encode()
CLE = base64.b64decode(CONF["CLE_COOKIE"])
# la version change si le mot de passe change : les anciennes sessions sont alors refusées
VERSION = hashlib.sha256(EMPREINTE).hexdigest()[:12]


def signer(expire):
    corps = f"{VERSION}.{expire}"
    sig = hmac.new(CLE, corps.encode(), hashlib.sha256).hexdigest()
    return f"{corps}.{sig}"


def session_valide(valeur):
    try:
        version, expire, sig = valeur.split(".")
        bon = hmac.new(CLE, f"{version}.{expire}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, bon) and version == VERSION and int(expire) > time.time()
    except Exception:
        return False


def trop_essais(ip):
    with VERROU:
        recents = [t for t in ESSAIS.get(ip, []) if time.time() - t < 900]
        ESSAIS[ip] = recents
        return len(recents) >= 8


def noter_echec(ip):
    with VERROU:
        ESSAIS.setdefault(ip, []).append(time.time())


PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PronoSur · Connexion</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#0b0d12;color:#e8eaf0}
form{width:min(360px,92vw);background:#151922;border:1px solid #262c3a;border-radius:16px;padding:28px}
h1{font-size:22px;margin:0 0 4px}p{margin:0 0 20px;color:#9aa3b5;font-size:14px}
label{display:block;font-size:13px;color:#9aa3b5;margin-bottom:6px}
input[type=password]{width:100%;padding:12px 14px;border-radius:10px;border:1px solid #2f3646;background:#0f1218;
color:#e8eaf0;font-size:16px}input[type=password]:focus{outline:2px solid #4f7cff;border-color:transparent}
.case{display:flex;align-items:center;gap:8px;margin:16px 0 20px;font-size:14px;color:#c9cfdb;cursor:pointer}
.case input{width:18px;height:18px;accent-color:#4f7cff}
button{width:100%;padding:12px;border:0;border-radius:10px;background:#4f7cff;color:#fff;font-size:16px;font-weight:600;cursor:pointer}
button:hover{background:#3f6cf0}.err{background:#3a1b1f;color:#ffb4bc;border-radius:8px;padding:10px 12px;font-size:14px;margin-bottom:16px}
small{display:block;margin-top:18px;color:#6b7385;font-size:12px;text-align:center}
</style></head><body>
<form method="post" action="/connexion">
<h1>⚽ PronoSur</h1><p>Connecte-toi pour voir les pronos.</p>
{erreur}
<label for="mdp">Mot de passe</label>
<input id="mdp" name="mdp" type="password" autocomplete="current-password" autofocus required>
<label class="case"><input type="checkbox" name="rester" value="1" checked> Rester connecté (30 jours)</label>
<input type="hidden" name="suite" value="{suite}">
<button type="submit">Se connecter</button>
<small>Aucun pari n'est sûr.</small>
</form></body></html>"""


class Porte(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def ip(self):
        return (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()

    def cookies(self):
        out = {}
        for morceau in (self.headers.get("Cookie") or "").split(";"):
            if "=" in morceau:
                k, v = morceau.strip().split("=", 1)
                out[k] = v
        return out

    def envoyer(self, code, corps=b"", entetes=None):
        self.send_response(code)
        for k, v in (entetes or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def page(self, erreur="", suite="/", code=200):
        e = f'<div class="err">{html.escape(erreur)}</div>' if erreur else ""
        corps = PAGE.replace("{erreur}", e).replace("{suite}", html.escape(suite, quote=True)).encode()
        self.envoyer(code, corps, {"Content-Type": "text/html; charset=utf-8",
                                   "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin"})

    def suite_sure(self, s):
        s = s or "/"
        return s if s.startswith("/") and not s.startswith("//") and "\\" not in s else "/"

    def connexion(self):
        n = min(int(self.headers.get("Content-Length") or 0), 4000)
        champs = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
        mdp = (champs.get("mdp") or [""])[0]
        suite = self.suite_sure((champs.get("suite") or ["/"])[0])
        rester = (champs.get("rester") or [""])[0] == "1"
        ip = self.ip()
        if trop_essais(ip):
            return self.page("Trop d'essais. Réessaie dans 15 minutes.", suite, 429)
        if not mdp or not bcrypt.checkpw(mdp.encode(), EMPREINTE):
            noter_echec(ip)
            time.sleep(1)
            return self.page("Mot de passe incorrect.", suite, 401)
        duree = DUREE_LONGUE if rester else DUREE_COURTE
        attributs = f"{COOKIE}={signer(int(time.time()) + duree)}; Path=/; HttpOnly; Secure; SameSite=Lax"
        if rester:
            attributs += f"; Max-Age={DUREE_LONGUE}"
        self.envoyer(303, b"", {"Location": suite, "Set-Cookie": attributs})

    def deconnexion(self):
        self.envoyer(303, b"", {"Location": "/connexion",
                                "Set-Cookie": f"{COOKIE}=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0"})

    def relayer(self):
        n = int(self.headers.get("Content-Length") or 0)
        corps = self.rfile.read(n) if n else None
        entetes = {k: v for k, v in self.headers.items() if k.lower() not in SAUTS and k.lower() != "cookie"}
        conn = http.client.HTTPConnection(*SITE, timeout=180)
        try:
            conn.request(self.command, self.path, body=corps, headers=entetes)
            r = conn.getresponse()
            donnees = r.read()
        except Exception:
            return self.envoyer(502, "Le site redémarre, réessaie dans une minute.".encode(),
                                {"Content-Type": "text/plain; charset=utf-8"})
        finally:
            conn.close()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in SAUTS:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(donnees)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(donnees)

    def traiter(self):
        chemin = self.path.split("?")[0]
        if chemin == "/connexion":
            if self.command == "POST":
                return self.connexion()
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            return self.page(suite=self.suite_sure((q.get("suite") or ["/"])[0]))
        if chemin == "/deconnexion":
            return self.deconnexion()
        if session_valide(self.cookies().get(COOKIE, "")):
            return self.relayer()
        if chemin.startswith("/api/"):
            return self.envoyer(401, b'{"erreur":"Session expir\\u00e9e, reconnecte-toi."}',
                                {"Content-Type": "application/json"})
        cible = "/connexion?suite=" + urllib.parse.quote(self.path, safe="")
        self.envoyer(303, b"", {"Location": cible})

    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = traiter


if __name__ == "__main__":
    print(f"Porte PronoSur sur 127.0.0.1:{PORT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Porte).serve_forever()
