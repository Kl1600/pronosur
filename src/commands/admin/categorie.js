import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import config from '../../config/config.js';
import { hasTicketManagementAccess, replyErr, prefixReply } from '../../services/moderationService.js';
import { moveTicketCategory } from '../../services/ticketService.js';

export const data = new SlashCommandBuilder()
  .setName('categorie')
  .setDescription('Deplacer le ticket actuel vers une autre categorie')
  .addStringOption(option =>
    option
      .setName('categorie')
      .setDescription('Nouvelle categorie du ticket')
      .setRequired(true)
      .addChoices(...config.ticketCategories.slice(0, 25).map(c => ({ name: c.label, value: c.id })))
  );

export async function executeSlash(interaction) {
  if (!hasTicketManagementAccess(interaction.member)) {
    return replyErr(interaction, 'Permissions insuffisantes.');
  }
  await interaction.deferReply({ flags: MessageFlags.Ephemeral });
  const result = await moveTicketCategory(
    interaction.client,
    interaction.channelId,
    interaction.options.getString('categorie', true),
    interaction.user
  );
  await interaction.editReply({ content: result }).catch(() => null);
}

export async function executePrefix(message, args) {
  if (!hasTicketManagementAccess(message.member)) {
    return prefixReply(message, 'Permissions insuffisantes.');
  }
  if (!args.length) {
    return prefixReply(
      message,
      `Utilisation : \`${config.prefix}categorie <id>\`\nCategories : ${config.ticketCategories.map(c => `\`${c.id}\` (${c.label})`).join(', ')}`
    );
  }
  const result = await moveTicketCategory(message.client, message.channel.id, args.join(' '), message.author);
  await prefixReply(message, result);
}

export default { data, executeSlash, executePrefix };
