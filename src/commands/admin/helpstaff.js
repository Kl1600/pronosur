import {
  ContainerBuilder,
  MessageFlags,
  SlashCommandBuilder,
  TextDisplayBuilder
} from 'discord.js';
import config from '../../config/config.js';
import { hasTicketManagementAccess, prefixReply, replyErr } from '../../services/moderationService.js';
import { appendSeparatorComponent, sendV2Container } from '../../utils/v2Helper.js';

function buildStaffHelpContainer(prefix) {
  const container = new ContainerBuilder()
    .setAccentColor(config.colors.primary)
    .addTextDisplayComponents(
      new TextDisplayBuilder().setContent(
        '### COMMANDES STAFF\n-# Commandes disponibles pour l’équipe de gestion des tickets.'
      )
    );

  appendSeparatorComponent(container);
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent([
      '### TICKETS',
      `-# Les messages du salon restent entre le staff. Pour repondre au joueur : \`/r\` ou \`${prefix}r <message>\`.`,
      `> \`/r\` \`${prefix}r <message>\` - Repondre au joueur (modifiable apres envoi)`,
      `> \`/anonyme\` \`${prefix}anonyme [on/off]\` - Repondre en anonyme (« Staff ParisLife RP »)`,
      `> \`/add\` \`${prefix}add <joueur>\` - Ajouter un joueur du serveur principal`,
      `> \`/remove\` \`${prefix}remove <joueur>\` - Retirer un joueur ajoute`,
      `> \`/categorie\` \`${prefix}categorie <id>\` - Deplacer le ticket vers une autre categorie`,
      `> \`/rename\` \`${prefix}rename <nom>\` - Renommer le ticket`,
      `> \`/close\` \`${prefix}close\` - Fermer le ticket`
    ].join('\n'))
  );

  appendSeparatorComponent(container);
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent([
      '### MODÉRATION',
      `> \`/mute\` \`${prefix}mute <id|@membre> <durée> [raison]\` - Mettre en sourdine`,
      `> \`/unmute\` \`${prefix}unmute <id|@membre> [raison]\` - Retirer le mute`,
      '> Menu utilisateur `mute_user` - Mettre un membre en sourdine'
    ].join('\n'))
  );


  return container;
}

export const data = new SlashCommandBuilder()
  .setName('helpstaff')
  .setDescription('Afficher les commandes disponibles pour le staff')
  .setDMPermission(false);

export async function executeSlash(interaction) {
  if (!hasTicketManagementAccess(interaction.member)) {
    return replyErr(interaction, 'Permissions insuffisantes.');
  }

  return interaction.reply({
    components: [buildStaffHelpContainer(config.prefix)],
    flags: MessageFlags.IsComponentsV2 | MessageFlags.Ephemeral
  });
}

export async function executePrefix(message) {
  if (!hasTicketManagementAccess(message.member)) {
    return prefixReply(message, 'Permissions insuffisantes.');
  }

  return sendV2Container(message.channel, buildStaffHelpContainer(config.prefix));
}

export default {
  data,
  executeSlash,
  executePrefix
};
