import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import config from '../../config/config.js';
import { hasTicketManagementAccess, replyErr, prefixReply } from '../../services/moderationService.js';
import { sendStaffReply } from '../../services/ticketService.js';

export const data = new SlashCommandBuilder()
  .setName('r')
  .setDescription('Repondre au joueur du ticket (les autres messages du salon restent entre le staff)')
  .addStringOption(option =>
    option
      .setName('message')
      .setDescription('Message envoye en MP au joueur')
      .setRequired(true)
      .setMaxLength(4000)
  )
  .addAttachmentOption(option =>
    option
      .setName('fichier')
      .setDescription('Image ou fichier a joindre')
      .setRequired(false)
  )
  .addBooleanOption(option =>
    option
      .setName('anonyme')
      .setDescription('Le joueur voit "Staff ParisLife RP" au lieu de ton nom (par defaut : ton mode /anonyme)')
      .setRequired(false)
  );

export async function executeSlash(interaction) {
  if (!hasTicketManagementAccess(interaction.member)) {
    return replyErr(interaction, 'Permissions insuffisantes.');
  }

  await interaction.deferReply({ flags: MessageFlags.Ephemeral });
  const attachment = interaction.options.getAttachment('fichier');
  const files = attachment ? [{ attachment: attachment.url, name: attachment.name }] : [];

  const result = await sendStaffReply(
    interaction.client,
    interaction.channel,
    interaction.user,
    interaction.options.getString('message', true),
    files,
    null,
    interaction.options.getBoolean('anonyme')
  );

  if (result.error) {
    return interaction.editReply({ content: result.error }).catch(() => null);
  }
  await interaction.deleteReply().catch(() => null);
}

export async function executePrefix(message) {
  if (!hasTicketManagementAccess(message.member)) {
    return prefixReply(message, 'Permissions insuffisantes.');
  }

  const content = message.content.slice(config.prefix.length).replace(/^r\b/i, '').trim();
  const files = [...message.attachments.values()].map(a => ({ attachment: a.url, name: a.name }));
  if (!content && !files.length) {
    return prefixReply(message, `Utilisation : \`${config.prefix}r <message>\``);
  }

  const result = await sendStaffReply(message.client, message.channel, message.author, content, files, message);
  if (result.error) {
    await prefixReply(message, result.error);
  }
}

export const keepMessage = true;

export default { data, executeSlash, executePrefix, keepMessage };
