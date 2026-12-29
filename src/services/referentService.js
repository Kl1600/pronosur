import { ChannelType, PermissionFlagsBits } from 'discord.js';
import config from '../config/config.js';
import * as logger from '../utils/logger.js';

// « ❯ Référent streamers/anim » -> « referent streamers anim »
function normalizeName(name) {
  return String(name || '')
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .toLowerCase().replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim();
}

const REFERENT_ALLOW = [
  PermissionFlagsBits.ViewChannel,
  PermissionFlagsBits.SendMessages,
  PermissionFlagsBits.ReadMessageHistory,
  PermissionFlagsBits.AttachFiles,
  PermissionFlagsBits.EmbedLinks,
  PermissionFlagsBits.AddReactions
];

/**
 * Pour chaque referent de la config : verifie (ou cree) son role, puis cree son salon
 * dans la categorie des referents et lui donne acces. Seuls ces salons sont touches.
 */
export async function syncReferents(client) {
  const { categoryId, roles } = config.referents || {};
  if (!categoryId || !roles?.length) return;

  const category = await client.channels.fetch(categoryId).catch(() => null);
  if (!category || category.type !== ChannelType.GuildCategory) {
    logger.warn(`[REFERENTS] Categorie ${categoryId} introuvable (le bot doit etre sur ce serveur et la voir).`);
    return;
  }

  const guild = category.guild;
  await guild.roles.fetch().catch(() => null);
  await guild.channels.fetch().catch(() => null);
  const results = [];

  for (const ref of roles) {
    try {
      let role = guild.roles.cache.find(r => normalizeName(r.name) === normalizeName(ref.label));
      if (!role) {
        role = await guild.roles.create({
          name: `❯ ${ref.label}`,
          color: ref.color,
          mentionable: true,
          reason: 'Referents ParisLife RP'
        });
        results.push(`role ${ref.label} cree`);
      }

      const overwrites = [
        { id: guild.id, deny: [PermissionFlagsBits.ViewChannel] },
        { id: role.id, allow: REFERENT_ALLOW }
      ];
      const channelName = `referent-${ref.key}`;
      const channel = guild.channels.cache.find(c => c.parentId === category.id && c.name === channelName);

      if (channel) {
        await channel.permissionOverwrites.set(overwrites);
      } else {
        await guild.channels.create({
          name: channelName,
          type: ChannelType.GuildText,
          parent: category.id,
          topic: `Salon des ${ref.label}`,
          permissionOverwrites: overwrites,
          reason: 'Referents ParisLife RP'
        });
        results.push(`salon ${channelName} cree`);
      }
    } catch (err) {
      results.push(`${ref.label} : erreur (${err.message})`);
    }
  }

  logger.info(`[REFERENTS] ${roles.length} referents synchronises${results.length ? ` : ${results.join(', ')}` : ''}`);
}

export default { syncReferents };
