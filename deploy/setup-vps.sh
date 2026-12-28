#!/bin/bash
# Prepare le VPS pour le bot ParisLife RP. A lancer UNE fois, avec l'utilisateur qui fera tourner le bot :
#   bash setup-vps.sh
# Installe Node.js 22 et pm2 (qui garde le bot allume et le relance au redemarrage du VPS),
# puis cree le dossier ~/parislife-bot. Le code y est ensuite envoye par GitHub Actions.
set -euo pipefail

DOSSIER="$HOME/parislife-bot"

echo "==> Node.js 22"
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 22 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi
node -v

echo "==> pm2"
if ! command -v pm2 >/dev/null; then
  sudo npm install -g pm2
fi

echo "==> Dossier du bot : $DOSSIER"
mkdir -p "$DOSSIER"

echo "==> Demarrage automatique de pm2 au redemarrage du VPS"
sudo env PATH="$PATH" pm2 startup systemd -u "$USER" --hp "$HOME" >/dev/null
echo
echo "Termine. Etapes suivantes :"
echo "  1. Cree le fichier $DOSSIER/.env (copie de .env.example, avec le token du bot)"
echo "  2. Lance le deploiement depuis GitHub (onglet Actions > Deploy bot > Run workflow)"
