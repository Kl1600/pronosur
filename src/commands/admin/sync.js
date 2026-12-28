import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import { checkPermissions } from '../../middlewares/permissionCheck.js';
import { handleSync } from '../../services/ticketService.js';

export default {
  data: new SlashCommandBuilder()
    .setName('sync')
    .setDescription('Synchronise les categories ticket sur le serveur staff et le panneau'),

  async executeSlash(interaction, lang) {
    if (!await checkPermissions(interaction, interaction.member)) return;
    await handleSync(interaction);
  }
};
