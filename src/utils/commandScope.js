import config from '../config/config.js';

// Commandes de moderation desactivees sur le serveur principal (elles restent sur le serveur staff).
export const MAIN_GUILD_DISABLED_COMMANDS = new Set([
  'ban', 'ban_user', 'unban', 'banlist',
  'kick', 'kick_user',
  'mute', 'mute_user', 'unmute', 'unmute_user',
  'lock', 'unlock',
  'antilink', 'bllink', 'wllink', 'wllinklist'
]);

export function isCommandDisabledIn(commandName, guildId) {
  if (!guildId || guildId !== config.guildId) return false;
  return MAIN_GUILD_DISABLED_COMMANDS.has(String(commandName || '').toLowerCase());
}

// Liste des commandes slash a enregistrer sur un serveur
export function commandsForGuild(commands, guildId) {
  return (commands || []).filter(cmd => !isCommandDisabledIn(cmd?.name, guildId));
}
