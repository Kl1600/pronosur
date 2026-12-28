import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import { checkPermissions } from '../../middlewares/permissionCheck.js';
import { handleSetup } from '../../services/ticketService.js';

export default {
  data: new SlashCommandBuilder()
    .setName('setup')
    .setDescription('Cree tous les roles et salons du serveur staff automatiquement'),

  async executeSlash(interaction, lang) {
    if (!await checkPermissions(interaction, interaction.member)) return;
    await handleSetup(interaction);
  }
};
