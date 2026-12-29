import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import { hasTicketManagementAccess, replyErr, prefixReply } from '../../services/moderationService.js';
import { toggleTicketPing } from '../../services/ticketService.js';

export const data = new SlashCommandBuilder()
  .setName('ping')
  .setDescription('Etre mentionne dans ce ticket a chaque message du joueur (ou couper)');

function describe(result) {
  if (result.error) return result.error;
  return result.enabled
    ? 'Ping **active** : tu seras mentionne a chaque message du joueur dans ce ticket. Retape la commande pour couper.'
    : 'Ping **coupe** pour ce ticket.';
}

export async function executeSlash(interaction) {
  if (!hasTicketManagementAccess(interaction.member)) {
    return replyErr(interaction, 'Permissions insuffisantes.');
  }
  const result = toggleTicketPing(interaction.channelId, interaction.user.id);
  await interaction.reply({ content: describe(result), flags: MessageFlags.Ephemeral });
}

export async function executePrefix(message) {
  if (!hasTicketManagementAccess(message.member)) {
    return prefixReply(message, 'Permissions insuffisantes.');
  }
  const result = toggleTicketPing(message.channel.id, message.author.id);
  await prefixReply(message, describe(result));
}

export default { data, executeSlash, executePrefix };
