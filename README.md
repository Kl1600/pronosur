# Bot Discord ParisLife RP

## Lancer en local
```
npm install
node index.js
```
Le fichier `.env` (copie de `.env.example`) doit contenir le token du bot.

## Hebergement sur le VPS
Une seule fois, sur le VPS :
1. `bash setup-vps.sh` (dossier `deploy/`) : installe Node.js 22 et pm2.
2. Creer `~/parislife-bot/.env` avec le token et les ID.

Dans GitHub > Settings > Secrets and variables > Actions, ajouter :
- `VPS_HOST` : adresse du VPS
- `VPS_USER` : utilisateur SSH (ex : ubuntu)
- `VPS_SSH_KEY` : cle privee SSH autorisee sur le VPS

Ensuite chaque envoi sur `main` met le bot a jour et le relance (onglet Actions > Deploy bot).

Sur le VPS : `pm2 logs parislife-bot` pour voir les logs, `pm2 restart parislife-bot` pour relancer.
