import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import { checkPermissions } from '../../middlewares/permissionCheck.js';
import { sendV2Container } from '../../utils/v2Helper.js';
import { buildTicketPanelContainer } from '../../services/ticketService.js';

export default {
  data: new SlashCommandBuilder()
    .setName('ticket')
    .setDescription('Envoyer le panneau d\'ouverture de ticket'),

  async executeSlash(interaction, lang) {
    if (!await checkPermissions(interaction, interaction.member)) return;
    await sendV2Container(interaction.channel, await buildTicketPanelContainer());
    await interaction.reply({ content: 'Panneau de ticket envoye.', flags: MessageFlags.Ephemeral });
  },

  async executePrefix(message, args, lang) {
    if (!await checkPermissions(message, message.member)) return;
    await message.delete().catch(() => null);
    await sendV2Container(message.channel, await buildTicketPanelContainer());
  }
};
