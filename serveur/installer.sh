#!/bin/bash
# Installe PronoSur IA sur un serveur Ubuntu (24.04 conseillé), à lancer UNE fois :
#   sudo bash ~/bot-pronos/serveur/installer.sh
# Puis, pour mettre à jour le code plus tard : même commande (la mémoire du bot est gardée).
#
# Ce que fait le script :
#  - installe Python, pandas, numpy, scipy (dans un environnement à part : /opt/pronosur/venv)
#  - copie le bot dans /opt/pronosur (etat.json, réglages... gardés s'ils existent déjà)
#  - lance bot.py et serveur_site.py en services : ils redémarrent seuls (plantage, redémarrage du serveur)
#  - installe Caddy : le site en HTTPS, avec une page de connexion (porte.py, « rester connecté »)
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
      --include 'discord/package.json' --include 'discord/package-lock.json' \
      --exclude '*.json' --exclude data/ "$SOURCE/" "$CIBLE/"
rsync -a --ignore-existing --exclude venv --exclude node_modules --include '*/' --include '*.json' \
      --include 'data/***' --exclude '*' "$SOURCE/" "$CIBLE/"
# token.txt n'est jamais dans le code (GitHub) : celui du serveur est gardé tel quel, car le bot du canal
# (pronosur-canal) en a besoin, même avec SANS_TELEGRAM=1 (qui ne concerne que bot.py)
chmod 600 "$CIBLE"/token.txt "$CIBLE"/token_discord.txt "$CIBLE"/cle_ia.txt "$CIBLE"/canal.txt 2>/dev/null || true
[ -f "$CIBLE/site/dist/index.html" ] || { echo "site/dist manquant dans $SOURCE"; exit 1; }

echo "==> Python (pandas, numpy, scipy)"
[ -x "$CIBLE/venv/bin/python" ] || python3 -m venv "$CIBLE/venv"
"$CIBLE/venv/bin/pip" install -q --upgrade pip
"$CIBLE/venv/bin/pip" install -q pandas numpy scipy bcrypt
if [ -f "$CIBLE/requirements.txt" ]; then "$CIBLE/venv/bin/pip" install -q -r "$CIBLE/requirements.txt"; fi
# bot Discord : Node.js 22 (discord.js demande Node 20 ou plus) et ses modules
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | bash - >/dev/null
  apt-get install -y -q nodejs
fi
if [ -f "$CIBLE/discord/package.json" ]; then (cd "$CIBLE/discord" && npm ci --omit=dev --no-audit --no-fund -q); fi
chown -R "$UTIL:$UTIL" "$CIBLE"

echo "==> Services (redémarrage automatique)"
for nom in bot site porte canal discord; do
  if [ "$nom" = bot ]; then
    # SANS_TELEGRAM=1 : le serveur calcule les pronos pour le site, le bot Telegram reste sur le Mac
    if [ "${SANS_TELEGRAM:-0}" = 1 ]; then cmd="$CIBLE/venv/bin/python -u serveur/bot_sans_telegram.py"; else cmd="$CIBLE/venv/bin/python -u bot.py"; fi
  elif [ "$nom" = porte ]; then cmd="$CIBLE/venv/bin/python -u serveur/porte.py"   # page de connexion du site
  elif [ "$nom" = canal ]; then cmd="$CIBLE/venv/bin/python -u bot_canal.py"   # bot du canal Telegram (token.txt)
  elif [ "$nom" = discord ]; then cmd="/usr/bin/node discord/index.js"   # bot Discord, discord.js (token_discord.txt)
  else cmd="$CIBLE/venv/bin/python -u serveur_site.py --sans-navigateur"; fi
  cat > /etc/systemd/system/pronosur-$nom.service <<UNIT
[Unit]
Description=PronoSur IA ($nom)
After=network-online.target
Wants=network-online.target

[Service]
$( [ "$nom" = canal ] && echo "ExecCondition=/usr/bin/test -s $CIBLE/token.txt" )
$( [ "$nom" = discord ] && echo "ExecCondition=/usr/bin/test -s $CIBLE/token_discord.txt" )
User=$UTIL
WorkingDirectory=$CIBLE
ExecStart=$cmd
Restart=always
RestartSec=10
Environment=TZ=Europe/Paris PYTHONUNBUFFERED=1 CONF_PORTE=/etc/pronosur/porte.conf
StandardOutput=append:$CIBLE/$nom.log
StandardError=append:$CIBLE/$nom.log

[Install]
WantedBy=multi-user.target
UNIT
done
systemctl daemon-reload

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

echo "==> Page de connexion (mot de passe + « rester connecté »)"
mkdir -p /etc/pronosur
CLE_COOKIE=""
if [ -f /etc/pronosur/porte.conf ]; then CLE_COOKIE="$(sed -n "s/^CLE_COOKIE='\(.*\)'$/\1/p" /etc/pronosur/porte.conf)"; fi
if [ -z "$CLE_COOKIE" ]; then CLE_COOKIE="$(head -c 32 /dev/urandom | base64)"; fi
cat > /etc/pronosur/porte.conf <<CONF
HASH='$HASH'
CLE_COOKIE='$CLE_COOKIE'
CONF
chown root:"$UTIL" /etc/pronosur/porte.conf; chmod 640 /etc/pronosur/porte.conf
systemctl daemon-reload
systemctl enable pronosur-bot pronosur-site pronosur-porte >/dev/null
systemctl restart pronosur-bot pronosur-site pronosur-porte
# bot du canal Telegram : seulement si token.txt est présent (un seul programme par token :
# il ne doit plus tourner sur le Mac)
if [ -s "$CIBLE/token.txt" ]; then
  systemctl enable pronosur-canal >/dev/null; systemctl restart pronosur-canal
else
  echo "   (bot du canal pas lancé : $CIBLE/token.txt manquant)"
fi
# bot Discord : seulement si token_discord.txt est présent
if [ -s "$CIBLE/token_discord.txt" ]; then
  systemctl enable pronosur-discord >/dev/null; systemctl restart pronosur-discord
else
  echo "   (bot Discord pas lancé : $CIBLE/token_discord.txt manquant)"
fi
cat > /etc/caddy/Caddyfile <<CADDY
$DOMAINE {
	encode gzip
	# un formulaire venant d'un autre site est refusé
	@autre_site {
		method POST
		header Origin *
		not header Origin https://$DOMAINE
	}
	respond @autre_site "Origine refusée." 403
	# porte.py (page de connexion) vérifie la session puis transmet au site
	reverse_proxy 127.0.0.1:8778 {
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
echo "   Site : https://$DOMAINE  (page de connexion : ton mot de passe)"
echo "   Journal du bot : sudo tail -f $CIBLE/bot.log"
echo "   État : systemctl status pronosur-bot pronosur-site"
echo "   Aucun pari n'est sûr."
