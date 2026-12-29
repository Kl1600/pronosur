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
      new TextDisplayBuilder().setContent([
        '## Aide staff ParisLife RP',
        `-# Commandes de l'équipe staff (rôle Staff du serveur staff). Elles marchent en \`/\` et avec le préfixe \`${prefix}\`.`
      ].join('\n'))
    );

  appendSeparatorComponent(container);
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent([
      '***__Comment marchent les tickets :__***',
      '**1.** Le joueur ouvre un ticket : il parle au bot en MP, ses messages arrivent dans le salon du ticket.',
      `**2.** Les messages normaux du salon restent **entre le staff**. Seuls \`/r\` et \`${prefix}r\` partent au joueur.`,
      `**3.** Une réponse se modifie après envoi : bouton **Modifier** sous la copie \`/r\`, ou modifie ton message \`${prefix}r\`.`,
      '**4.** Boutons du panneau : **Ajouter** / **Retirer** un joueur, **Fermer** le ticket (salon supprimé 3 s après).'
    ].join('\n'))
  );

  appendSeparatorComponent(container);
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent([
      '### Tickets',
      `> \`/r\` \`${prefix}r <message>\` - Répondre au joueur`,
      `> \`/anonyme\` \`${prefix}anonyme [on/off]\` - Répondre en « Staff ParisLife RP »`,
      `> \`/add\` \`${prefix}add <joueur>\` - Ajouter un joueur du serveur principal`,
      `> \`/remove\` \`${prefix}remove <joueur>\` - Retirer un joueur ajouté`,
      `> \`/categorie\` \`${prefix}categorie <id>\` - Déplacer le ticket dans une autre catégorie`,
      `> \`/rename\` \`${prefix}rename <nom>\` - Renommer le salon du ticket`,
      `> \`/close\` \`${prefix}close\` - Fermer le ticket`
    ].join('\n'))
  );

  appendSeparatorComponent(container);
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent([
      '### Modération',
      `> \`/mute\` \`${prefix}mute <membre> <durée> [raison]\` - Mettre en sourdine`,
      `> \`/unmute\` \`${prefix}unmute <membre>\` - Retirer le mute`,
      `> \`/kick\` \`${prefix}kick <membre> [raison]\` - Expulser un membre`,
      `> \`/clear\` \`${prefix}clear\` - Vider les messages du salon`,
      `> \`/lock\` \`${prefix}lock [#salon] [raison]\` - Verrouiller un salon`,
      `> \`/unlock\` \`${prefix}unlock [#salon]\` - Déverrouiller un salon`,
      `> \`/wllinklist\` \`${prefix}wllinklist\` - Voir qui peut envoyer des liens Discord`,
      '> Clic droit sur un membre > **Applications** : `mute_user`, `unmute_user`, `kick_user`'
    ].join('\n'))
  );

  appendSeparatorComponent(container);
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent(
      '-# Ban, unban, DM, antilink, `/setup` et `/sync` sont réservés aux owners du bot.'
    )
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
