import { MessageFlags } from 'discord.js';
import config from '../config/config.js';
import { getLanguage, t } from '../utils/language.js';
import { createErrorContainer } from '../utils/v2Helper.js';
import { replyPermissionDenied } from '../services/moderationService.js';
import { isBotOwnerAsync } from '../utils/owner.js';

/**
 * Check if the member has the required permission role to execute commands.
 * If permission is denied, sends a localized response.
 * 
 * @param {any} context Discord interaction or message
 * @param {any} member The guild member executing the command
 * @returns {Promise<boolean>} Resolves to true if allowed, false otherwise
 */
export async function checkPermissions(context, member) {
  if (!context.guild || !member) {
    const lang = await getLanguage(member);
    const msg = t(lang, 'errors.only_guild');
    if (typeof context.reply === 'function') {
      const container = createErrorContainer(msg);
      await context.reply({ components: [container], flags: MessageFlags.IsComponentsV2 | MessageFlags.Ephemeral }).catch(() => null);
    }
    return false;
  }

  // Owner du bot (role sur le serveur staff) ou role admin du serveur courant
  const hasRole = (config.roles.admin && member.roles.cache.has(config.roles.admin))
    || await isBotOwnerAsync(member);
  if (!hasRole) {
    const staffGuild = member.client?.guilds.cache.get(config.staffGuildId);
    const staffMember = await staffGuild?.members.fetch(member.id).catch(() => null);
    console.warn(
      `[PERMISSION] Refus pour ${member.user?.tag || member.id} | serveur staff: ${config.staffGuildId || 'NON CONFIGURE'}` +
      ` (${staffGuild ? 'trouve' : 'INTROUVABLE'}) | membre du staff: ${staffMember ? 'oui' : 'non'}` +
      ` | role owner ${config.roles.owner}: ${staffMember?.roles.cache.has(config.roles.owner) ? 'oui' : 'non'}`
    );
    await replyPermissionDenied(context);
    return false;
  }

  return true;
}

export default {
  checkPermissions
};
