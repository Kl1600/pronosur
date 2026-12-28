import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import config from '../../config/config.js';
import { hasTicketManagementAccess, replyErr, prefixReply } from '../../services/moderationService.js';
import { addParticipantToTicket, suggestMainGuildMembers } from '../../services/ticketService.js';

export const data = new SlashCommandBuilder()
  .setName('add')
  .setDescription('Ajouter un joueur du serveur principal au ticket')
  .addStringOption(option =>
    option
      .setName('joueur')
      .setDescription('Joueur du serveur principal (tape son pseudo)')
      .setRequired(true)
      .setAutocomplete(true)
  );

export async function autocomplete(interaction) {
  const focused = interaction.options.getFocused();
  const choices = await suggestMainGuildMembers(interaction.client, interaction.channelId, focused);
  await interaction.respond(choices).catch(() => null);
}

export async function executeSlash(interaction) {
  if (!hasTicketManagementAccess(interaction.member)) {
    return replyErr(interaction, 'Permissions insuffisantes.');
  }

  await interaction.deferReply({ flags: MessageFlags.Ephemeral });
  const result = await addParticipantToTicket(
    interaction.client,
    interaction.channelId,
    interaction.options.getString('joueur', true),
    interaction.user
  );
  await interaction.editReply({ content: result }).catch(() => null);
}

export async function executePrefix(message, args) {
  if (!hasTicketManagementAccess(message.member)) {
    return prefixReply(message, 'Permissions insuffisantes.');
  }
  if (!args.length) {
    return prefixReply(message, `Utilisation : \`${config.prefix}add <id|@mention|pseudo>\``);
  }

  const result = await addParticipantToTicket(message.client, message.channel.id, args.join(' '), message.author);
  await prefixReply(message, result);
}

export default { data, autocomplete, executeSlash, executePrefix };
