#!/bin/bash
# Installe PronoSur IA sur un serveur Ubuntu (24.04 conseillé), à lancer UNE fois :
#   sudo bash ~/bot-pronos/serveur/installer.sh
# Puis, pour mettre à jour le code plus tard : même commande (la mémoire du bot est gardée).
#
# Ce que fait le script :
#  - installe Python, pandas, numpy, scipy (dans un environnement à part : /opt/pronosur/venv)
#  - copie le bot dans /opt/pronosur (etat.json, réglages... gardés s'ils existent déjà)
#  - lance bot.py et serveur_site.py en services : ils redémarrent seuls (plantage, redémarrage du serveur)
#  - installe Caddy : le site en HTTPS, protégé par un mot de passe
#  - ferme tous les ports sauf SSH, 80 et 443
set -euo pipefail

SOURCE="$(cd "$(dirname "$0")/.." && pwd)"   # le dossier bot-pronos copié depuis le Mac
CIBLE=/opt/pronosur
UTIL=pronosur

if [ "$(id -u)" -ne 0 ]; then echo "Lance-moi avec sudo."; exit 1; fi
[ -f "$SOURCE/bot.py" ] || { echo "bot.py introuvable dans $SOURCE"; exit 1; }

# Questions posées tout de suite (avant les installations, qui ne doivent pas lire le clavier)
if [ ! -f /etc/caddy/pronosur.conf ]; then
  DOMAINE="${DOMAINE:-}"
  if [ -z "$DOMAINE" ]; then
    # par défaut : une adresse gratuite basée sur l'IP du serveur (marche chez tous les hébergeurs)
    IP4="$(ip -4 route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}')"
    DEFAUT="${IP4//./-}.sslip.io"
    read -r -p "Adresse du site [$DEFAUT] : " DOMAINE
    DOMAINE="${DOMAINE:-$DEFAUT}"
  fi
  read -r -s -p "Choisis le mot de passe du site : " MDP; echo
  [ -n "$MDP" ] || { echo "Mot de passe vide : arrêt."; exit 1; }
fi

echo "==> Paquets système"
exec </dev/null   # plus rien ne lit le clavier à partir d'ici
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-pip rsync ufw tzdata curl debian-keyring debian-archive-keyring apt-transport-https gnupg
timedatectl set-timezone Europe/Paris

echo "==> Utilisateur dédié et dossier $CIBLE"
id "$UTIL" >/dev/null 2>&1 || useradd --system --home "$CIBLE" --shell /usr/sbin/nologin "$UTIL"
mkdir -p "$CIBLE"
# le code est remplacé ; la mémoire du bot (json, data/) déjà sur le serveur n'est jamais écrasée
rsync -a --exclude venv --exclude .venv --exclude __pycache__ --exclude '*.log' --exclude .git \
      --exclude worker --exclude cloudflare --exclude node_modules \
      --exclude '*.json' --exclude data/ "$SOURCE/" "$CIBLE/"
rsync -a --ignore-existing --exclude venv --exclude node_modules --include '*/' --include '*.json' \
      --include 'data/***' --exclude '*' "$SOURCE/" "$CIBLE/"
if [ "${SANS_TELEGRAM:-0}" = 1 ]; then rm -f "$CIBLE/token.txt" "$CIBLE/canal.txt"; fi   # Telegram reste sur le Mac
chmod 600 "$CIBLE"/token.txt "$CIBLE"/cle_ia.txt "$CIBLE"/canal.txt 2>/dev/null || true
[ -f "$CIBLE/site/dist/index.html" ] || { echo "site/dist manquant dans $SOURCE"; exit 1; }

echo "==> Python (pandas, numpy, scipy)"
[ -x "$CIBLE/venv/bin/python" ] || python3 -m venv "$CIBLE/venv"
"$CIBLE/venv/bin/pip" install -q --upgrade pip
"$CIBLE/venv/bin/pip" install -q pandas numpy scipy
if [ -f "$CIBLE/requirements.txt" ]; then "$CIBLE/venv/bin/pip" install -q -r "$CIBLE/requirements.txt"; fi
chown -R "$UTIL:$UTIL" "$CIBLE"

echo "==> Services (redémarrage automatique)"
for nom in bot site; do
  if [ "$nom" = bot ]; then
    # SANS_TELEGRAM=1 : le serveur calcule les pronos pour le site, le bot Telegram reste sur le Mac
    if [ "${SANS_TELEGRAM:-0}" = 1 ]; then cmd="$CIBLE/venv/bin/python -u serveur/bot_sans_telegram.py"; else cmd="$CIBLE/venv/bin/python -u bot.py"; fi
  else cmd="$CIBLE/venv/bin/python -u serveur_site.py --sans-navigateur"; fi
  cat > /etc/systemd/system/pronosur-$nom.service <<UNIT
[Unit]
Description=PronoSur IA ($nom)
After=network-online.target
Wants=network-online.target

[Service]
User=$UTIL
WorkingDirectory=$CIBLE
ExecStart=$cmd
Restart=always
RestartSec=10
Environment=TZ=Europe/Paris PYTHONUNBUFFERED=1
StandardOutput=append:$CIBLE/$nom.log
StandardError=append:$CIBLE/$nom.log

[Install]
WantedBy=multi-user.target
UNIT
done
systemctl daemon-reload
systemctl enable pronosur-bot pronosur-site >/dev/null
systemctl restart pronosur-bot pronosur-site

echo "==> Caddy (HTTPS + mot de passe)"
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q && apt-get install -y -q caddy
fi
if [ ! -f /etc/caddy/pronosur.conf ]; then
  HASH="$(caddy hash-password --plaintext "$MDP")"
  unset MDP
  cat > /etc/caddy/pronosur.conf <<CONF
DOMAINE='$DOMAINE'
HASH='$HASH'
CONF
  chmod 600 /etc/caddy/pronosur.conf
fi
. /etc/caddy/pronosur.conf
cat > /etc/caddy/Caddyfile <<CADDY
$DOMAINE {
	encode gzip
	basic_auth {
		pronosur $HASH
	}
	# un formulaire venant d'un autre site est refusé
	@autre_site {
		method POST
		header Origin *
		not header Origin https://$DOMAINE
	}
	respond @autre_site "Origine refusée." 403
	reverse_proxy 127.0.0.1:8777 {
		# serveur_site.py n'accepte que localhost : la vérification de l'origine est faite juste au-dessus
		header_up -Origin
	}
}
CADDY
systemctl reload caddy 2>/dev/null || systemctl restart caddy

echo "==> Pare-feu"
ufw allow OpenSSH >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null

echo
echo "✅ PronoSur IA tourne sur ce serveur."
echo "   Site : https://$DOMAINE  (identifiant : pronosur, + ton mot de passe)"
echo "   Journal du bot : sudo tail -f $CIBLE/bot.log"
echo "   État : systemctl status pronosur-bot pronosur-site"
echo "   Aucun pari n'est sûr."
