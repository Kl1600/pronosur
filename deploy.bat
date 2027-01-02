@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo === Envoi du bot ParisLife RP sur le VPS ===
echo (tape le mot de passe du VPS quand il est demande)
echo.
tar -cf - index.js package.json package-lock.json src scripts | ssh ubuntu@vps-52f8dc50.vps.ovh.net "cd ~/parislife-bot && tar -xf - && npm ci --omit=dev --no-audit --no-fund --loglevel=error && pm2 restart parislife-bot && sleep 5 && pm2 logs parislife-bot --lines 15 --nostream"
echo.
if errorlevel 1 (echo === ERREUR : le deploiement a echoue, regarde le message ci-dessus ===) else (echo === Bot mis a jour et relance ===)
echo.
pause
