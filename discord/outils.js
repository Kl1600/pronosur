import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ICI = path.dirname(fileURLToPath(import.meta.url));
export const RACINE = path.resolve(ICI, '..'); // /opt/pronosur
const F_ETAT = path.join(RACINE, 'etat_discord.json');

export const log = (...a) => console.log(new Date().toLocaleString('fr-FR', { timeZone: 'Europe/Paris' }), ...a);

export const etat = (() => {
  // les identifiants Discord écrits en nombres par le 1er bot (Python) dépassent la précision de JavaScript :
  // on les relit comme du texte avant de décoder le JSON
  try {
    return JSON.parse(fs.readFileSync(F_ETAT, 'utf8').replace(/([:\[,]\s*)(\d{15,})(?=\s*[,}\]])/g, '$1"$2"'));
  } catch { return {}; }
})();

export function sauver() {
  fs.writeFileSync(`${F_ETAT}.tmp`, JSON.stringify(etat, null, 1));
  fs.renameSync(`${F_ETAT}.tmp`, F_ETAT);
}

export function lireToken() {
  if (process.env.DISCORD_TOKEN) return process.env.DISCORD_TOKEN.trim();
  try { return fs.readFileSync(path.join(RACINE, 'token_discord.txt'), 'utf8').trim(); } catch { return ''; }
}
