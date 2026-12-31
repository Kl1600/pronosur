import { ChannelType, ContainerBuilder, TextDisplayBuilder, Events } from 'discord.js';
import { query, run, get } from '../database/db.js';
import { sendV2Container, appendSeparatorComponent } from '../utils/v2Helper.js';
import { isStaffMember } from '../utils/owner.js';
import config from '../config/config.js';
import * as logger from '../utils/logger.js';

// ─────────────────────────────────────────────────────────────
// Assistant de recherche de logs (fait maison, sans IA payante)
// - indexe les messages des salons de logs du serveur staff
//   (categories dont le nom contient « logs »)
// - repond aux mentions du bot par le staff : « @bot qui s'est deconnecte en dernier ? »
// ─────────────────────────────────────────────────────────────

const BACKFILL_PER_CHANNEL = 1000;   // messages repris par salon au premier demarrage
const RETENTION_DAYS = 90;           // logs gardes dans la base du bot
const MAX_RESULTS = 10;

function normalize(text) {
  return String(text || '')
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();
}

function words(text) {
  return normalize(text).replace(/<@!?\d+>/g, ' ').replace(/[^a-z0-9_#@ ]+/g, ' ').split(/\s+/).filter(Boolean);
}

// ── Base de donnees ───────────────────────────────────────────
let ready = false;

async function initTables() {
  if (ready) return;
  await run(`CREATE TABLE IF NOT EXISTS log_entries (
    message_id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    channel_name TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    title TEXT,
    body TEXT,
    search_text TEXT NOT NULL,
    url TEXT
  )`);
  await run('CREATE INDEX IF NOT EXISTS idx_log_entries_time ON log_entries (created_at)');
  await run('CREATE INDEX IF NOT EXISTS idx_log_entries_channel ON log_entries (channel_name, created_at)');
  ready = true;
}

// ── Salons de logs ────────────────────────────────────────────
export function isLogChannel(channel) {
  if (!channel || channel.guildId !== config.staffGuildId) return false;
  if (channel.type !== ChannelType.GuildText) return false;
  const parent = channel.parent;
  return Boolean(parent && normalize(parent.name).includes('logs'));
}

function logChannelsOf(guild) {
  return [...guild.channels.cache.values()].filter(isLogChannel);
}

// ── Extraction du texte d'un message de log ───────────────────
function extractLog(message) {
  const parts = [];
  if (message.content) parts.push(message.content);
  let title = '';
  for (const embed of message.embeds || []) {
    if (embed.title && !title) title = embed.title;
    if (embed.author?.name) parts.push(embed.author.name);
    if (embed.title) parts.push(embed.title);
    if (embed.description) parts.push(embed.description);
    for (const field of embed.fields || []) parts.push(`${field.name} : ${field.value}`);
    if (embed.footer?.text) parts.push(embed.footer.text);
  }
  const body = parts.join('\n').trim();
  return { title: title || (message.content || '').split('\n')[0].slice(0, 120), body };
}

async function indexMessage(message) {
  const { title, body } = extractLog(message);
  if (!body) return false;
  const result = await run(
    `INSERT OR IGNORE INTO log_entries (message_id, channel_id, channel_name, created_at, title, body, search_text, url)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
    [message.id, message.channelId, message.channel?.name || '', message.createdTimestamp, title, body.slice(0, 4000), normalize(body), message.url]
  );
  return result.changes > 0;
}

// Reprend l'historique des salons (au premier demarrage, puis seulement les nouveaux messages)
async function backfill(guild) {
  let total = 0;
  for (const channel of logChannelsOf(guild)) {
    try {
      const newest = await get('SELECT MAX(created_at) AS t FROM log_entries WHERE channel_id = ?', [channel.id]);
      const stopAt = newest?.t || 0;
      let before;
      let fetched = 0;
      while (fetched < BACKFILL_PER_CHANNEL) {
        const batch = await channel.messages.fetch({ limit: 100, before }).catch(() => null);
        if (!batch?.size) break;
        let reachedKnown = false;
        for (const message of batch.values()) {
          if (message.createdTimestamp <= stopAt) { reachedKnown = true; continue; }
          if (await indexMessage(message)) total++;
        }
        fetched += batch.size;
        before = batch.last().id;
        if (reachedKnown || batch.size < 100) break;
      }
    } catch (err) {
      logger.error(`[LOGS] Lecture impossible du salon #${channel.name}:`, err.message);
    }
  }
  return total;
}

// ── Comprehension de la question ──────────────────────────────
// mot de la question -> morceau du nom du salon de logs
const TYPE_KEYWORDS = [
  [['deco', 'deconnecte', 'deconnectee', 'deconnexion', 'deconnexions', 'crash', 'crashe', 'altf4', 'quitte', 'timeout', 'parti', 'partie'], 'deconnexion'],
  [['nouveau', 'nouveaux', 'arrivee', 'arrive', 'premiere'], 'nouveau_joueur'],
  [['mort', 'morts', 'tue', 'tuee', 'meurtre', 'kill'], 'mort'],
  [['revive', 'rea', 'reanimation', 'reanime', 'soigne'], 'revive'],
  [['combat', 'tir', 'tire', 'degat', 'degats'], 'combat'],
  [['taze', 'tase', 'taser', 'tazer'], 'taze'],
  [['give'], 'give'],
  [['wype', 'wipe'], 'wype'],
  [['ban', 'banni', 'bannissement', 'bannissements', 'deban', 'unban'], 'bannissement'],
  [['facture', 'factures'], 'facture'],
  [['amende', 'amendes'], 'amende'],
  [['armurerie', 'arme', 'armes'], 'armurerie'],
  [['boutique', 'tebex'], 'boutique'],
  [['drogue', 'drogues'], 'drogue'],
  [['blanchiment', 'blanchi'], 'blanchiment'],
  [['braquage', 'braquages', 'braque'], 'braquage'],
  [['cambriolage', 'cambriole'], 'cambriolage'],
  [['kidnapping', 'kidnap', 'enlevement'], 'kidnapping'],
  [['gofast'], 'gofast'],
  [['atm', 'distributeur'], 'atm'],
  [['concess', 'concession', 'concessionnaire'], 'concess'],
  [['marche', 'noir'], 'marche_noir'],
  [['tweet', 'twitter'], 'tweet'],
  [['iphone', 'telephone'], 'iphone']
];

const STOPWORDS = new Set(('qui quoi quand ou est c s se sest a as ai les le la l un une des de du d en dans pour par sur avec et ou mais ' +
  'il elle ils on je tu me moi te nous vous y au aux ce cet cette ces son sa ses leur leurs mon ma mes ton ta tes ' +
  'dernier derniere derniers dernieres recent recents recente recemment montre montres affiche donne donnes trouve cherche ' +
  'liste logs log voir vois peux peut stp svp merci bot assistant combien depuis entre avant apres ' +
  'aujourd hui hier soir matin nuit heure heures h min minute minutes jour jours semaine cette ' +
  'que quel quelle quels quelles fait faits fais ete etait joueur joueurs personne personnes fois ya y avoir avait ' +
  'il ils elle elles lui eux tout tous toutes toute moment peu plus moins rien quelqu').split(/\s+/));

function parseTime(text) {
  const t = normalize(text).replace(/['’]/g, ' ');
  const now = Date.now();
  const startOfDay = (offsetDays) => {
    const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Paris', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(now - offsetDays * 86400000));
    const [y, m, d] = parts.split('-').map(Number);
    // minuit heure de Paris (approximation : decalage actuel de Paris)
    const offset = new Date(new Date().toLocaleString('en-US', { timeZone: 'Europe/Paris' })).getTime() - new Date(new Date().toLocaleString('en-US', { timeZone: 'UTC' })).getTime();
    return Date.UTC(y, m - 1, d) - offset;
  };
  const n = t.match(/(\d+)\s*(min|minute|minutes|h|heure|heures|j|jour|jours)\b/);
  if (n) {
    const value = Number(n[1]);
    const unit = n[2].startsWith('min') ? 60000 : n[2].startsWith('h') ? 3600000 : 86400000;
    return { since: now - value * unit, label: `depuis ${n[1]} ${n[2]}` };
  }
  if (/\bhier\b/.test(t)) return { since: startOfDay(1), until: startOfDay(0), label: 'hier' };
  if (/aujourd ?hui|\bce jour\b/.test(t)) return { since: startOfDay(0), label: "aujourd'hui" };
  if (/\bce soir\b/.test(t)) return { since: startOfDay(0) + 18 * 3600000, label: 'ce soir' };
  if (/\bsemaine\b/.test(t)) return { since: now - 7 * 86400000, label: '7 derniers jours' };
  return { label: null };
}

export function parseQuestion(question, knownChannelNames = []) {
  const tokens = words(question);
  const types = new Set();
  const used = new Set();

  for (const token of tokens) {
    for (const [keys, type] of TYPE_KEYWORDS) {
      if (keys.includes(token)) { types.add(type); used.add(token); }
    }
    // nom de salon tape directement (ex : « braquage_banque », « #log_parislife »)
    const plain = token.replace(/^#/, '');
    if (knownChannelNames.some(name => normalize(name) === plain)) { types.add(plain); used.add(token); }
  }
  if (/alt\s*f4/.test(normalize(question))) { types.add('deconnexion'); }

  const ids = [...String(question).matchAll(/<@!?(\d{17,20})>|\b(\d{17,20})\b/g)].map(m => m[1] || m[2]);
  const quoted = [...String(question).matchAll(/["«]\s*([^"»]+?)\s*["»]/g)].map(m => normalize(m[1]));
  const time = parseTime(question);

  const terms = quoted.length ? quoted : tokens.filter(tok =>
    !used.has(tok) && !STOPWORDS.has(tok) && !/^\d{17,20}$/.test(tok) && !/^\d+$/.test(tok) && tok.length >= 3 && tok !== 'alt' && tok !== 'f4'
  );

  const singular = /\ben dernier\b|\bdernier\b|\bderniere\b|\bla derniere\b|\ble dernier\b/.test(normalize(question))
    && !/\bderniers\b|\bdernieres\b/.test(normalize(question));

  return { types: [...types], ids, terms: [...new Set([...terms])], time, singular };
}

async function searchLogs({ types, ids, terms, time }, limit) {
  const where = [];
  const params = [];
  if (types.length) {
    where.push(`(${types.map(() => 'channel_name LIKE ?').join(' OR ')})`);
    params.push(...types.map(type => `%${type}%`));
  }
  for (const id of ids) { where.push('search_text LIKE ?'); params.push(`%${id}%`); }
  for (const term of terms) { where.push('search_text LIKE ?'); params.push(`%${term}%`); }
  if (time.since) { where.push('created_at >= ?'); params.push(time.since); }
  if (time.until) { where.push('created_at < ?'); params.push(time.until); }

  const sql = `SELECT * FROM log_entries ${where.length ? `WHERE ${where.join(' AND ')}` : ''} ORDER BY created_at DESC LIMIT ?`;
  return query(sql, [...params, limit]);
}

// Raison de deconnexion FiveM -> explication pour le staff
function disconnectHint(entry) {
  const t = entry.search_text || '';
  if (/game crashed|crash/.test(t)) return 'Crash du jeu';
  if (/timed out|timeout|time out/.test(t)) return 'Perte de connexion ou jeu ferme de force';
  if (/exiting|disconnected|quit|deconnexion volontaire/.test(t)) return 'Fermeture normale (quitter ou Alt+F4), pas un crash';
  if (/kick|banni|ban/.test(t)) return 'Expulse ou banni';
  return null;
}

function snippet(entry) {
  const lines = String(entry.body || '').split('\n').map(l => l.trim()).filter(Boolean);
  return lines.slice(0, 4).join(' | ').replace(/\s+/g, ' ').slice(0, 220);
}

function helpText() {
  return [
    '### Assistant logs',
    'Mentionne-moi avec ta question, par exemple :',
    '> @bot qui s\'est déconnecté en dernier ?',
    '> @bot déconnexions de kl00 aujourd\'hui',
    '> @bot derniers revive depuis 2h',
    '> @bot logs de 1481543558715408426 hier',
    '> @bot taze "Jean Dupont"',
    '-# Je cherche dans les salons des catégories « logs » du serveur staff. Mets un nom entre guillemets pour une recherche exacte.'
  ].join('\n');
}

async function answer(message, question) {
  const container = new ContainerBuilder().setAccentColor(config.colors.primary);
  const guild = message.client.guilds.cache.get(config.staffGuildId);
  const channelNames = guild ? logChannelsOf(guild).map(c => c.name) : [];
  const parsed = parseQuestion(question, channelNames);

  if (!question.trim() || (!parsed.types.length && !parsed.ids.length && !parsed.terms.length && !parsed.time.label)) {
    container.addTextDisplayComponents(new TextDisplayBuilder().setContent(helpText()));
    return sendV2Container(message.channel, container);
  }

  const limit = parsed.singular ? 5 : MAX_RESULTS;
  let results = await searchLogs(parsed, limit);
  let relaxed = false;
  // Rien trouve avec tous les mots : on reessaie sans les mots libres (souvent des mots de la phrase)
  if (!results.length && parsed.terms.length && (parsed.types.length || parsed.ids.length)) {
    results = await searchLogs({ ...parsed, terms: [] }, limit);
    relaxed = results.length > 0;
  }

  const criteria = [
    parsed.types.length ? `type : ${parsed.types.join(', ')}` : null,
    parsed.ids.length ? `ID : ${parsed.ids.join(', ')}` : null,
    parsed.terms.length && !relaxed ? `mots : ${parsed.terms.join(', ')}` : null,
    parsed.time.label ? `période : ${parsed.time.label}` : null
  ].filter(Boolean).join(' · ');

  if (!results.length) {
    container.addTextDisplayComponents(new TextDisplayBuilder().setContent(
      `### Aucun log trouvé\n-# ${criteria || 'aucun critère'}\n\nEssaie avec moins de mots, ou un nom entre guillemets. Mentionne-moi sans rien pour voir des exemples.`
    ));
    return sendV2Container(message.channel, container);
  }

  const header = parsed.singular
    ? `### Le plus récent`
    : `### ${results.length} log${results.length > 1 ? 's' : ''} trouvé${results.length > 1 ? 's' : ''}`;
  container.addTextDisplayComponents(new TextDisplayBuilder().setContent(
    `${header}\n-# ${criteria}${relaxed ? ' (sans les mots libres de la question)' : ''}`
  ));
  appendSeparatorComponent(container);

  const lines = results.map((entry, i) => {
    const ts = Math.floor(entry.created_at / 1000);
    const hint = entry.channel_name.includes('deconnexion') ? disconnectHint(entry) : null;
    const first = parsed.singular && i === 0;
    return `${first ? '**' : ''}<t:${ts}:f> · #${entry.channel_name}${first ? '**' : ''}\n` +
      `${snippet(entry)}${hint ? `\n> ${hint}` : ''}\n[Voir le log](${entry.url})`;
  });

  // Discord limite un bloc de texte : on coupe proprement
  let block = '';
  for (const line of lines) {
    if ((block + '\n\n' + line).length > 3500) break;
    block += (block ? '\n\n' : '') + line;
  }
  container.addTextDisplayComponents(new TextDisplayBuilder().setContent(block));
  return sendV2Container(message.channel, container);
}

// ── Branchement sur le bot ────────────────────────────────────
export function registerLogAssistant(client) {
  client.on(Events.MessageCreate, async (message) => {
    try {
      // 1) Indexer chaque nouveau log (les logs viennent de webhooks/bots)
      if (isLogChannel(message.channel)) {
        await initTables();
        await indexMessage(message);
        return;
      }

      // 2) Repondre au staff qui mentionne le bot
      if (message.author.bot || !message.guild) return;
      if (!message.mentions.users.has(client.user.id) || message.mentions.everyone) return;
      if (!isStaffMember(message.member || message.author)) return;

      await initTables();
      const question = message.content.replace(new RegExp(`<@!?${client.user.id}>`, 'g'), '').trim();
      await message.channel.sendTyping().catch(() => null);
      await answer(message, question);
    } catch (err) {
      logger.error('[LOGS] Assistant :', err.message);
    }
  });
}

export async function initLogAssistant(client) {
  try {
    await initTables();
    await run('DELETE FROM log_entries WHERE created_at < ?', [Date.now() - RETENTION_DAYS * 86400000]);
    const guild = await client.guilds.fetch(config.staffGuildId);
    await guild.channels.fetch();
    const channels = logChannelsOf(guild);
    // Reprise de l'historique en arriere-plan pour ne pas bloquer le demarrage
    backfill(guild)
      .then(count => logger.info(`[LOGS] Assistant pret : ${channels.length} salons de logs, ${count} nouveaux logs indexes`))
      .catch(err => logger.error('[LOGS] Reprise de l\'historique impossible:', err.message));
  } catch (err) {
    logger.error('[LOGS] Initialisation de l\'assistant impossible:', err.message);
  }
}

export default { registerLogAssistant, initLogAssistant, parseQuestion, isLogChannel };
