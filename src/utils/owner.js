import { PermissionFlagsBits } from 'discord.js';
import config from '../config/config.js';
import * as logger from './logger.js';

function resolveIds(target) {
  const userId = target?.user?.id || target?.author?.id || target?.id || null;
  const client = target?.client || null;
  return { userId, client };
}

/**
 * Owner du bot = membre qui a le role owner sur le serveur staff.
 * Version synchrone : utilise le cache des membres du serveur staff.
 */
export function isBotOwner(target) {
  const { userId, client } = resolveIds(target);
  if (userId && config.roles.ownerIds?.includes(userId)) return true;
  if (!config.roles.owner || !config.staffGuildId) return false;
  if (!userId || !client) return false;
  const staffGuild = client.guilds.cache.get(config.staffGuildId);
  const member = staffGuild?.members.cache.get(userId);
  return Boolean(member?.roles.cache.has(config.roles.owner));
}

/**
 * Version asynchrone : va chercher le membre sur le serveur staff s'il n'est pas en cache.
 */
export async function isBotOwnerAsync(target) {
  if (isBotOwner(target)) return true;  // inclut les owners par ID
  if (!config.roles.owner || !config.staffGuildId) return false;
  const { userId, client } = resolveIds(target);
  if (!userId || !client) return false;
  const staffGuild = client.guilds.cache.get(config.staffGuildId)
    || await client.guilds.fetch(config.staffGuildId).catch(() => null);
  const member = await staffGuild?.members.fetch(userId).catch(() => null);
  return Boolean(member?.roles.cache.has(config.roles.owner));
}

/**
 * Membre de l'equipe staff : role Staff (ROLE_STAFF) sur le serveur staff, quel que soit
 * le serveur ou la commande est tapee. Les owners comptent aussi.
 */
export function isStaffMember(target) {
  if (isBotOwner(target)) return true;
  const { userId, client } = resolveIds(target);
  if (!userId || !config.roles.staff) return false;
  if (target?.roles?.cache?.has?.(config.roles.staff)) return true;
  const staffGuild = client?.guilds.cache.get(config.staffGuildId);
  const member = staffGuild?.members.cache.get(userId);
  return Boolean(member?.roles.cache.has(config.roles.staff));
}

/**
 * Charge les membres du serveur staff au demarrage pour que les verifications soient instantanees.
 */
export async function warmOwnerCache(client) {
  if (!config.staffGuildId) return;
  try {
    const staffGuild = await client.guilds.fetch(config.staffGuildId);
    await staffGuild.members.fetch();
  } catch (err) {
    logger.error('Impossible de charger les membres du serveur staff:', err);
  }
}

/**
 * Exempte des filtres automatiques (mentions de masse, liens, images) :
 * owners du bot et administrateurs Discord du serveur.
 */
export function isFilterExempt(message) {
  const member = message.member;
  if (isBotOwner(member || message.author)) return true;
  if (isBotOwner({ id: message.author?.id, client: message.client })) return true;
  return Boolean(member?.permissions?.has?.(PermissionFlagsBits.Administrator));
}
