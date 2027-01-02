import {
  ChannelType,
  PermissionFlagsBits,
  ActionRowBuilder,
  ButtonBuilder,
  ButtonStyle,
  ContainerBuilder,
  StringSelectMenuBuilder,
  ModalBuilder,
  TextInputBuilder,
  TextInputStyle,
  TextDisplayBuilder,
  MessageFlags,
  EmbedBuilder,
  Events
} from 'discord.js';
import { sendV2Container, editV2ChannelMessage, appendSeparatorComponent, skipV2Footer } from '../utils/v2Helper.js';
import config from '../config/config.js';
import dbService from '../database/dbProxy.js';
import { logTicket } from './logService.js';
import { generateTranscript } from '../utils/transcriptor.js';
import * as logger from '../utils/logger.js';
import fs from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';

const __dirname = dirname(fileURLToPath(import.meta.url));

// ── Stockage en memoire (tickets actifs) ──────────────────────
const activeTickets = new Map();   // userId -> ticket data
const channelToUser = new Map();   // staffChannelId -> userId
const participantToOwner = new Map(); // joueur ajoute -> userId du createur du ticket
const sourceToReply = new Map(); // id du message +r du staff -> { ownerId, replyId }
const staffCategoryIds = new Map(); // categoryId -> discordCategoryChannelId
let ticketCounter = 0;
let panelMessageId = null; // panneau ticket sur le serveur principal
const anonymousStaff = new Set(); // membres du staff en mode anonyme

const dataPath = join(__dirname, '../../data.json');

// ── Persistence ───────────────────────────────────────────────
export function loadTicketData() {
  if (fs.existsSync(dataPath)) {
    try {
      const data = JSON.parse(fs.readFileSync(dataPath, 'utf-8'));
      if (data.staffCategoryIds) {
        for (const [k, v] of Object.entries(data.staffCategoryIds)) {
          staffCategoryIds.set(k, v);
        }
      }
      if (data.activeTickets) {
        for (const [k, v] of Object.entries(data.activeTickets)) {
          v.participants = v.participants || {};
          activeTickets.set(k, v);
          if (v.staffChannelId) channelToUser.set(v.staffChannelId, k);
          for (const participantId of Object.keys(v.participants)) participantToOwner.set(participantId, k);
          v.replies = v.replies || {};
          for (const [replyId, reply] of Object.entries(v.replies)) {
            if (reply.sourceMessageId) sourceToReply.set(reply.sourceMessageId, { ownerId: k, replyId });
          }
        }
      }
      if (staffCategoryIds.has('ticket') && !staffCategoryIds.has('support')) {
        staffCategoryIds.set('support', staffCategoryIds.get('ticket'));
        staffCategoryIds.delete('ticket');
      }
      ticketCounter = Number(data.ticketCounter) || 0;
      panelMessageId = data.panelMessageId || null;
      for (const id of data.anonymousStaff || []) anonymousStaff.add(id);
      logger.info('[TICKETS] Donnees chargees');
    } catch {
      logger.info('[TICKETS] Pas de donnees sauvegardees');
    }
  }
}

function saveTicketData() {
  const data = {
    staffCategoryIds: Object.fromEntries(staffCategoryIds),
    anonymousStaff: [...anonymousStaff],
    panelMessageId,
    activeTickets: Object.fromEntries(activeTickets),
    ticketCounter
  };
  fs.writeFileSync(dataPath, JSON.stringify(data, null, 2));
}

// ── Permissions des salons ticket (Staff + Support) ───────────
const TICKET_ALLOW = [
  PermissionFlagsBits.ViewChannel,
  PermissionFlagsBits.SendMessages,
  PermissionFlagsBits.ReadMessageHistory,
  PermissionFlagsBits.AttachFiles
];

// Roles du staff reconnus par leur nom (accents et symboles ignores : « ❯ Modérateur » -> moderateur)
const STAFF_ROLE_PATTERN = /\b(staffs?|support|moderateurs?|moderatrices?|modos?|admins?|administrateurs?|administratrices?|gerants?|gerantes?|fondateurs?|fondatrices?|developpeurs?|developpeuses?|devs?)\b/;

function normalizeRoleName(name) {
  return String(name || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9 ]+/g, ' ').trim();
}

function staffRoleIds(staffGuild) {
  const ids = new Set();
  const staffRoleId = config.roles.staff || config.tickets.supportRoleId;
  if (staffRoleId) ids.add(staffRoleId);
  for (const extra of String(process.env.TICKET_EXTRA_ROLES || '').split(',').map(v => v.trim()).filter(Boolean)) ids.add(extra);
  for (const role of staffGuild.roles?.cache?.values?.() || []) {
    if (role.managed || role.id === staffGuild.id) continue;
    if (STAFF_ROLE_PATTERN.test(normalizeRoleName(role.name))) ids.add(role.id);
  }
  return [...ids];
}

function ticketPermissionOverwrites(staffGuild) {
  return [
    { id: staffGuild.id, deny: [PermissionFlagsBits.ViewChannel] },
    ...staffRoleIds(staffGuild).map(id => ({ id, allow: TICKET_ALLOW }))
  ];
}

// ── Permissions des categories du serveur staff (General, Moderation...) ──
const SECTION_ALLOW = [
  PermissionFlagsBits.ViewChannel,
  PermissionFlagsBits.SendMessages,
  PermissionFlagsBits.ReadMessageHistory,
  PermissionFlagsBits.AttachFiles,
  PermissionFlagsBits.Connect,
  PermissionFlagsBits.Speak
];

function rolesMatching(guild, pattern) {
  return [...(guild.roles?.cache?.values?.() || [])]
    .filter(r => !r.managed && r.id !== guild.id && pattern.test(normalizeRoleName(r.name)))
    .map(r => r.id);
}

function sectionOverwrites(guild, roleIds) {
  return [
    { id: guild.id, deny: [PermissionFlagsBits.ViewChannel] },
    ...[...new Set(roleIds)].map(id => ({ id, allow: SECTION_ALLOW }))
  ];
}

// Qui voit quoi sur le serveur staff
function staffSectionsPerms(guild) {
  const allStaff = staffRoleIds(guild);
  const support = rolesMatching(guild, /\bsupport\b/);
  return {
    general: sectionOverwrites(guild, allStaff),
    moderation: sectionOverwrites(guild, allStaff.filter(id => !support.includes(id))),
    developpement: sectionOverwrites(guild, rolesMatching(guild, /\b(developpeurs?|developpeuses?|devs?)\b/)),
    direction: sectionOverwrites(guild, rolesMatching(guild, /^(fondateurs?|fondatrices?|gerants?|gerantes?)$/))
  };
}

/**
 * Remet les permissions des categories General / Moderation / Developpement / Direction
 * (trouvees par leur nom, accents ignores) et de tous leurs salons.
 */
export async function syncStaffSections(guild) {
  await guild.roles.fetch().catch(() => null);
  await guild.channels.fetch().catch(() => null);
  const perms = staffSectionsPerms(guild);
  const updated = [];
  for (const category of guild.channels.cache.filter(c => c.type === ChannelType.GuildCategory).values()) {
    const key = normalizeRoleName(category.name).replace(/\s+/g, '');
    if (!perms[key]) continue;
    await category.permissionOverwrites.set(perms[key]).catch(() => null);
    for (const child of guild.channels.cache.filter(c => c.parentId === category.id).values()) {
      await child.permissionOverwrites.set(perms[key]).catch(() => null);
    }
    updated.push(category.name);
  }
  return updated;
}

// ── Participants (joueurs ajoutes par le staff) ───────────────
function ownerOf(userId) {
  if (activeTickets.has(userId)) return userId;
  return participantToOwner.get(userId) || null;
}

function isInTicket(userId) {
  return Boolean(ownerOf(userId));
}

function ticketPlayerIds(ownerId, ticket) {
  return [ownerId, ...Object.keys(ticket.participants || {})];
}

// ── Compteur de tickets ───────────────────────────────────────

async function getNextTicketNumber() {
  ticketCounter++;
  saveTicketData();
  return ticketCounter;
}

// ── Panneau ticket V2 (serveur principal) ─────────────────────
export async function buildTicketPanelContainer() {
  const intro = new TextDisplayBuilder().setContent([
    '## Centre d\'assistance ParisLife RP',
    'Besoin d\'**aide**, d\'un **remboursement** ou d\'une **réponse du staff** ? Ouvre un ticket, un membre de l\'équipe prend le relais en message privé.'
  ].join('\n'));

  const steps = new TextDisplayBuilder().setContent([
    '***__Comment ça marche :__***',
    '**1.** Choisis ta demande dans le menu ci-dessous.',
    '**2.** Le bot t\'envoie un message privé.',
    '**3.** Explique ta demande : le staff te répond directement en MP.',
    '',
    '**Important :** un ticket vide, hors sujet ou dans la mauvaise catégorie est fermé sans réponse.',
    '',
    '*Plus ta demande est claire, plus la réponse est rapide.*',
    '-# Pense à activer tes messages privés pour recevoir les réponses.'
  ].join('\n'));

  const selectMenu = new StringSelectMenuBuilder()
    .setCustomId('ticket_category_select')
    .setPlaceholder('Choisis ta demande')
    .setMinValues(1)
    .setMaxValues(1);

  for (const cat of config.ticketCategories) {
    selectMenu.addOptions({
      label: cat.label,
      description: cat.description,
      value: cat.id
    });
  }

  const container = new ContainerBuilder()
    .setAccentColor(config.colors.primary)
    .addTextDisplayComponents(intro, steps);
  appendSeparatorComponent(container);
  container.addActionRowComponents(new ActionRowBuilder().addComponents(selectMenu));
  return container;
}

// ── Panneau MP du joueur ──────────────────────────────────────
function formatTicketNumber(n) {
  return `#${String(n).padStart(4, '0')}`;
}

function buildDmTicketPanel(ticket, { closed = false, closedBy = null, participant = false, removed = false, removedBy = null } = {}) {
  const header = new TextDisplayBuilder().setContent(
    `### Ticket ${formatTicketNumber(ticket.ticketNumber)} - ${ticket.categoryLabel}\n` +
    `-# Ouvert <t:${Math.floor(ticket.openedAt / 1000)}:R>`
  );

  let bodyText;
  if (removed) {
    bodyText = removedBy === 'toi'
      ? 'Tu as quitte ce ticket.'
      : removedBy === '__depart_serveur__'
        ? 'Tu as quitte le serveur ParisLife RP : tu ne fais plus partie de ce ticket.'
        : `Tu as ete retire de ce ticket${removedBy ? ` par **${removedBy}**` : ''}.`;
  } else if (closed) {
    bodyText = `Ce ticket est ferme${closedBy ? ` par **${closedBy}**` : ''}.\n` +
      'Merci d\'avoir contacte le support ParisLife RP. Tu peux en ouvrir un nouveau depuis le salon support.';
  } else if (participant) {
    bodyText = 'Le staff t\'a ajoute a ce ticket. Ecris ton message ici, il sera transmis au staff et aux autres joueurs du ticket.';
  } else {
    bodyText = 'Tu es en contact avec l\'equipe staff. Ecris ton message ici, un membre du staff va te repondre.';
  }

  const ended = closed || removed;
  const container = new ContainerBuilder()
    .setAccentColor(ended ? config.colors.secondary : ticket.categoryColor)
    .addTextDisplayComponents(header);
  appendSeparatorComponent(container);
  container.addTextDisplayComponents(new TextDisplayBuilder().setContent(bodyText));

  if (!ended) {
    appendSeparatorComponent(container);
    container.addActionRowComponents(
      new ActionRowBuilder().addComponents(
        participant
          ? new ButtonBuilder().setCustomId('ticket_leave_dm').setLabel('Quitter le ticket').setStyle(ButtonStyle.Secondary)
          : new ButtonBuilder().setCustomId('ticket_close_dm').setLabel('Fermer le ticket').setStyle(ButtonStyle.Danger)
      )
    );
  }

  return container;
}

// ── Panneau du salon staff ────────────────────────────────────
function buildStaffTicketPanel(ticket, user) {
  const header = new TextDisplayBuilder().setContent(
    `### Ticket ${formatTicketNumber(ticket.ticketNumber)} - ${ticket.categoryLabel}\n` +
    `-# Ouvert <t:${Math.floor(ticket.openedAt / 1000)}:R>`
  );
  const infos = new TextDisplayBuilder().setContent(
    `**Joueur** <@${user.id}>\n` +
    `**Pseudo** ${user.username}\n` +
    `**ID** \`${user.id}\`\n` +
    `**Compte cree** <t:${Math.floor(user.createdTimestamp / 1000)}:D>`
  );
  const hint = new TextDisplayBuilder().setContent(
    `-# Pour repondre au joueur : \`/r\` ou \`${config.prefix}r <message>\`. Les autres messages de ce salon restent entre le staff.`
  );
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId('ticket_add').setLabel('Ajouter').setStyle(ButtonStyle.Secondary),
    new ButtonBuilder().setCustomId('ticket_remove').setLabel('Retirer').setStyle(ButtonStyle.Secondary),
    new ButtonBuilder().setCustomId('ticket_close').setLabel('Fermer').setStyle(ButtonStyle.Danger)
  );

  const container = new ContainerBuilder()
    .setAccentColor(ticket.categoryColor)
    .addTextDisplayComponents(header);
  appendSeparatorComponent(container);
  container.addTextDisplayComponents(infos);
  appendSeparatorComponent(container);
  container.addTextDisplayComponents(hint);
  container.addActionRowComponents(row);
  return container;
}

// ── Categories Discord du serveur staff ───────────────────────
/**
 * Renvoie l'id de la categorie Discord d'un type de ticket, en la creant si elle manque.
 * Avec update, renomme la categorie et remet ses permissions.
 */
async function ensureStaffCategory(staffGuild, cat, { update = false, create = true } = {}) {
  const wantedName = `Tickets - ${cat.label}`;
  const existingId = staffCategoryIds.get(cat.id);
  const existing = existingId ? await staffGuild.channels.fetch(existingId).catch(() => null) : null;

  if (existing) {
    if (update) {
      if (existing.name !== wantedName) await existing.setName(wantedName).catch(() => null);
      await existing.permissionOverwrites.set(ticketPermissionOverwrites(staffGuild)).catch(() => null);
    }
    return { id: existing.id, created: false };
  }
  // Categorie supprimee : on ne la recree que sur demande (/sync)
  if (!create) return { id: null, created: false };

  const created = await staffGuild.channels.create({
    name: wantedName,
    type: ChannelType.GuildCategory,
    permissionOverwrites: ticketPermissionOverwrites(staffGuild)
  });
  staffCategoryIds.set(cat.id, created.id);
  saveTicketData();
  return { id: created.id, created: true };
}

/**
 * Cree / renomme les categories de tous les types de tickets de la config.
 */
export async function syncTicketCategories(client, { update = true } = {}) {
  const staffGuild = await client.guilds.fetch(config.staffGuildId);
  await staffGuild.roles.fetch().catch(() => null);
  const results = [];
  for (const cat of config.ticketCategories) {
    const { created } = await ensureStaffCategory(staffGuild, cat, { update });
    results.push(`${cat.label} - ${created ? 'cree' : (update ? 'a jour' : 'deja en place')}`);
  }
  saveTicketData();
  return results;
}

/**
 * Met a jour le panneau ticket du serveur principal (modifie sur place s'il existe, sinon l'envoie).
 */
export async function refreshTicketPanel(client, { sendIfMissing = true } = {}) {
  const channelId = config.guide?.channels?.support;
  if (!channelId) return 'Panneau ticket - salon support non configure';
  const channel = await client.channels.fetch(channelId).catch(() => null);
  if (!channel) return 'Panneau ticket - salon support introuvable';

  const panel = await buildTicketPanelContainer();
  if (panelMessageId) {
    const existing = await channel.messages.fetch(panelMessageId).catch(() => null);
    if (existing) {
      await editV2ChannelMessage(channel, panelMessageId, panel);
      return 'Panneau ticket - mis a jour';
    }
  }

  if (!sendIfMissing) return 'Panneau ticket - non trouve (utilise /sync pour l\'envoyer)';

  // Pas de panneau connu : on retire les anciens messages du bot puis on l'envoie
  const messages = await channel.messages.fetch({ limit: 20 }).catch(() => null);
  for (const msg of messages?.filter(m => m.author.id === client.user.id).values() || []) {
    await msg.delete().catch(() => null);
  }
  const sent = await sendV2Container(channel, panel);
  panelMessageId = sent?.id || null;
  saveTicketData();
  return 'Panneau ticket - envoye';
}

/**
 * Au demarrage : categories et panneau toujours alignes sur la config.
 */
export async function initTicketSystem(client) {
  // Au demarrage : rien n'est cree ni modifie sur les serveurs, sauf le texte du panneau ticket
  // s'il existe deja. Categories et salons : uniquement avec /sync et /setup.
  try {
    const panel = await refreshTicketPanel(client, { sendIfMissing: false });
    logger.info(`[TICKETS] ${panel}`);
  } catch (err) {
    logger.error('[TICKETS] Mise a jour du panneau impossible:', err.message);
  }
}

// ── Nettoyage du MP ───────────────────────────────────────────
// Un bot peut supprimer ses propres messages dans un MP, pas ceux du joueur.
// A l'ouverture d'un nouveau ticket : on efface les messages du bot plus anciens
// que le nouveau panneau (anciens tickets), en arriere-plan pour ne pas ralentir l'ouverture.
const DM_CLEAN_MAX_SCAN = 500;

export async function cleanOldBotDmMessages(client, dmChannel, keepFromId) {
  if (!dmChannel?.messages?.fetch || !client?.user) return 0;
  let before = keepFromId;
  let scanned = 0;
  let deleted = 0;
  while (scanned < DM_CLEAN_MAX_SCAN) {
    const batch = await dmChannel.messages.fetch({ limit: 100, before }).catch(() => null);
    if (!batch?.size) break;
    for (const message of batch.values()) {
      if (message.author?.id !== client.user.id) continue;
      if (await message.delete().then(() => true).catch(() => false)) deleted++;
    }
    scanned += batch.size;
    before = batch.last().id;
    if (batch.size < 100) break;
  }
  if (deleted) logger.info(`[TICKET] MP nettoye : ${deleted} anciens messages du bot supprimes`);
  return deleted;
}

function cleanDmInBackground(client, dmChannel, keepFromId) {
  if (!keepFromId) return;
  cleanOldBotDmMessages(client, dmChannel, keepFromId)
    .catch(err => logger.error('[TICKET] Nettoyage du MP impossible:', err.message));
}

// ── Changer la categorie d'un ticket (/categorie) ─────────────
function findTicketCategory(input) {
  const raw = String(input || '').trim().toLowerCase();
  const plain = v => v.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  return config.ticketCategories.find(c => c.id === raw)
    || config.ticketCategories.find(c => plain(c.label) === plain(raw))
    || null;
}

function withTimeout(promise, ms) {
  return Promise.race([promise, new Promise(resolve => setTimeout(() => resolve(null), ms))]);
}

export async function moveTicketCategory(client, channelId, categoryInput, actor) {
  const ownerId = channelToUser.get(channelId);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  if (!ticket || ticket.closed) return 'Ce salon n\'est pas un ticket.';

  const cat = findTicketCategory(categoryInput);
  if (!cat) {
    return `Categorie inconnue. Categories possibles : ${config.ticketCategories.map(c => `\`${c.id}\``).join(', ')}`;
  }
  if (cat.id === ticket.categoryId) return `Ce ticket est deja dans la categorie **${cat.label}**.`;

  const staffGuild = await client.guilds.fetch(config.staffGuildId);
  const { id: parentId } = await ensureStaffCategory(staffGuild, cat, { create: false });
  const channel = await client.channels.fetch(ticket.staffChannelId).catch(() => null);
  if (!channel) return 'Salon du ticket introuvable.';

  // Si la categorie Discord de ce type a ete supprimee, le salon reste ou il est
  if (parentId) await channel.setParent(parentId, { lockPermissions: false });
  // Discord limite les renommages de salon (2 toutes les 10 min) : on n'attend pas indefiniment
  const newName = channel.name.replace(/^[a-z0-9]+-(\d{4})-/, `${cat.id}-$1-`);
  if (newName !== channel.name) await withTimeout(channel.setName(newName).catch(() => null), 4000);
  await withTimeout(channel.setTopic(String(channel.topic || '').replace(/\| [^|]*$/, `| ${cat.label}`)).catch(() => null), 4000);

  const oldLabel = ticket.categoryLabel;
  ticket.categoryId = cat.id;
  ticket.categoryLabel = cat.label;
  ticket.categoryColor = cat.color;
  saveTicketData();

  // Panneau du salon staff
  if (ticket.staffPanelMessageId) {
    const owner = await client.users.fetch(ownerId).catch(() => null);
    if (owner) await editV2ChannelMessage(channel, ticket.staffPanelMessageId, buildStaffTicketPanel(ticket, owner)).catch(() => null);
  }

  // Panneaux MP des joueurs + petit message
  const panels = [[ownerId, ticket.dmMessageId, false], ...Object.entries(ticket.participants || {}).map(([id, info]) => [id, info.dmMessageId, true])];
  for (const [playerId, messageId, participant] of panels) {
    if (!messageId) continue;
    const player = await client.users.fetch(playerId).catch(() => null);
    const dm = await player?.createDM().catch(() => null);
    if (dm) await editV2ChannelMessage(dm, messageId, buildDmTicketPanel(ticket, { participant })).catch(() => null);
  }
  await notifyTicketPlayers(client, ownerId, ticket, `Ton ticket a ete deplace dans la categorie **${cat.label}**.`);
  await postStaffNotice(client, ticket, `Ticket deplace de **${oldLabel}** vers **${cat.label}** par <@${actor.id}>.`, cat.color);

  return `Ticket deplace vers **${cat.label}**.`;
}

// ── Ticket deja ouvert : lien vers le panneau en MP ───────────
async function replyAlreadyInTicket(interaction) {
  const user = interaction.user;
  const ownerId = ownerOf(user.id);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  const isOwner = ownerId === user.id;
  const messageId = isOwner ? ticket?.dmMessageId : ticket?.participants?.[user.id]?.dmMessageId;
  const dmChannel = await user.createDM().catch(() => null);

  const components = [];
  if (dmChannel) {
    const url = `https://discord.com/channels/@me/${dmChannel.id}${messageId ? `/${messageId}` : ''}`;
    components.push(new ActionRowBuilder().addComponents(
      new ButtonBuilder().setStyle(ButtonStyle.Link).setLabel('Ouvrir mon ticket').setURL(url)
    ));
  }

  const label = ticket ? ` (${formatTicketNumber(ticket.ticketNumber)} - ${ticket.categoryLabel})` : '';
  await interaction.reply({
    content: isOwner
      ? `Tu as deja un ticket ouvert${label}. Il se passe en message prive avec le bot.`
      : `Tu fais deja partie d'un ticket${label}. Il se passe en message prive avec le bot.`,
    components,
    flags: MessageFlags.Ephemeral
  }).catch(() => null);
}

// ── /ping : etre mentionne quand le joueur repond ─────────────
export function toggleTicketPing(channelId, userId, wanted = null) {
  const ownerId = channelToUser.get(channelId);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  if (!ticket || ticket.closed) return { error: 'Ce salon n\'est pas un ticket.' };

  const subscribers = new Set(ticket.pingSubscribers || []);
  const enabled = wanted ?? !subscribers.has(userId);
  if (enabled) subscribers.add(userId);
  else subscribers.delete(userId);
  ticket.pingSubscribers = [...subscribers];
  saveTicketData();
  return { enabled, ticketNumber: ticket.ticketNumber };
}

// ── Renommer le salon d'un ticket (/rename) ───────────────────
export async function renameTicketChannel(client, channelId, newName, actor) {
  const ownerId = channelToUser.get(channelId);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  if (!ticket || ticket.closed) return { error: 'Ce salon n\'est pas un ticket.' };

  const name = slugify(newName).slice(0, 90);
  if (!name) return { error: 'Nom invalide.' };

  const channel = await client.channels.fetch(channelId).catch(() => null);
  if (!channel) return { error: 'Salon introuvable.' };
  const oldName = channel.name;
  if (oldName === name) return { error: 'Le salon porte deja ce nom.' };

  // Discord limite les renommages (2 toutes les 10 min par salon) : on n'attend pas indefiniment
  const done = await withTimeout(channel.setName(name).then(() => true).catch(() => false), 5000);
  if (done === false) return { error: 'Discord a refuse le renommage.' };
  if (done === null) {
    return { oldName, newName: name, delayed: true };
  }
  await postStaffNotice(client, ticket, `Salon renomme en \`${name}\` par <@${actor.id}>.`, config.colors.secondary);
  return { oldName, newName: name };
}

// ── Selection de categorie ────────────────────────────────────
export async function handleTicketCategorySelect(interaction) {
  if (interaction.customId !== 'ticket_category_select') return false;

  const user = interaction.user;
  const categoryId = interaction.values?.[0];

  if (isInTicket(user.id)) {
    await replyAlreadyInTicket(interaction);
    return true;
  }

  const category = config.ticketCategories.find(c => c.id === categoryId);
  if (!category) {
    await interaction.reply({
      content: 'Categorie introuvable.',
      flags: MessageFlags.Ephemeral
    }).catch(() => null);
    return true;
  }

  await interaction.deferReply({ flags: MessageFlags.Ephemeral }).catch(() => null);

  try {
    // 1. Panneau MP au joueur
    const ticketNumber = await getNextTicketNumber();
    const openedAt = Date.now();
    const dmChannel = await user.createDM();
    const dmMessage = await sendV2Container(dmChannel, buildDmTicketPanel({
      ticketNumber,
      categoryLabel: category.label,
      categoryColor: category.color,
      openedAt
    }));
    cleanDmInBackground(interaction.client, dmChannel, dmMessage?.id);

    // 2. Salon sur le serveur staff
    const staffGuild = await interaction.client.guilds.fetch(config.staffGuildId);
    const { id: parentId } = await ensureStaffCategory(staffGuild, category, { create: false }).catch(() => ({ id: null }));

    const staffChannel = await staffGuild.channels.create({
      name: `${categoryId}-${String(ticketNumber).padStart(4, '0')}-${slugify(user.username)}`,
      type: ChannelType.GuildText,
      parent: parentId || undefined,
      topic: `${user.tag} | ${user.id} | ${category.label}`,
      permissionOverwrites: ticketPermissionOverwrites(staffGuild)
    });

    // 3. Message d'ouverture V2 cote staff (ticketData complete plus bas)
    const staffPanel = await sendV2Container(staffChannel, buildStaffTicketPanel({
      ticketNumber,
      categoryLabel: category.label,
      categoryColor: category.color,
      openedAt
    }, user));

    // 4. Enregistrer le ticket
    const ticketData = {
      staffChannelId: staffChannel.id,
      ticketNumber,
      categoryId: category.id,
      categoryLabel: category.label,
      categoryColor: category.color,
      closed: false,
      openedAt,
      dmChannelId: dmChannel.id,
      dmMessageId: dmMessage?.id || null,
      staffPanelMessageId: staffPanel?.id || null,
      participants: {},
      replies: {},
      messages: []
    };

    activeTickets.set(user.id, ticketData);
    channelToUser.set(staffChannel.id, user.id);
    saveTicketData();

    await interaction.editReply({
      content: 'Ticket ouvert. Regarde tes messages prives.'
    }).catch(() => null);

    logger.info(`[TICKET] #${ticketNumber} (${category.label}) ouvert par ${user.tag}`);

    // Log
    await logTicket(interaction.client, {
      title: 'Ticket ouvert',
      color: category.color,
      fields: [
        { name: 'Joueur', value: `<@${user.id}>`, inline: true },
        { name: 'Categorie', value: category.label, inline: true },
        { name: 'Salon staff', value: `<#${staffChannel.id}>`, inline: true }
      ]
    }).catch(() => null);

  } catch (err) {
    logger.error('[TICKET] Erreur ouverture:', err);

    const content = err.code === 50007
      ? 'Impossible de t\'envoyer un MP. Active tes messages prives.'
      : 'Une erreur est survenue.';

    await interaction.editReply({ content }).catch(() => null);
  }

  return true;
}

// ── Relais MP joueur -> salon staff ───────────────────────────
export async function handleDmMessage(message) {
  if (message.author.bot) return;

  const ownerId = ownerOf(message.author.id);
  if (!ownerId) return;
  const ticket = activeTickets.get(ownerId);
  if (!ticket || ticket.closed) return;
  const isOwner = ownerId === message.author.id;

  // Commande de fermeture (createur) ou de depart (joueur ajoute)
  if (message.content.toLowerCase() === '!close') {
    if (isOwner) return closeTicket(message.client, ownerId, message.author.tag);
    return removeParticipant(message.client, ownerId, message.author.id, 'toi');
  }

  try {
    const staffChannel = await message.client.channels.fetch(ticket.staffChannelId);
    if (!staffChannel) return;

    const files = [...message.attachments.values()].map(a => ({ attachment: a.url, name: a.name }));
    const embed = new EmbedBuilder()
      .setAuthor({
        name: isOwner ? message.author.tag : `${message.author.tag} - ajoute au ticket`,
        iconURL: message.author.displayAvatarURL({ size: 32 })
      })
      .setDescription(message.content || '*(piece jointe)*')
      .setColor(ticket.categoryColor)
      .setTimestamp();

    // Staff abonnes avec /ping : mentionnes a chaque message du joueur
    const pingIds = ticket.pingSubscribers || [];
    await staffChannel.send({
      content: pingIds.length ? pingIds.map(id => `<@${id}>`).join(' ') : undefined,
      embeds: [embed],
      files: files.length ? files : undefined,
      allowedMentions: { users: pingIds }
    });

    // Les autres joueurs du ticket voient aussi le message
    for (const playerId of ticketPlayerIds(ownerId, ticket)) {
      if (playerId === message.author.id) continue;
      const player = await message.client.users.fetch(playerId).catch(() => null);
      await player?.send({ embeds: [embed], files: files.length ? files : undefined }).catch(() => null);
    }

    ticket.messages.push({
      author: message.author.tag,
      content: message.content,
      attachments: files.map(f => f.name),
      timestamp: Date.now(),
      isStaff: false
    });

    await message.react('\u2705').catch(() => null);
  } catch (err) {
    logger.error('[TICKET] Relais joueur -> staff:', err.message);
  }
}

// ── Relais message staff -> MP joueur ─────────────────────────
// ── Reponses du staff (/r et +r) ──────────────────────────────
export function isAnonymousStaff(userId) {
  return anonymousStaff.has(userId);
}

export function setAnonymousStaff(userId, enabled) {
  if (enabled) anonymousStaff.add(userId);
  else anonymousStaff.delete(userId);
  saveTicketData();
  return enabled;
}

// Titre affiche au joueur : le plus haut de ces roles (serveur staff, sinon serveur principal)
const STAFF_TITLES = [
  ['fondateur', 'Fondateur'],
  ['gerant', 'Gérant'],
  ['developpeur', 'Développeur'],
  ['aide developpeur', 'Aide développeur'],
  ['administrateur', 'Administrateur'],
  ['moderateur', 'Modérateur'],
  ['support', 'Support']
];

function staffTitleOf(user) {
  const client = user?.client;
  const roleNames = new Set();
  for (const guildId of [config.staffGuildId, config.guildId]) {
    const member = client?.guilds?.cache?.get(guildId)?.members?.cache?.get(user.id);
    for (const role of member?.roles?.cache?.values?.() || []) roleNames.add(normalizeRoleName(role.name));
  }
  return STAFF_TITLES.find(([key]) => roleNames.has(key))?.[1] || 'Staff';
}

// Reponse du staff en message normal (pas d'embed) : « **Nom - Role** » puis le texte
const STAFF_REPLY_MAX = 1900; // limite Discord d'un message : 2000 caracteres, nom compris

function staffReplyHeader(author, anonymous = false) {
  return anonymous
    ? 'Staff ParisLife RP'
    : `${author.displayName || author.globalName || author.username} - ${staffTitleOf(author)}`;
}

function buildStaffReplyMessage(author, content, anonymous = false) {
  return {
    content: `**${staffReplyHeader(author, anonymous)}**${content ? `\n${content}` : ''}`,
    embeds: [],
    allowedMentions: { parse: [] }
  };
}

function buildStaffCopy(replyId, author, content, failed = [], editedBy = null, anonymous = false) {
  // Cote staff, on garde toujours le vrai nom ; la mention "anonyme" indique ce que voit le joueur
  const info = `Envoyé au joueur${anonymous ? ' en anonyme' : ''}${editedBy ? ` | modifié par ${editedBy}` : ''}`;
  const failedLine = failed.length ? `\n-# Non reçu par : ${failed.map(id => `<@${id}>`).join(', ')} (MP fermés).` : '';
  const components = [
    new ActionRowBuilder().addComponents(
      new ButtonBuilder()
        .setCustomId(`ticket_reply_edit:${replyId}`)
        .setLabel('Modifier')
        .setStyle(ButtonStyle.Secondary)
    )
  ];
  return {
    content: `**${staffReplyHeader(author)}**${content ? `\n${content}` : ''}\n-# ${info}${failedLine}`,
    embeds: [],
    components,
    allowedMentions: { parse: [] }
  };
}

/**
 * Envoie une reponse du staff a tous les joueurs du ticket.
 * source : message +r du staff (modifiable directement) ou null pour /r (copie avec bouton Modifier).
 */
export async function sendStaffReply(client, channel, author, content, files = [], source = null, anonymous = null) {
  const ownerId = channelToUser.get(channel.id);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  if (!ticket || ticket.closed) return { error: 'Ce salon n\'est pas un ticket.' };

  const text = String(content || '').trim();
  if (!text && !files.length) return { error: 'Message vide.' };
  if (text.length > STAFF_REPLY_MAX) return { error: `Message trop long (${STAFF_REPLY_MAX} caracteres maximum).` };

  const isAnonymous = anonymous ?? isAnonymousStaff(author.id);
  const replyId = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const replyMessage = buildStaffReplyMessage(author, text, isAnonymous);
  const dm = [];
  const failed = [];

  for (const playerId of ticketPlayerIds(ownerId, ticket)) {
    const player = await client.users.fetch(playerId).catch(() => null);
    const sent = await player?.send({ ...replyMessage, files: files.length ? files : undefined }).catch(() => null);
    if (sent) dm.push({ userId: playerId, channelId: sent.channelId, messageId: sent.id });
    else failed.push(playerId);
  }

  let staffMessageId = null;
  if (source) {
    if (failed.length) await source.reply(`Non recu par : ${failed.map(id => `<@${id}>`).join(', ')} (MP fermes).`).catch(() => null);
    else await source.react('\u2705').catch(() => null);
    sourceToReply.set(source.id, { ownerId, replyId });
  } else {
    const copy = await channel.send(buildStaffCopy(replyId, author, text, failed, null, isAnonymous)).catch(() => null);
    staffMessageId = copy?.id || null;
  }

  ticket.replies = ticket.replies || {};
  ticket.replies[replyId] = {
    content: text,
    authorId: author.id,
    authorTag: author.tag,
    sourceMessageId: source?.id || null,
    staffMessageId,
    hasFiles: files.length > 0,
    anonymous: isAnonymous,
    dm
  };
  ticket.messages.push({
    author: `${author.tag} (Staff${isAnonymous ? ', anonyme' : ''})`,
    content: text,
    attachments: files.map(f => f.name),
    timestamp: Date.now(),
    isStaff: true,
    replyId
  });
  saveTicketData();

  return { replyId, failed };
}

/**
 * Modifie une reponse deja envoyee. Si elle est encore le dernier message de la conversation
 * du joueur, elle est supprimee puis renvoyee (aucune mention "modifie" cote joueur).
 * Sinon elle est modifiee sur place (Discord affiche alors "modifie").
 */
export async function editStaffReply(client, ownerId, replyId, newContent, editor) {
  const ticket = activeTickets.get(ownerId);
  const reply = ticket?.replies?.[replyId];
  if (!ticket || ticket.closed || !reply) return { error: 'Cette reponse ne peut plus etre modifiee (ticket ferme).' };

  const text = String(newContent || '').trim();
  if (!text) return { error: 'Message vide.' };
  if (text === reply.content) return { unchanged: true };
  if (text.length > STAFF_REPLY_MAX) return { error: `Message trop long (${STAFF_REPLY_MAX} caracteres maximum).` };

  const author = await client.users.fetch(reply.authorId).catch(() => null);
  if (!author) return { error: 'Auteur introuvable.' };
  const replyMessage = buildStaffReplyMessage(author, text, reply.anonymous);

  let silent = 0;
  let visible = 0;
  for (const target of reply.dm) {
    const dmChannel = await client.channels.fetch(target.channelId).catch(() => null);
    const original = await dmChannel?.messages.fetch(target.messageId).catch(() => null);
    if (!dmChannel || !original) continue;

    const last = await dmChannel.messages.fetch({ limit: 1 }).then(c => c.first()).catch(() => null);
    const canReplaceSilently = last?.id === original.id && !reply.hasFiles;

    if (canReplaceSilently) {
      const resent = await dmChannel.send(replyMessage).catch(() => null);
      if (resent) {
        await original.delete().catch(() => null);
        target.messageId = resent.id;
        silent++;
        continue;
      }
    }
    if (await original.edit(replyMessage).catch(() => null)) visible++;
  }

  reply.content = text;
  const entry = ticket.messages.find(m => m.replyId === replyId);
  if (entry) {
    entry.content = text;
    entry.editedBy = editor.tag;
  }
  saveTicketData();

  if (reply.staffMessageId) {
    const staffChannel = await client.channels.fetch(ticket.staffChannelId).catch(() => null);
    const copy = await staffChannel?.messages.fetch(reply.staffMessageId).catch(() => null);
    await copy?.edit(buildStaffCopy(replyId, author, text, [], editor.tag, reply.anonymous)).catch(() => null);
  }

  return { silent, visible };
}

export async function handleReplyEditButton(interaction) {
  const replyId = interaction.customId.split(':')[1];
  const ownerId = channelToUser.get(interaction.channel.id);
  const reply = ownerId ? activeTickets.get(ownerId)?.replies?.[replyId] : null;
  if (!reply) {
    return interaction.reply({ content: 'Cette reponse ne peut plus etre modifiee.', flags: MessageFlags.Ephemeral });
  }

  const modal = new ModalBuilder()
    .setCustomId(`ticket_reply_edit_modal:${replyId}`)
    .setTitle('Modifier la reponse');
  modal.addComponents(
    new ActionRowBuilder().addComponents(
      new TextInputBuilder()
        .setCustomId('content')
        .setLabel('Nouveau message')
        .setStyle(TextInputStyle.Paragraph)
        .setValue(reply.content.slice(0, 1900))
        .setMaxLength(1900)
        .setRequired(true)
    )
  );
  await interaction.showModal(modal);
}

export async function handleReplyEditModal(interaction) {
  await interaction.deferReply({ flags: MessageFlags.Ephemeral }).catch(() => null);
  const replyId = interaction.customId.split(':')[1];
  const ownerId = channelToUser.get(interaction.channel.id);
  const result = ownerId
    ? await editStaffReply(interaction.client, ownerId, replyId, interaction.fields.getTextInputValue('content'), interaction.user)
    : { error: 'Ce salon n\'est plus un ticket.' };
  await interaction.editReply({ content: describeEditResult(result) }).catch(() => null);
}

function describeEditResult(result) {
  if (result.error) return result.error;
  if (result.unchanged) return 'Aucun changement.';
  if (result.visible) return 'Reponse modifiee. Le joueur avait deja repondu apres, Discord affiche donc « modifie » de son cote.';
  return 'Reponse modifiee sans que le joueur le voie.';
}

// Modification d'un message +r par son auteur
async function handleStaffMessageUpdate(oldMessage, newMessage) {
  const link = sourceToReply.get(newMessage.id);
  if (!link) return;
  const message = newMessage.partial ? await newMessage.fetch().catch(() => null) : newMessage;
  if (!message) return;

  const match = message.content.match(new RegExp(`^${escapeRegExp(config.prefix)}r(?:\\s+([\\s\\S]*))?$`, 'i'));
  if (!match?.[1]?.trim()) return;

  const result = await editStaffReply(message.client, link.ownerId, link.replyId, match[1], message.author);
  if (result.visible) {
    await message.reply({ content: describeEditResult(result), allowedMentions: { repliedUser: false } })
      .then(m => setTimeout(() => m.delete().catch(() => null), 8000))
      .catch(() => null);
  }
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// Message normal du staff dans le salon : note interne, non envoyee au joueur
function recordStaffNote(message) {
  const ownerId = channelToUser.get(message.channel.id);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  if (!ticket || ticket.closed) return;
  if (config.prefix && message.content.startsWith(config.prefix)) return;
  ticket.messages.push({
    author: `${message.author.tag} (Staff)`,
    content: message.content,
    attachments: [...message.attachments.values()].map(a => a.name),
    timestamp: Date.now(),
    isStaff: true,
    isNote: true
  });
}

// ── Fermeture du ticket ───────────────────────────────────────
export async function handleTicketClose(interaction) {
  const userId = channelToUser.get(interaction.channel.id);
  if (!userId) {
    return interaction.reply({
      content: 'Ce salon n\'est pas un ticket.',
      flags: MessageFlags.Ephemeral
    });
  }

  if (!interaction.deferred && !interaction.replied) {
    await interaction.deferUpdate().catch(() => null);
  }

  await closeTicket(interaction.client, userId, interaction.user.tag);
}

export async function handleTicketConfirmClose(interaction) {
  const userId = channelToUser.get(interaction.channel.id);
  if (!userId) return;

  if (!interaction.deferred && !interaction.replied) {
    await interaction.deferUpdate().catch(() => null);
  }

  await closeTicket(interaction.client, userId, interaction.user.tag);
}

export async function handleTicketCancelClose(interaction) {
  if (!interaction.deferred && !interaction.replied) {
    await interaction.deferUpdate().catch(() => null);
  }
  await interaction.message?.delete().catch(() => null);
}

async function closeTicket(client, userId, closedBy) {
  const ticket = activeTickets.get(userId);
  if (!ticket || ticket.closed) return;

  ticket.closed = true;

  try {
    // Transcript
    const transcript = generateTextTranscript(userId, ticket);

    // Log
    await logTicket(client, {
      title: 'Ticket ferme',
      color: config.colors.error,
      fields: [
        { name: 'Joueur', value: `<@${userId}>`, inline: true },
        { name: 'Categorie', value: ticket.categoryLabel, inline: true },
        { name: 'Ferme par', value: closedBy, inline: true },
        { name: 'Messages', value: `${ticket.messages.length}`, inline: true },
        { name: 'Duree', value: formatDuration(Date.now() - ticket.openedAt), inline: true }
      ],
      files: [{
        attachment: Buffer.from(transcript, 'utf-8'),
        name: `${ticket.categoryId}-${String(ticket.ticketNumber).padStart(4, '0')}.txt`
      }]
    }).catch(() => null);

    // Prevenir le joueur
    try {
      const user = await client.users.fetch(userId);
      const dmChannel = await user.createDM();
      const dmClosedBy = closedBy === user.tag ? 'toi' : closedBy;
      if (ticket.dmMessageId) {
        await editV2ChannelMessage(dmChannel, ticket.dmMessageId, buildDmTicketPanel(ticket, { closed: true, closedBy: dmClosedBy }))
          .catch(() => null);
      }
      await sendV2Container(dmChannel, buildDmTicketPanel(ticket, { closed: true, closedBy: dmClosedBy }));
    } catch {
      // MP fermes
    }

    // Prevenir les joueurs ajoutes
    for (const [participantId, info] of Object.entries(ticket.participants || {})) {
      try {
        const participant = await client.users.fetch(participantId);
        const dmChannel = await participant.createDM();
        if (info.dmMessageId) {
          await editV2ChannelMessage(dmChannel, info.dmMessageId, buildDmTicketPanel(ticket, { closed: true, closedBy })).catch(() => null);
        }
        await sendV2Container(dmChannel, buildDmTicketPanel(ticket, { closed: true, closedBy }));
      } catch {
        // MP fermes
      }
      participantToOwner.delete(participantId);
    }

    // Supprimer le salon staff
    const staffChannel = await client.channels.fetch(ticket.staffChannelId).catch(() => null);
    if (staffChannel) {
      const text = new TextDisplayBuilder().setContent(`Ticket ferme par **${closedBy}**. Suppression du salon dans 3 secondes.`);
      const container = new ContainerBuilder()
        .setAccentColor(config.colors.error)
        .addTextDisplayComponents(text);

      await sendV2Container(staffChannel, container).catch(() => null);

      setTimeout(async () => {
        try { await staffChannel.delete(); } catch {}
      }, 3000);
    }

    // Nettoyage
    for (const reply of Object.values(ticket.replies || {})) {
      if (reply.sourceMessageId) sourceToReply.delete(reply.sourceMessageId);
    }
    channelToUser.delete(ticket.staffChannelId);
    activeTickets.delete(userId);
    saveTicketData();

    logger.info(`[TICKET] #${ticket.ticketNumber} (${ticket.categoryLabel}) ferme par ${closedBy}`);
  } catch (err) {
    logger.error('[TICKET] Erreur fermeture:', err.message);
  }
}

// ── Ajouter / retirer un membre du staff dans le salon ticket ──
export async function handleTicketMemberButton(interaction) {
  const ownerId = channelToUser.get(interaction.channel.id);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  if (!ticket) {
    return interaction.reply({ content: 'Ce salon n\'est pas un ticket.', flags: MessageFlags.Ephemeral });
  }

  if (interaction.customId === 'ticket_add') {
    const modal = new ModalBuilder()
      .setCustomId('ticket_add_modal')
      .setTitle('Ajouter un joueur au ticket');
    modal.addComponents(
      new ActionRowBuilder().addComponents(
        new TextInputBuilder()
          .setCustomId('ticket_add_target')
          .setLabel('ID, mention ou pseudo du joueur')
          .setPlaceholder('Ex : 1481543558715408426 ou kl00')
          .setStyle(TextInputStyle.Short)
          .setRequired(true)
          .setMaxLength(100)
      )
    );
    return interaction.showModal(modal);
  }

  // Retirer : liste des joueurs ajoutes
  const participants = Object.entries(ticket.participants || {});
  if (!participants.length) {
    return interaction.reply({ content: 'Aucun joueur n\'a ete ajoute a ce ticket.', flags: MessageFlags.Ephemeral });
  }

  const select = new StringSelectMenuBuilder()
    .setCustomId('ticket_remove_select')
    .setPlaceholder('Choisir le joueur a retirer')
    .setMinValues(1)
    .setMaxValues(Math.min(participants.length, 25))
    .addOptions(participants.slice(0, 25).map(([id, info]) => ({
      label: (info.tag || id).slice(0, 100),
      description: id,
      value: id
    })));

  await interaction.reply({
    content: 'Qui veux-tu retirer du ticket ?',
    components: [new ActionRowBuilder().addComponents(select)],
    flags: MessageFlags.Ephemeral
  });
}

async function resolveMainGuildMember(client, input) {
  const mainGuild = client.guilds.cache.get(config.guildId)
    || await client.guilds.fetch(config.guildId).catch(() => null);
  if (!mainGuild) return { error: 'Serveur principal introuvable.' };

  const raw = String(input || '').trim();
  const idMatch = raw.match(/^<@!?(\d{17,20})>$/) || raw.match(/^(\d{17,20})$/);
  if (idMatch) {
    const member = await mainGuild.members.fetch(idMatch[1]).catch(() => null);
    return member ? { member } : { error: 'Ce joueur n\'est pas sur le serveur principal.' };
  }

  const query = raw.replace(/^@/, '');
  const results = await mainGuild.members.search({ query, limit: 10 }).catch(() => null);
  if (!results?.size) return { error: `Aucun joueur trouve pour « ${query} ».` };

  const lower = query.toLowerCase();
  const exact = results.find(m =>
    m.user.username.toLowerCase() === lower ||
    (m.user.globalName || '').toLowerCase() === lower ||
    (m.nickname || '').toLowerCase() === lower
  );
  if (exact) return { member: exact };
  if (results.size === 1) return { member: results.first() };

  const names = results.map(m => `${m.user.username} (\`${m.id}\`)`).slice(0, 5).join(', ');
  return { error: `Plusieurs joueurs correspondent : ${names}. Donne l'ID exact.` };
}

async function notifyTicketPlayers(client, ownerId, ticket, text, exceptIds = []) {
  const container = new ContainerBuilder()
    .setAccentColor(config.colors.secondary)
    .addTextDisplayComponents(new TextDisplayBuilder().setContent(text));
  skipV2Footer(container);
  for (const playerId of ticketPlayerIds(ownerId, ticket)) {
    if (exceptIds.includes(playerId)) continue;
    const player = await client.users.fetch(playerId).catch(() => null);
    const dm = await player?.createDM().catch(() => null);
    if (dm) await sendV2Container(dm, container).catch(() => null);
  }
}

async function postStaffNotice(client, ticket, text, color) {
  const staffChannel = await client.channels.fetch(ticket.staffChannelId).catch(() => null);
  if (!staffChannel) return;
  const container = new ContainerBuilder()
    .setAccentColor(color)
    .addTextDisplayComponents(new TextDisplayBuilder().setContent(text));
  await sendV2Container(staffChannel, container).catch(() => null);
}

/**
 * Ajoute un joueur du serveur principal au ticket du salon donne.
 * Renvoie le texte a afficher a l'auteur de l'action.
 */
export async function addParticipantToTicket(client, channelId, targetInput, actor) {
  const ownerId = channelToUser.get(channelId);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  if (!ticket || ticket.closed) return 'Ce salon n\'est pas un ticket.';

  const { member, error } = await resolveMainGuildMember(client, targetInput);
  if (error) return error;

  if (member.user.bot) return 'Impossible d\'ajouter un bot.';
  if (member.id === ownerId || ticket.participants?.[member.id]) return `<@${member.id}> est deja dans ce ticket.`;
  if (isInTicket(member.id)) return `<@${member.id}> a deja un ticket en cours, impossible de l'ajouter.`;

  let panel;
  try {
    const dmChannel = await member.user.createDM();
    panel = await sendV2Container(dmChannel, buildDmTicketPanel(ticket, { participant: true }));
    cleanDmInBackground(client, dmChannel, panel?.id);
  } catch {
    return `Impossible d'envoyer un MP a <@${member.id}> (MP fermes). Il n'a pas ete ajoute.`;
  }

  ticket.participants = ticket.participants || {};
  ticket.participants[member.id] = { tag: member.user.tag, dmMessageId: panel?.id || null, addedBy: actor.tag };
  participantToOwner.set(member.id, ownerId);
  saveTicketData();

  await postStaffNotice(client, ticket, `<@${member.id}> (\`${member.user.tag}\`) a ete ajoute au ticket par <@${actor.id}>.`, config.colors.success);
  await notifyTicketPlayers(client, ownerId, ticket, `**${member.user.tag}** a ete ajoute au ticket.`, [member.id]);
  return `<@${member.id}> a ete ajoute au ticket.`;
}

/**
 * Retire un joueur ajoute (ID, mention ou pseudo) du ticket du salon donne.
 */
export async function removeParticipantFromTicket(client, channelId, targetInput, actor) {
  const ownerId = channelToUser.get(channelId);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  if (!ticket || ticket.closed) return 'Ce salon n\'est pas un ticket.';

  const raw = String(targetInput || '').trim();
  const idMatch = raw.match(/(\d{17,20})/);
  const lower = raw.replace(/^@/, '').toLowerCase();
  const participantId = idMatch?.[1] && ticket.participants?.[idMatch[1]]
    ? idMatch[1]
    : Object.entries(ticket.participants || {}).find(([, info]) => (info.tag || '').toLowerCase() === lower)?.[0];

  if (!participantId) return 'Ce joueur n\'a pas ete ajoute a ce ticket.';
  await removeParticipant(client, ownerId, participantId, actor.tag);
  return `<@${participantId}> a ete retire du ticket.`;
}

/**
 * Suggestions pour l'autocompletion de /add (membres du serveur principal).
 */
export async function suggestMainGuildMembers(client, channelId, query) {
  const mainGuild = client.guilds.cache.get(config.guildId)
    || await client.guilds.fetch(config.guildId).catch(() => null);
  if (!mainGuild) return [];

  const ownerId = channelToUser.get(channelId);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  const q = String(query || '').trim().replace(/^@/, '');

  let members;
  if (q) {
    members = await mainGuild.members.search({ query: q, limit: 25 }).catch(() => null);
  } else {
    members = mainGuild.members.cache;
  }
  if (!members) return [];

  return [...members.values()]
    .filter(m => !m.user.bot && m.id !== ownerId && !ticket?.participants?.[m.id])
    .slice(0, 25)
    .map(m => {
      const display = m.nickname || m.user.globalName;
      const busy = isInTicket(m.id) ? ' - deja en ticket' : '';
      const label = `${m.user.username}${display && display !== m.user.username ? ` (${display})` : ''}${busy}`;
      return { name: label.slice(0, 100), value: m.id };
    });
}

/**
 * Suggestions pour l'autocompletion de /remove (joueurs ajoutes au ticket).
 */
export function suggestTicketParticipants(channelId, query) {
  const ownerId = channelToUser.get(channelId);
  const ticket = ownerId ? activeTickets.get(ownerId) : null;
  const q = String(query || '').toLowerCase();
  return Object.entries(ticket?.participants || {})
    .filter(([id, info]) => !q || (info.tag || '').toLowerCase().includes(q) || id.includes(q))
    .slice(0, 25)
    .map(([id, info]) => ({ name: (info.tag || id).slice(0, 100), value: id }));
}

export async function handleTicketAddModal(interaction) {
  await interaction.deferReply({ flags: MessageFlags.Ephemeral }).catch(() => null);
  const result = await addParticipantToTicket(
    interaction.client,
    interaction.channel.id,
    interaction.fields.getTextInputValue('ticket_add_target'),
    interaction.user
  );
  await interaction.editReply({ content: result }).catch(() => null);
}

const DEPART_SERVEUR = '__depart_serveur__';

/**
 * Un membre quitte le serveur principal : son ticket est ferme,
 * ou il est retire du ticket dans lequel il avait ete ajoute.
 */
export async function handleMemberLeftMainGuild(client, user) {
  const ownerId = ownerOf(user.id);
  if (!ownerId) return null;
  if (ownerId === user.id) {
    await closeTicket(client, ownerId, `${user.tag} (a quitte le serveur)`);
    return 'ferme';
  }
  await removeParticipant(client, ownerId, user.id, DEPART_SERVEUR);
  return 'retire';
}

async function removeParticipant(client, ownerId, participantId, removedBy) {
  const ticket = activeTickets.get(ownerId);
  const info = ticket?.participants?.[participantId];
  if (!info) return false;

  delete ticket.participants[participantId];
  participantToOwner.delete(participantId);
  saveTicketData();

  try {
    const participant = await client.users.fetch(participantId);
    const dmChannel = await participant.createDM();
    if (info.dmMessageId) {
      await editV2ChannelMessage(dmChannel, info.dmMessageId, buildDmTicketPanel(ticket, { participant: true, removed: true, removedBy })).catch(() => null);
    }
    await sendV2Container(dmChannel, buildDmTicketPanel(ticket, { participant: true, removed: true, removedBy }));
  } catch {
    // MP fermes
  }

  const left = removedBy === 'toi';
  const leftServer = removedBy === DEPART_SERVEUR;
  await postStaffNotice(
    client, ticket,
    leftServer ? `<@${participantId}> (\`${info.tag}\`) a quitte le serveur : retire du ticket.`
      : left ? `<@${participantId}> (\`${info.tag}\`) a quitte le ticket.`
        : `<@${participantId}> (\`${info.tag}\`) a ete retire du ticket par **${removedBy}**.`,
    config.colors.secondary
  );
  await notifyTicketPlayers(client, ownerId, ticket, `**${info.tag}** ${leftServer ? 'a quitte le serveur et n\'est plus dans le' : left ? 'a quitte le' : 'a ete retire du'} ticket.`);
  return true;
}

export async function handleTicketRemoveSelect(interaction) {
  const ownerId = channelToUser.get(interaction.channel.id);
  if (!ownerId || !activeTickets.has(ownerId)) {
    return interaction.update({ content: 'Ce salon n\'est plus un ticket.', components: [] });
  }

  await interaction.update({ content: 'Retrait en cours...', components: [] }).catch(() => null);
  const removed = [];
  for (const participantId of interaction.values) {
    if (await removeParticipant(interaction.client, ownerId, participantId, interaction.user.tag)) {
      removed.push(`<@${participantId}>`);
    }
  }
  await interaction.editReply({ content: removed.length ? `Retire : ${removed.join(', ')}` : 'Aucun changement.' }).catch(() => null);
}

export async function handleTicketLeaveDm(interaction) {
  if (!interaction.deferred && !interaction.replied) {
    await interaction.deferUpdate().catch(() => null);
  }
  const ownerId = participantToOwner.get(interaction.user.id);
  if (!ownerId) {
    await interaction.followUp({ content: 'Tu ne fais plus partie de ce ticket.' }).catch(() => null);
    return;
  }
  await removeParticipant(interaction.client, ownerId, interaction.user.id, 'toi');
}

// ── Bouton "Fermer le ticket" dans le MP du joueur ─────────────
export async function handleTicketCloseDm(interaction) {
  if (!interaction.deferred && !interaction.replied) {
    await interaction.deferUpdate().catch(() => null);
  }

  const ticket = activeTickets.get(interaction.user.id);
  if (!ticket || ticket.closed) {
    await interaction.followUp({ content: 'Ce ticket est deja ferme.' }).catch(() => null);
    return;
  }

  await closeTicket(interaction.client, interaction.user.id, interaction.user.tag);
}

// ── Fermeture depuis une commande (/close dans le salon staff) ─
export async function closeTicketFromChannel(client, channelId, closedBy) {
  const userId = channelToUser.get(channelId);
  if (!userId) return false;
  await closeTicket(client, userId, closedBy);
  return true;
}

// ── /sync - Creer les categories ticket sur le serveur staff ──
export async function handleSync(interaction) {
  await interaction.deferReply({ flags: MessageFlags.Ephemeral });

  try {
    const results = await syncTicketCategories(interaction.client);
    results.push(await refreshTicketPanel(interaction.client));

    const container = new ContainerBuilder()
      .setAccentColor(config.colors.success)
      .addTextDisplayComponents(new TextDisplayBuilder().setContent(`### Synchronisation terminee\n\n${results.join('\n')}`));

    await interaction.editReply({
      components: [container.toJSON()],
      flags: MessageFlags.IsComponentsV2
    });
    logger.info('[SYNC] Synchronisation terminee');
  } catch (err) {
    logger.error('[SYNC] Erreur:', err.message);
    await interaction.editReply({ content: `Erreur: ${err.message}` });
  }
}

// ── /setup - Creer roles + salons du serveur staff ────────────
export async function handleSetup(interaction) {
  if (interaction.guildId !== config.staffGuildId) {
    return interaction.reply({
      content: 'Cette commande ne fonctionne que sur le serveur staff.',
      flags: MessageFlags.Ephemeral
    });
  }

  await interaction.deferReply({ flags: MessageFlags.Ephemeral });
  const guild = interaction.guild;
  const results = [];

  try {
    const roleDefs = [
      { name: 'Fondateur', color: 0xf59e0b, permissions: [PermissionFlagsBits.Administrator], hoist: true },
      { name: 'Gerant', color: 0xef4444, permissions: [PermissionFlagsBits.Administrator], hoist: true },
      { name: 'Administrateur', color: 0x818cf8, permissions: [
        PermissionFlagsBits.ManageChannels, PermissionFlagsBits.ManageRoles,
        PermissionFlagsBits.ManageMessages, PermissionFlagsBits.KickMembers,
        PermissionFlagsBits.BanMembers, PermissionFlagsBits.ViewChannel,
        PermissionFlagsBits.SendMessages, PermissionFlagsBits.ManageGuild,
        PermissionFlagsBits.MentionEveryone, PermissionFlagsBits.AttachFiles,
        PermissionFlagsBits.ReadMessageHistory, PermissionFlagsBits.Connect,
        PermissionFlagsBits.Speak, PermissionFlagsBits.MuteMembers,
        PermissionFlagsBits.DeafenMembers, PermissionFlagsBits.MoveMembers
      ], hoist: true },
      { name: 'Gerant Staffs', color: 0xf87171, permissions: [
        PermissionFlagsBits.ManageMessages, PermissionFlagsBits.KickMembers,
        PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages,
        PermissionFlagsBits.MentionEveryone, PermissionFlagsBits.AttachFiles,
        PermissionFlagsBits.ReadMessageHistory, PermissionFlagsBits.Connect,
        PermissionFlagsBits.Speak, PermissionFlagsBits.MuteMembers,
        PermissionFlagsBits.MoveMembers
      ], hoist: true },
      { name: 'Moderateur', color: 0x6366f1, permissions: [
        PermissionFlagsBits.ManageMessages, PermissionFlagsBits.KickMembers,
        PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages,
        PermissionFlagsBits.AttachFiles, PermissionFlagsBits.ReadMessageHistory,
        PermissionFlagsBits.Connect, PermissionFlagsBits.Speak,
        PermissionFlagsBits.MuteMembers
      ], hoist: true },
      { name: 'Support', color: 0x60a5fa, permissions: [
        PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages,
        PermissionFlagsBits.AttachFiles, PermissionFlagsBits.ReadMessageHistory,
        PermissionFlagsBits.EmbedLinks, PermissionFlagsBits.AddReactions,
        PermissionFlagsBits.UseApplicationCommands,
        PermissionFlagsBits.Connect, PermissionFlagsBits.Speak
      ], hoist: true },
      { name: 'Developpeur', color: 0x10b981, permissions: [PermissionFlagsBits.Administrator], hoist: true },
      { name: 'Staff', color: 0x9ca3af, permissions: [
        PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages,
        PermissionFlagsBits.AttachFiles, PermissionFlagsBits.ReadMessageHistory,
        PermissionFlagsBits.Connect, PermissionFlagsBits.Speak
      ], hoist: false },
      { name: 'Absent', color: 0x6b7280, permissions: [], hoist: true }
    ];

    for (const def of roleDefs) {
      const existing = guild.roles.cache.find(r => r.name === def.name);
      if (existing) {
        results.push(`${def.name} - deja en place`);
      } else {
        await guild.roles.create({
          name: def.name, color: def.color,
          permissions: def.permissions, hoist: def.hoist,
          reason: 'Setup automatique'
        });
        results.push(`${def.name} - cree`);
      }
    }

    await guild.roles.fetch().catch(() => null);
    const perms = staffSectionsPerms(guild);
    const generalPerms = perms.general;
    const basePerms = perms.moderation;
    const devPerms = perms.developpement;
    const directionPerms = perms.direction;

    const sections = [
      { name: 'General', channels: ['annonces-staff', 'discussion-staff', 'absences'], perms: generalPerms },
      { name: 'Moderation', channels: ['sanctions', 'preuves', 'logs-moderation'], perms: basePerms },
      { name: 'Developpement', channels: ['todo', 'bugs', 'changelog'], perms: devPerms },
      { name: 'Direction', channels: ['decisions', 'reunions'], perms: directionPerms }
    ];

    for (const section of sections) {
      let category = guild.channels.cache.find(c => c.type === ChannelType.GuildCategory && normalizeRoleName(c.name).replace(/\s+/g, '') === normalizeRoleName(section.name));
      if (!category) {
        category = await guild.channels.create({
          name: section.name, type: ChannelType.GuildCategory,
          permissionOverwrites: section.perms, reason: 'Setup automatique'
        });
        results.push(`Categorie ${section.name} - cree`);
      } else {
        results.push(`Categorie ${section.name} - deja en place (permissions mises a jour)`);
      }

      for (const chName of section.channels) {
        const existing = guild.channels.cache.find(c => c.name === chName && c.parentId === category.id);
        if (!existing) {
          await guild.channels.create({
            name: chName, type: ChannelType.GuildText,
            parent: category.id, permissionOverwrites: section.perms,
            reason: 'Setup automatique'
          });
        }
      }
    }

    // Permissions de toutes les categories existantes (et de leurs salons)
    await syncStaffSections(guild);
    for (const discordCategoryId of staffCategoryIds.values()) {
      const ticketCategory = await guild.channels.fetch(discordCategoryId).catch(() => null);
      if (ticketCategory) {
        await ticketCategory.permissionOverwrites.set(ticketPermissionOverwrites(guild)).catch(() => null);
      }
    }

    const text = new TextDisplayBuilder().setContent(
      `### Setup termine\n\n${results.join('\n')}\n\nUtilisez /sync pour configurer les tickets.`
    );
    const container = new ContainerBuilder()
      .setAccentColor(config.colors.success)
      .addTextDisplayComponents(text);

    await interaction.editReply({
      components: [container.toJSON()],
      flags: MessageFlags.IsComponentsV2
    });

    logger.info('[SETUP] Serveur staff configure');
  } catch (err) {
    logger.error('[SETUP] Erreur:', err.message);
    await interaction.editReply({ content: `Erreur: ${err.message}` });
  }
}

// ── Enregistrer le listener MP sur le client ──────────────────
export function registerTicketListeners(client) {
  client.on(Events.MessageCreate, async (message) => {
    if (message.author.bot) return;

    // MP du joueur -> staff
    if (message.channel.type === ChannelType.DM) {
      return handleDmMessage(message);
    }

    // Message du staff sans /r ou +r : reste dans le salon (note interne)
    if (channelToUser.has(message.channel.id)) {
      return recordStaffNote(message);
    }
  });

  client.on(Events.MessageUpdate, async (oldMessage, newMessage) => {
    if (!sourceToReply.has(newMessage.id)) return;
    await handleStaffMessageUpdate(oldMessage, newMessage).catch(err => logger.error('[TICKET] Modification +r:', err.message));
  });
}

// ── Helpers ───────────────────────────────────────────────────
function slugify(input) {
  return input.toString().toLowerCase()
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .replace(/-{2,}/g, '-') || 'user';
}

function formatDuration(ms) {
  const s = Math.floor(ms / 1000);
  const m = Math.floor(s / 60);
  const h = Math.floor(m / 60);
  const d = Math.floor(h / 24);
  if (d > 0) return `${d}j ${h % 24}h`;
  if (h > 0) return `${h}h ${m % 60}min`;
  if (m > 0) return `${m}min`;
  return `${s}s`;
}

function generateTextTranscript(userId, ticket) {
  const lines = [];
  const divider = '-'.repeat(50);
  lines.push(divider);
  lines.push(`  TICKET #${String(ticket.ticketNumber).padStart(4, '0')} - ${ticket.categoryLabel}`);
  lines.push(`  Joueur   : ${userId}`);
  const added = Object.entries(ticket.participants || {}).map(([id, info]) => `${info.tag || id} (${id})`);
  if (added.length) lines.push(`  Ajoutes  : ${added.join(', ')}`);
  lines.push(`  Ouvert   : ${new Date(ticket.openedAt).toLocaleString('fr-FR')}`);
  lines.push(`  Ferme    : ${new Date().toLocaleString('fr-FR')}`);
  lines.push(`  Messages : ${ticket.messages.length}`);
  lines.push(divider);
  lines.push('');
  for (const msg of ticket.messages) {
    const time = new Date(msg.timestamp).toLocaleString('fr-FR');
    const role = msg.isNote ? 'NOTE STAFF' : msg.isStaff ? 'STAFF' : 'JOUEUR';
    lines.push(`[${time}] [${role}] ${msg.author}`);
    lines.push(msg.content || '(pas de texte)');
    if (msg.editedBy) lines.push(`(modifie par ${msg.editedBy})`);
    if (msg.attachments?.length) lines.push(`Pieces jointes : ${msg.attachments.join(', ')}`);
    lines.push('');
  }
  lines.push(divider);
  lines.push('  FIN DU TRANSCRIPT');
  lines.push(divider);
  return lines.join('\n');
}

// Exports pour compatibilite avec les anciens handlers
export const TICKET_CATEGORY_IDS = new Set();
export async function handleTicketOpenClick() {}
export async function handleTicketLangClick() {}
export async function handleTicketModalSubmit() {}
export async function handleTicketTranscript() {}
export async function handleTicketDelete() {}
