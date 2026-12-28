import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import { hasTicketManagementAccess, replyErr, prefixReply } from '../../services/moderationService.js';
import { closeTicketFromChannel } from '../../services/ticketService.js';

export const data = new SlashCommandBuilder()
  .setName('close')
  .setDescription('Fermer le ticket du salon actuel');

export async function executeSlash(interaction) {
  if (!hasTicketManagementAccess(interaction.member)) {
    return replyErr(interaction, 'Permissions insuffisantes.');
  }

  await interaction.deferReply({ flags: MessageFlags.Ephemeral });
  const closed = await closeTicketFromChannel(interaction.client, interaction.channelId, interaction.user.tag);
  if (!closed) {
    return interaction.editReply({ content: 'Ce salon n\'est pas un ticket.' }).catch(() => null);
  }
  await interaction.editReply({ content: 'Ticket ferme.' }).catch(() => null);
}

export async function executePrefix(message) {
  if (!hasTicketManagementAccess(message.member)) {
    return prefixReply(message, 'Permissions insuffisantes.');
  }

  const closed = await closeTicketFromChannel(message.client, message.channel.id, message.author.tag);
  if (!closed) {
    await prefixReply(message, 'Ce salon n\'est pas un ticket.');
  }
}

export default { data, executeSlash, executePrefix };
