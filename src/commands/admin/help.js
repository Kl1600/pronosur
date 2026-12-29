import {
  SlashCommandBuilder,
  ContainerBuilder,
  TextDisplayBuilder,
  MessageFlags
} from 'discord.js';
import config from '../../config/config.js';
import { appendSeparatorComponent, sendV2Container } from '../../utils/v2Helper.js';

function buildHelpContainer(prefix) {
  const p = prefix;
  const sections = [
    [
      `### AIDE - LISTE DES COMMANDES`,
      `-# Prefixe actuel : \`${p}\` - La plupart des commandes sont dispo en slash avec \`/\`, certaines aussi avec le prefixe.`
    ],
    [
      `### Tickets`,
      `> \`/ticket\` \`${p}ticket\` - Envoyer le panneau d'ouverture de ticket`,
      `> \`/r\` \`${p}r <message>\` - Repondre au joueur (les autres messages restent entre le staff)`,
      `> \`/ping\` \`${p}ping\` - Etre mentionne quand le joueur repond dans ce ticket`,
      `> \`/anonyme\` \`${p}anonyme [on/off]\` - Repondre en anonyme (« Staff ParisLife RP »)`,
      `> \`/add\` \`${p}add <joueur>\` - Ajouter un joueur du serveur principal au ticket`,
      `> \`/remove\` \`${p}remove <joueur>\` - Retirer un joueur ajoute au ticket`,
      `> \`/categorie\` \`${p}categorie <id>\` - Deplacer le ticket vers une autre categorie`,
      `> \`/close\` \`${p}close\` - Fermer le ticket du salon staff actuel`,
      `> \`/rename\` \`${p}rename <nom>\` - Renommer le salon actuel`
    ],
    [
      `### Serveur staff`,
      `> \`/setup\` - Creer les roles et salons du serveur staff`,
      `> \`/sync\` - Forcer la synchronisation des categories ticket et du panneau (faite aussi au demarrage)`
    ],
    [
      `### Moderation`,
      `> \`/clear\` \`${p}clear\` - Vider tous les messages du salon`,
      `> \`/dm\` \`${p}dm <id> <message>\` - Envoyer un message prive a un utilisateur`,
      `> \`/antilink\` \`${p}antilink [on/off/toggle/status]\` - Activer ou desactiver le filtre de liens Discord`,
      `> \`/wllink\` \`${p}wllink [add/remove] <id>\` - Autoriser un membre a envoyer des liens Discord`,
      `> \`/wllinklist\` \`${p}wllinklist\` - Afficher la whitelist des liens Discord`,
      `> \`/bllink\` \`${p}bllink [add/remove] <id>\` - Bloquer un membre pour les liens Discord`,
      `> \`/ban\` \`${p}ban <id|@membre> [raison]\` - Bannir un membre`,
      `> \`/banlist\` \`${p}banlist\` - Afficher la liste des bannis`,
      `> \`/unban\` \`${p}unban <userId> [raison]\` - Debannir un utilisateur`,
      `> \`/kick\` \`${p}kick <id|@membre> [raison]\` - Expulser un membre`,
      `> \`/mute\` \`${p}mute <id|@membre> <duree> [raison]\` - Mettre en sourdine`,
      `> \`/unmute\` \`${p}unmute <id|@membre>\` - Retirer le mute`,
      `> \`/lock\` \`${p}lock [#salon] [raison]\` - Verrouiller un salon`,
      `> \`/unlock\` \`${p}unlock [#salon]\` - Deverrouiller un salon`,
      `> \`/renew\` \`${p}renew [#salon]\` - Dupliquer un salon et supprimer l'ancien`
    ],
    [
      `### Patch notes`,
      `> \`/patchnote\` - Envoyer un patch note dans le serveur`
    ],
    [
      `### Connexion`,
      `> \`/connect\` - Afficher le panneau de connexion au serveur`
    ],
    [
      `### Aide`,
      `> \`/help\` \`${p}help\` - Afficher cette liste`,
      `> \`/statut\` \`${p}statut\` - Changer le statut du bot`,
      `> \`/restart\` - Redemarrer le bot`
    ],
    [
      `-# Reserve aux owners du bot (role owner sur le serveur staff).`
    ]
  ];

  const container = new ContainerBuilder().setAccentColor(config.colors.primary);

  sections.forEach((section, index) => {
    container.addTextDisplayComponents(new TextDisplayBuilder().setContent(section.join('\n')));
    if (index < sections.length - 1) {
      appendSeparatorComponent(container);
    }
  });

  return container;
}

export const data = new SlashCommandBuilder()
  .setName('help')
  .setDescription('Afficher la liste de toutes les commandes disponibles');

export async function executeSlash(interaction) {
  await interaction.deferReply({ flags: MessageFlags.Ephemeral });
  const container = buildHelpContainer(config.prefix);

  return interaction.editReply({
    components: [container],
    flags: MessageFlags.IsComponentsV2 | MessageFlags.Ephemeral
  });
}

export async function executePrefix(message) {
  const container = buildHelpContainer(config.prefix);
  await sendV2Container(message.channel, container);
  await message.delete().catch(() => null);
}

export default { data, executeSlash, executePrefix };
