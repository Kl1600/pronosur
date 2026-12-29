import dotenv from 'dotenv';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';

const __dirname = dirname(fileURLToPath(import.meta.url));
dotenv.config({ path: join(__dirname, '../../.env') });

function parseColor(val, fallback) {
  if (!val) return fallback;
  const cleaned = val.toString().replace('#', '').replace('0x', '');
  const parsed = parseInt(cleaned, 16);
  return isNaN(parsed) ? fallback : parsed;
}

function normalizeStatusType(value, fallback = 'Watching') {
  if (!value) return fallback;

  const normalized = value.toString().trim().toLowerCase();
  const mapping = {
    playing: 'Playing',
    watching: 'Watching',
    listening: 'Listening',
    competing: 'Competing'
  };

  return mapping[normalized] || fallback;
}

function normalizePresence(value, fallback = 'online') {
  if (!value) return fallback;

  const normalized = value.toString().trim().toLowerCase();
  const allowed = new Set(['online', 'idle', 'dnd', 'invisible']);
  return allowed.has(normalized) ? normalized : fallback;
}

export default {
  token: process.env.DISCORD_TOKEN,
  guildId: process.env.DEV_GUILD_ID || process.env.GUILD_ID || process.env.DISCORD_GUILD_ID || null,

  // Serveur staff (pour le systeme de tickets MP relay)
  staffGuildId: process.env.STAFF_GUILD_ID || '1586998852534407211',

  prefix: process.env.BOT_PREFIX || '+',

  debug: process.argv.includes('--debug') || process.env.DEBUG === 'true',

  colors: {
    primary: parseColor(process.env.COLOR_PRIMARY, 0x2b2d31),
    secondary: parseColor(process.env.COLOR_SECONDARY, 0x1a1a1a),
    error: parseColor(process.env.COLOR_ERROR, 0xf87171),
    success: parseColor(process.env.COLOR_SUCCESS, 0x4ade80)
  },

  roles: {
    owner: process.env.ROLE_OWNER || '1586999254470369320',
    // Owners du bot par ID de compte (en plus du role owner)
    ownerIds: String(process.env.BOT_OWNER_IDS || '308376319463522327,1210345151424364545')
      .split(',').map(v => v.trim()).filter(Boolean),
    admin: process.env.ROLE_ADMIN || '',
    permBot: process.env.ROLE_PERM_BOT || process.env.ROLE_ADMIN || '',
    fr: process.env.ROLE_FR || '',
    en: process.env.ROLE_EN || '',
    staff: process.env.ROLE_STAFF || '',
    autorole: process.env.ROLE_AUTOROLE || ''
  },

  channels: {
    welcome: process.env.CHANNEL_WELCOME || '',
    logs: process.env.CHANNEL_LOGS || '',
    staffapply: process.env.CHANNEL_STAFFAPPLY || '',
    inviteLeaderboard: process.env.CHANNEL_INVITE_LEADERBOARD || '',
    betaFeedback: process.env.CHANNEL_BETA_FEEDBACK || '',
    errors: process.env.CHANNEL_ERRORS || '',
    guildTagLogs: process.env.CHANNEL_GUILD_TAG_LOGS || '',
    memberCount: process.env.CHANNEL_MEMBER_COUNT || ''
  },

  ticketRoutingRoles: {
    moderation: process.env.TICKET_ROLE_MODERATION || '',
    event: process.env.TICKET_ROLE_EVENT || '',
    streamer: process.env.TICKET_ROLE_STREAMER || '',
    support: process.env.TICKET_ROLE_SUPPORT || '',
    server: process.env.TICKET_ROLE_SERVER || ''
  },

  beta: {
    roleId: process.env.ROLE_BETA || ''
  },

  logs: {
    general: process.env.LOG_GENERAL || '',
    message: process.env.LOG_MESSAGE || '',
    voice: process.env.LOG_VOICE || '',
    dm: process.env.LOG_DM || '',
    ticket: process.env.LOG_TICKET || '',
    announcement: process.env.LOG_ANNOUNCEMENT || '',
    command: process.env.LOG_COMMAND || '',
    sanction: process.env.LOG_SANCTION || '',
    staffApply: process.env.LOG_STAFFAPPLY || ''
  },

  welcome: {
    banner: process.env.WELCOME_BANNER || '',
    defaultLang: process.env.DEFAULT_LANG || 'fr'
  },

  notifications: {
    patchNotes: process.env.ROLE_PATCHNOTES || '',
    ticket: process.env.ROLE_NOTIF_TICKET || '',
    errorUser: process.env.ERROR_PING_USER_ID || ''
  },

  tickets: {
    categoryId: process.env.TICKET_CATEGORY_ID || '',
    categoryFrId: process.env.TICKET_CATEGORY_FR_ID || null,
    categoryEnId: process.env.TICKET_CATEGORY_EN_ID || null,
    supportRoleId: process.env.TICKET_SUPPORT_ROLE_ID || '',
    maxOpenTickets: parseInt(process.env.TICKET_MAX_OPEN || '1', 10)
  },

  // Categories de tickets pour le systeme MP relay
  ticketCategories: [
    { id: 'support', label: 'Support / Questions', description: 'Une question ou besoin d\'aide', color: 0x5865f2 },
    { id: 'bug', label: 'Bug / Problème technique', description: 'Bug en jeu, crash ou souci de connexion', color: 0xf97316 },
    { id: 'boutique', label: 'Boutique', description: 'Question sur la boutique ou un achat', color: 0x57f287 },
    { id: 'wype', label: 'Wype', description: 'Demande de wype de personnage', color: 0xf5c542 },
    { id: 'sanction', label: 'Contestation de sanction', description: 'Demande d\'unban ou contester un warn, kick ou mute', color: 0x9ca3af },
    { id: 'plainte', label: 'Plainte Staff', description: 'Signaler un comportement staff', color: 0xed4245 },
    { id: 'legal', label: 'Légal', description: 'Entreprise, job ou demande RP légale', color: 0x3b82f6 },
    { id: 'illegal', label: 'Illégal', description: 'Organisation, gang ou demande RP illégale', color: 0x7c2d12 },
    { id: 'partenariat', label: 'Partenariat / Streamer', description: 'Proposer un partenariat ou devenir streamer', color: 0xa855f7 }
  ],

  // Referents : un role et un salon prive par referent, dans cette categorie (synchronise au demarrage)
  referents: {
    categoryId: process.env.REFERENT_CATEGORY_ID || '1587196615909970100',
    roles: [
      { key: 'streamers-anim', label: 'Référent streamers/anim', color: 0xa78bfa },
      { key: 'illegal', label: 'Référent Illégal', color: 0xe5e7eb },
      { key: 'fo', label: 'Référent FO', color: 0x1e6fa8 },
      { key: 'entreprises', label: 'Référent Entreprises', color: 0xf5c518 },
      { key: 'services-publics', label: 'Référent Services Publics', color: 0x4aa3df },
      { key: 'secours', label: 'Référent Secours', color: 0xb91c1c }
    ]
  },

  guide: {
    channels: {
      presentation: process.env.GUIDE_CHANNEL_PRESENTATION || '',
      announcements: process.env.GUIDE_CHANNEL_ANNOUNCEMENTS || '',
      rules: process.env.GUIDE_CHANNEL_RULES || '',
      support: process.env.GUIDE_CHANNEL_SUPPORT || '',
      status: process.env.GUIDE_CHANNEL_STATUS || '',
      patchnotes: process.env.GUIDE_CHANNEL_PATCHNOTES || ''
    }
  },

  streamer: {
    role: process.env.ROLE_STREAMER || '',
    announceChannel: process.env.CHANNEL_STREAM_ANNOUNCE || '',
    pingRole: process.env.ROLE_STREAM_NOTIFY || ''
  },

  status: {
    text: process.env.BOT_STATUS_TEXT
      || process.env.STATUT_BOT
      || process.env.BOT_ACTIVITY_TEXT
      || 'ParisLife RP',
    type: normalizeStatusType(process.env.BOT_STATUS_TYPE || process.env.BOT_ACTIVITY_TYPE, 'Watching'),
    presence: normalizePresence(process.env.BOT_PRESENCE, 'online')
  }
};
