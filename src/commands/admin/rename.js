import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import config from '../../config/config.js';
import { hasTicketManagementAccess, replyErr, prefixReply } from '../../services/moderationService.js';
import { renameTicketChannel } from '../../services/ticketService.js';

export const data = new SlashCommandBuilder()
  .setName('rename')
  .setDescription('Renommer le salon du ticket actuel')
  .addStringOption(o => o.setName('nom').setDescription('Nouveau nom du salon').setRequired(true).setMaxLength(90));

function describe(result) {
  if (result.error) return result.error;
  if (result.delayed) {
    return `Discord limite les renommages a 2 toutes les 10 minutes par salon : le salon passera a \`${result.newName}\` des que possible.`;
  }
  return `Salon renomme : \`${result.oldName}\` -> \`${result.newName}\``;
}

export async function executeSlash(interaction) {
  if (!hasTicketManagementAccess(interaction.member)) {
    return replyErr(interaction, 'Permissions insuffisantes.');
  }
  await interaction.deferReply({ flags: MessageFlags.Ephemeral });
  const result = await renameTicketChannel(interaction.client, interaction.channelId, interaction.options.getString('nom', true), interaction.user);
  await interaction.editReply({ content: describe(result) }).catch(() => null);
}

export async function executePrefix(message, args) {
  if (!hasTicketManagementAccess(message.member)) return prefixReply(message, 'Permissions insuffisantes.');
  const nom = args.join(' ').trim();
  if (!nom) return prefixReply(message, `Utilisation : \`${config.prefix}rename <nouveau-nom>\``);
  const result = await renameTicketChannel(message.client, message.channel.id, nom, message.author);
  if (result.error || result.delayed) await prefixReply(message, describe(result));
}

export default { data, executeSlash, executePrefix };
