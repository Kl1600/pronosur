import { SlashCommandBuilder, MessageFlags } from 'discord.js';
import config from '../../config/config.js';
import { hasTicketManagementAccess, replyErr, prefixReply } from '../../services/moderationService.js';
import { isAnonymousStaff, setAnonymousStaff } from '../../services/ticketService.js';

export const data = new SlashCommandBuilder()
  .setName('anonyme')
  .setDescription('Activer ou couper le mode anonyme pour tes reponses /r et +r')
  .addBooleanOption(option =>
    option
      .setName('actif')
      .setDescription('Activer (oui) ou couper (non). Sans choix : bascule')
      .setRequired(false)
  );

function statusText(enabled) {
  return enabled
    ? 'Mode anonyme **active** : tes reponses `/r` et `' + config.prefix + 'r` apparaitront au joueur comme « Staff ParisLife RP ».'
    : 'Mode anonyme **coupe** : tes reponses afficheront ton nom.';
}

export async function executeSlash(interaction) {
  if (!hasTicketManagementAccess(interaction.member)) {
    return replyErr(interaction, 'Permissions insuffisantes.');
  }
  const wanted = interaction.options.getBoolean('actif');
  const enabled = setAnonymousStaff(interaction.user.id, wanted ?? !isAnonymousStaff(interaction.user.id));
  await interaction.reply({ content: statusText(enabled), flags: MessageFlags.Ephemeral });
}

export async function executePrefix(message, args) {
  if (!hasTicketManagementAccess(message.member)) {
    return prefixReply(message, 'Permissions insuffisantes.');
  }
  const arg = (args[0] || '').toLowerCase();
  const wanted = ['on', 'oui', 'actif'].includes(arg) ? true : ['off', 'non'].includes(arg) ? false : null;
  const enabled = setAnonymousStaff(message.author.id, wanted ?? !isAnonymousStaff(message.author.id));
  await prefixReply(message, statusText(enabled));
}

export default { data, executeSlash, executePrefix };
