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
// - recherche par ID Discord, mention, license FiveM ou pseudo Discord
// - apprend : le staff repond « good » ou « bad » a une reponse ;
//   apres « bad », il donne le bon salon et le bot retient le mot
// ─────────────────────────────────────────────────────────────

const BACKFILL_PER_CHANNEL = 1000;   // messages repris par salon au premier demarrage
const RETENTION_DAYS = 90;           // logs gardes dans la base du bot
const MAX_RESULTS = 10;
const FEEDBACK_WINDOW_MS = 15 * 60000;   // « good » / « bad » sans repondre : derniere reponse des 15 min
const CORRECTION_WINDOW_MS = 3 * 60000;  // temps pour donner la correction apres « bad »

function normalize(text) {
  return String(text || '')
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();
}

function words(text) {
  return normalize(text)
    .replace(/<[@#][!&]?\d+>/g, ' ')
    .replace(/\b(license2?|licence|steam|fivem|xbl|live|discord|char\d*):[a-z0-9]+/g, ' ')
    .replace(/[^a-z0-9_#@.\- ]+/g, ' ')
    .split(/\s+/)
    .map(w => w.replace(/^[.@-]+|[.-]+$/g, ''))
    .filter(Boolean);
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
  // Reponses donnees (pour rattacher « good » / « bad »)
  await run(`CREATE TABLE IF NOT EXISTS log_answers (
    message_id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    asked_by TEXT NOT NULL,
    question TEXT NOT NULL,
    parsed TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    verdict TEXT,
    verdict_by TEXT
  )`);
  // Mots appris : mot de question -> salon de logs, avec un score
  await run(`CREATE TABLE IF NOT EXISTS log_learned (
    word TEXT NOT NULL,
    type TEXT NOT NULL,
    score INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (word, type)
  )`);
  ready = true;
}

// ── Salons de logs ────────────────────────────────────────────
export function isLogChannel(channel) {
  if (!channel || channel.guildId !== config.staffGuildId) return false;
  if (channel.type !== ChannelType.GuildText) return false;
  const parent = channel.parent;
  return Boolean(parent && normalize(parent.name).includes('logs'));
}

// « ❗・give-admin » -> « give-admin »
export function cleanChannelName(name) {
  return normalize(name).replace(/[^a-z0-9_-]+/g, '').replace(/^[-_]+|[-_]+$/g, '');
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
const BUILTIN_WORDS = new Set(TYPE_KEYWORDS.flatMap(([keys]) => keys));

// Mots de la question qui peuvent s'ecrire autrement dans les logs (FR / EN / ESX)
const TERM_SYNONYMS = {
  argent: ['argent', 'money', 'cash', 'liquide', 'bank', 'banque', 'black_money', 'sale', '€', '$'],
  money: ['money', 'argent', 'cash', 'bank', 'banque', 'black_money'],
  cash: ['cash', 'money', 'argent', 'liquide'],
  liquide: ['liquide', 'cash', 'money', 'argent'],
  banque: ['banque', 'bank'],
  sale: ['black_money', 'sale', 'dirty'],
  item: ['item', 'items', 'objet'],
  items: ['item', 'items', 'objet'],
  objet: ['objet', 'item', 'items'],
  objets: ['objet', 'item', 'items'],
  vehicule: ['vehicule', 'voiture', 'vehicle', 'car', 'plaque'],
  voiture: ['voiture', 'vehicule', 'vehicle', 'car', 'plaque'],
  job: ['job', 'metier', 'grade'],
  metier: ['metier', 'job', 'grade']
};
const synonymsOf = (term) => TERM_SYNONYMS[term] || [term];

const STOPWORDS = new Set(('qui quoi quand ou est c s se sest a as ai les le la l un une des de du d en dans pour par sur avec et ou mais ' +
  'il elle ils on je tu me moi te nous vous y au aux ce cet cette ces son sa ses leur leurs mon ma mes ton ta tes ' +
  'dernier derniere derniers dernieres recent recents recente recemment montre montres affiche donne donnes trouve cherche ' +
  'liste logs log voir vois peux peut stp svp merci bot assistant combien depuis entre avant apres ' +
  'aujourd hui hier soir matin nuit heure heures h min minute minutes jour jours semaine cette ' +
  'que quel quelle quels quelles fait faits fais ete etait joueur joueurs personne personnes fois ya y avoir avait ' +
  'il ils elle elles lui eux tout tous toutes toute moment peu plus moins rien quelqu ' +
  'id discord license licence pseudo nom identifiant good bad etre sont etais donner donne donnes meme soi auto').split(/\s+/));

function parseTime(text) {
  const t = normalize(text).replace(/['’]/g, ' ');
  const now = Date.now();
  const startOfDay = (offsetDays) => {
    const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Paris', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(now - offsetDays * 86400000));
    const [y, m, d] = parts.split('-').map(Number);
    // minuit heure de Paris (decalage actuel de Paris)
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

/**
 * @param {string} question
 * @param {string[]} knownChannelNames noms des salons de logs
 * @param {Map<string, string[]>} learned mots appris -> salons
 */
export function parseQuestion(question, knownChannelNames = [], learned = new Map()) {
  const raw = String(question || '');
  const tokens = words(raw);
  const types = new Set();
  const used = new Set();
  const learnedUsed = [];

  for (const token of tokens) {
    for (const [keys, type] of TYPE_KEYWORDS) {
      if (keys.includes(token)) { types.add(type); used.add(token); }
    }
    // nom de salon tape directement (ex : « braquage_banque », « #log_parislife »)
    const plain = token.replace(/^#/, '').replace(/-/g, '_');
    if (plain.length >= 3 && knownChannelNames.some(name => cleanChannelName(name).replace(/-/g, '_') === plain)) { types.add(plain); used.add(token); }
    // mots appris grace aux « good » / « bad »
    if (!used.has(token) && learned.has(token)) {
      for (const type of learned.get(token)) { types.add(type); learnedUsed.push([token, type]); }
      used.add(token);
    }
  }
  if (/alt\s*f4/.test(normalize(raw))) types.add('deconnexion');

  // Identifiants : ID Discord ou mention, license FiveM (avec ou sans prefixe)
  const ids = [...raw.matchAll(/<@!?(\d{17,20})>|\b(\d{17,20})\b/g)].map(m => m[1] || m[2]);
  const licenses = [...normalize(raw).matchAll(/\b(?:license2?|licence|steam|fivem|xbl|live|char\d*):([a-z0-9]+)\b|\b([a-f0-9]{40})\b/g)]
    .map(m => m[1] || m[2]);
  const quoted = [...raw.matchAll(/["«]\s*([^"»]+?)\s*["»]/g)].map(m => normalize(m[1]));
  const time = parseTime(raw);

  const terms = quoted.length ? quoted : tokens.filter(tok =>
    !used.has(tok) && !STOPWORDS.has(tok) && !/^\d+$/.test(tok) && !licenses.includes(tok)
    && tok.length >= 3 && tok !== 'alt' && tok !== 'f4' && !/^(lui|soi)-?meme$/.test(tok)
  );

  const n = normalize(raw);
  // « s'est give », « se give », « a lui-meme » : give fait a soi-meme (champ « Give a lui-meme : Oui » des logs)
  const selfGive = /\bs ?(est|etre|etait)\s+(auto)?give|\bse\s+(auto)?give|\bautogive|lui[- ]?meme|soi[- ]?meme/.test(n.replace(/['’]/g, ' '));
  if (selfGive) types.add('give');
  const singular = /\ben dernier\b|\bdernier\b|\bderniere\b/.test(n) && !/\bderniers\b|\bdernieres\b/.test(n);

  return {
    types: [...types],
    ids: [...new Set(ids)],
    licenses: [...new Set(licenses)],
    terms: [...new Set(terms)],
    time,
    singular,
    selfGive,
    learnedUsed
  };
}

// Pseudo Discord tape dans la question -> ID du membre (serveur principal ou staff)
async function resolveDiscordNames(client, terms) {
  const found = new Map();
  const guilds = [config.guildId, config.staffGuildId].map(id => client.guilds.cache.get(id)).filter(Boolean);
  for (const term of terms) {
    if (term.includes(' ') || term.length < 2) continue;
    const ids = new Set();
    for (const guild of guilds) {
      const members = await guild.members?.fetch?.({ query: term, limit: 10 }).catch(() => null);
      for (const member of members?.values?.() || []) {
        const names = [member.user?.username, member.user?.globalName, member.nickname, member.displayName].map(normalize);
        if (names.includes(term)) ids.add(member.id);
      }
    }
    if (ids.size) found.set(term, [...ids]);
  }
  return found;
}

async function loadLearned() {
  const rows = await query('SELECT word, type FROM log_learned WHERE score >= 1');
  const map = new Map();
  for (const row of rows) {
    if (!map.has(row.word)) map.set(row.word, []);
    map.get(row.word).push(row.type);
  }
  return map;
}

// Chaque groupe = une liste de variantes (OU) ; tous les groupes doivent correspondre (ET)
async function searchLogs({ types, groups, time }, limit) {
  const where = [];
  const params = [];
  if (types.length) {
    where.push(`(${types.map(() => 'channel_name LIKE ?').join(' OR ')})`);
    params.push(...types.map(type => `%${type}%`));
  }
  for (const group of groups) {
    where.push(`(${group.map(() => 'search_text LIKE ?').join(' OR ')})`);
    params.push(...group.map(value => `%${normalize(value)}%`));
  }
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
  const lines = String(entry.body || '')
    .replace(/<@&\d+>/g, '')                 // mentions de role (« @role inconnu »)
    .replace(/<a?:\w+:\d+>/g, '')           // emojis personnalises
    .split('\n').map(l => l.trim()).filter(Boolean);
  if (lines.length <= 1) return (lines[0] || '').slice(0, 300);
  const [title, ...rest] = lines;
  const rank = (line) => {
    const l = normalize(line);
    if (/^(montant|item|quantite|type|raison|give a lui-meme : oui|arme|vehicule|plaque|grade)\b/.test(l)) return 0;
    if (/^(staff|joueur|nom rp|nom prenom rp|nom|cible|auteur)\b/.test(l)) return 1;
    if (/^(license|licence|identifiant|discord|position|🆔|give a lui-meme : non|metier)/.test(l)) return 3;
    return 2;
  };
  const picked = rest.map((line, i) => ({ line, i, r: rank(line) }))
    .filter(x => x.r < 3)
    .sort((a, b) => a.r - b.r || a.i - b.i)
    .slice(0, 5)
    .sort((a, b) => a.i - b.i)
    .map(x => x.line);
  return [title, ...picked].join(' | ').replace(/\s+/g, ' ').slice(0, 300);
}

function helpText() {
  return [
    '### Assistant logs',
    'Mentionne-moi avec ta question, par exemple :',
    '> @bot qui s\'est déconnecté en dernier ?',
    '> @bot déconnexions de kl00 aujourd\'hui',
    '> @bot derniers revive de @Paul depuis 2h',
    '> @bot logs de 1481543558715408426 hier',
    '> @bot logs de license:3f2a9c...',
    '> @bot taze "Jean Dupont"',
    'Un joueur se cherche par ID Discord, mention, pseudo Discord ou license.',
    '',
    '**M\'apprendre :** réponds `good` ou `bad` à ma réponse. Après un `bad`, donne-moi le bon salon (ex : `#revive_log`) et je retiendrai.',
    '-# Je cherche dans les salons des catégories « logs » du serveur staff. Mets un nom entre guillemets pour une recherche exacte.'
  ].join('\n');
}

function channelNamesFromMentions(text, guild) {
  return [...String(text).matchAll(/<#(\d+)>/g)]
    .map(m => guild?.channels.cache.get(m[1])?.name)
    .filter(Boolean)
    .map(cleanChannelName);
}

// Recherche complete a partir d'une question (et d'une eventuelle correction)
async function runSearch(client, question, extra = null) {
  const guild = client.guilds.cache.get(config.staffGuildId);
  const channelNames = guild ? logChannelsOf(guild).map(c => c.name) : [];
  const learned = await loadLearned();
  const parsed = parseQuestion(question, channelNames, learned);
  parsed.types.push(...channelNamesFromMentions(question, guild));

  if (extra) {
    // correction donnee apres « bad » : ses salons remplacent ceux de la question
    parsed.types = [...new Set(extra.types)];
    if (extra.terms.length) parsed.terms = extra.terms;
    parsed.learnedUsed = [];
  }
  parsed.types = [...new Set(parsed.types)];

  const resolved = await resolveDiscordNames(client, parsed.terms);
  parsed.playerNames = [...resolved.keys()];
  const selfGroup = parsed.selfGive ? [['lui-meme : oui', '(a lui-meme)']] : [];
  const groups = [
    ...selfGroup,
    ...parsed.ids.map(id => [id]),
    ...parsed.licenses.map(lic => [lic]),
    ...parsed.terms.map(term => [...synonymsOf(term), ...(resolved.get(term) || [])])
  ];

  const empty = !parsed.types.length && !groups.length && !parsed.time.label;
  if (empty) return { parsed, empty: true };

  const limit = parsed.singular ? 5 : MAX_RESULTS;
  let results = await searchLogs({ types: parsed.types, groups, time: parsed.time }, limit);
  let relaxed = false;
  // Rien trouve avec tous les mots : on reessaie sans les mots libres (souvent des mots de la phrase)
  const strictGroups = [
    ...selfGroup,
    ...parsed.ids.map(id => [id]),
    ...parsed.licenses.map(lic => [lic]),
    ...parsed.terms.filter(t => resolved.has(t)).map(t => [t, ...resolved.get(t)])
  ];
  if (!results.length && strictGroups.length < groups.length && (parsed.types.length || strictGroups.length)) {
    results = await searchLogs({ types: parsed.types, groups: strictGroups, time: parsed.time }, limit);
    relaxed = results.length > 0;
  }
  return { parsed, resolved, results, relaxed };
}

function buildAnswer({ parsed, resolved, results, relaxed, empty }, note = null) {
  const container = new ContainerBuilder().setAccentColor(config.colors.primary);
  if (empty) {
    container.addTextDisplayComponents(new TextDisplayBuilder().setContent(helpText()));
    return container;
  }

  const freeTerms = parsed.terms.filter(t => !resolved?.has(t));
  const players = [
    ...parsed.ids.map(id => `<@${id}>`),
    ...parsed.licenses.map(lic => `license ${lic.slice(0, 12)}${lic.length > 12 ? '...' : ''}`),
    ...parsed.terms.filter(t => resolved?.has(t)).map(t => `${t} (${resolved.get(t).map(id => `<@${id}>`).join(', ')})`)
  ];
  const criteria = [
    parsed.types.length ? `type : ${parsed.types.join(', ')}` : null,
    parsed.selfGive ? 'give à lui-même' : null,
    players.length ? `joueur : ${players.join(', ')}` : null,
    freeTerms.length && !relaxed ? `mots : ${freeTerms.join(', ')}` : null,
    parsed.time.label ? `période : ${parsed.time.label}` : null
  ].filter(Boolean).join(' · ');

  if (!results.length) {
    container.addTextDisplayComponents(new TextDisplayBuilder().setContent(
      `${note ? `${note}\n` : ''}### Aucun log trouvé\n-# ${criteria || 'aucun critère'}\n\nEssaie avec moins de mots, ou un nom entre guillemets. Mentionne-moi sans rien pour voir des exemples.\n-# Réponds \`bad\` si tu sais dans quel salon chercher.`
    ));
    return container;
  }

  const header = parsed.singular
    ? '### Le plus récent'
    : `### ${results.length} log${results.length > 1 ? 's' : ''} trouvé${results.length > 1 ? 's' : ''}`;
  container.addTextDisplayComponents(new TextDisplayBuilder().setContent(
    `${note ? `${note}\n` : ''}${header}\n-# ${criteria}` +
    (relaxed ? `\n> Aucun log ne contient ${freeTerms.map(t => `« ${t} »`).join(' ni ')} : voici les plus proches, sans ce mot. Réponds \`bad\` si ce n'est pas ça.` : '')
  ));
  appendSeparatorComponent(container);

  const lines = results.map((entry, i) => {
    const ts = Math.floor(entry.created_at / 1000);
    const hint = entry.channel_name.includes('deconnexion') ? disconnectHint(entry) : null;
    const first = parsed.singular && i === 0;
    return `${first ? '**' : ''}<t:${ts}:f>${first ? '**' : ''} · <#${entry.channel_id}>\n` +
      `${snippet(entry)}${hint ? `\n> ${hint}` : ''}\n[Voir le log](${entry.url})`;
  });

  // Discord limite un bloc de texte : on coupe proprement
  let block = '';
  for (const line of lines) {
    if ((block + '\n\n' + line).length > 3300) break;
    block += (block ? '\n\n' : '') + line;
  }
  container.addTextDisplayComponents(new TextDisplayBuilder().setContent(
    `${block}\n\n-# Réponds \`good\` ou \`bad\` pour m'aider à m'améliorer.`
  ));
  return container;
}

async function saveAnswer(sent, message, question, parsed) {
  if (!sent?.id) return;
  await run(
    'INSERT OR REPLACE INTO log_answers (message_id, channel_id, asked_by, question, parsed, created_at) VALUES (?, ?, ?, ?, ?, ?)',
    [sent.id, message.channel.id, message.author.id, question, JSON.stringify(parsed), Date.now()]
  );
}

async function answer(message, question, extra = null, note = null) {
  const result = await runSearch(message.client, question, extra);
  const sent = await sendV2Container(message.channel, buildAnswer(result, note));
  if (!result.empty) await saveAnswer(sent, message, question, result.parsed);
  return sent;
}

// ── Apprentissage ─────────────────────────────────────────────
async function adjustScore(word, type, delta) {
  await run(
    `INSERT INTO log_learned (word, type, score, updated_at) VALUES (?, ?, ?, ?)
     ON CONFLICT(word, type) DO UPDATE SET score = score + excluded.score, updated_at = excluded.updated_at`,
    [word, type, delta, Date.now()]
  );
}

// Un mot n'est appris que s'il n'apparait dans aucun log : c'est un mot de vocabulaire, pas un nom de joueur
async function learnableWords(question, parsed) {
  const out = [];
  for (const word of words(question)) {
    if (STOPWORDS.has(word) || BUILTIN_WORDS.has(word) || word.length < 3 || /^\d+$/.test(word)) continue;
    if (parsed.ids.includes(word) || parsed.licenses.includes(word) || (parsed.playerNames || []).includes(word)) continue;
    const seen = await get('SELECT 1 AS x FROM log_entries WHERE search_text LIKE ? LIMIT 1', [`%${word}%`]);
    if (!seen) out.push(word);
  }
  return [...new Set(out)];
}

const pendingCorrections = new Map(); // `${channelId}:${userId}` -> { question, parsed, promptId, at }

async function findAnswerFor(message) {
  const refId = message.reference?.messageId;
  if (refId) return get('SELECT * FROM log_answers WHERE message_id = ?', [refId]);
  return get(
    'SELECT * FROM log_answers WHERE channel_id = ? AND asked_by = ? AND created_at >= ? ORDER BY created_at DESC LIMIT 1',
    [message.channel.id, message.author.id, Date.now() - FEEDBACK_WINDOW_MS]
  );
}

function plainReply(message, content) {
  return message.reply({ content, allowedMentions: { repliedUser: false, parse: [] } }).catch(() => null);
}

async function handleFeedback(message, verdict) {
  const row = await findAnswerFor(message);
  if (!row) return false;
  const parsed = JSON.parse(row.parsed);
  await run('UPDATE log_answers SET verdict = ?, verdict_by = ? WHERE message_id = ?', [verdict, message.author.id, row.message_id]);

  if (verdict === 'good') {
    // Renforce les mots appris utilises et retient les mots inconnus pour ces salons
    for (const [word, type] of parsed.learnedUsed || []) await adjustScore(word, type, 1);
    if (parsed.types.length) {
      for (const word of await learnableWords(row.question, parsed)) {
        for (const type of parsed.types) await adjustScore(word, type, 1);
      }
    }
    await message.react('✅').catch(() => null);
    return true;
  }

  // bad : les mots appris utilises perdent des points, puis on demande le bon salon
  for (const [word, type] of parsed.learnedUsed || []) await adjustScore(word, type, -2);
  const prompt = await plainReply(message,
    'Noté. Quel était le bon salon ? Réponds avec le salon (ex : `#revive_log` ou `deconnexion`), et des mots entre guillemets si besoin. Écris `annuler` pour laisser tomber.');
  pendingCorrections.set(`${message.channel.id}:${message.author.id}`, {
    question: row.question, parsed, promptId: prompt?.id || null, at: Date.now()
  });
  return true;
}

async function handleCorrection(message, pending) {
  pendingCorrections.delete(`${message.channel.id}:${message.author.id}`);
  if (/^(annuler|annule|cancel|non)$/i.test(message.content.trim())) {
    await message.react('✅').catch(() => null);
    return;
  }
  const guild = message.client.guilds.cache.get(config.staffGuildId);
  const channelNames = guild ? logChannelsOf(guild).map(c => c.name) : [];
  const fix = parseQuestion(message.content, channelNames);
  const types = [...new Set([...fix.types, ...channelNamesFromMentions(message.content, guild)])];
  // Un morceau de nom de salon (ex : « braquage_ltd ») : on garde le mot tel quel
  if (!types.length) {
    const word = words(message.content).map(w => w.replace(/^#/, '')).find(w => !STOPWORDS.has(w) && w.length >= 3);
    if (word && channelNames.some(name => normalize(name).includes(word))) types.push(word);
  }
  if (!types.length) {
    await plainReply(message, 'Je ne reconnais pas ce salon. Réponds `bad` à nouveau à ma réponse, puis mentionne le salon (ex : `#deconnexion`).');
    return;
  }
  const quoted = [...message.content.matchAll(/["«]\s*([^"»]+?)\s*["»]/g)].map(m => normalize(m[1]));

  // Les mots de la question renvoient maintenant vers ces salons
  const learnedWords = await learnableWords(pending.question, pending.parsed);
  for (const word of learnedWords) {
    for (const type of types) await adjustScore(word, type, 2);
  }
  const note = learnedWords.length
    ? `-# Appris : ${learnedWords.map(w => `« ${w} »`).join(', ')} = ${types.map(t => `#${t}`).join(', ')}`
    : '-# Correction appliquée.';
  await answer(message, pending.question, { types, terms: quoted }, note);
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

      if (message.author.bot || !message.guild) return;
      // Seulement une vraie mention « @bot » ecrite dans le message (pas le « Repondre » de Discord, qui mentionne aussi)
      const mentioned = new RegExp(`<@!?${client.user.id}>`).test(message.content) && !message.mentions.everyone;
      const content = message.content.replace(new RegExp(`<@!?${client.user.id}>`, 'g'), '').trim();
      const word = normalize(content).replace(/[^a-z]/g, '');
      const key = `${message.channel.id}:${message.author.id}`;
      const pending = pendingCorrections.get(key);
      const isFeedbackWord = word === 'good' || word === 'bad';

      // Rien a voir avec l'assistant : on sort vite
      if (!mentioned && !isFeedbackWord && !pending) return;
      if (!isStaffMember(message.member || message.author)) return;
      await initTables();

      // 2) Correction apres « bad »
      if (pending && !isFeedbackWord && !mentioned) {
        const inTime = Date.now() - pending.at <= CORRECTION_WINDOW_MS;
        const isReplyToPrompt = pending.promptId && message.reference?.messageId === pending.promptId;
        if (isReplyToPrompt || inTime) return handleCorrection(message, pending);
        pendingCorrections.delete(key);
        return;
      }

      // 3) « good » / « bad »
      if (isFeedbackWord) {
        await handleFeedback(message, word);
        return;
      }

      // 4) Question
      if (!mentioned) return;
      await message.channel.sendTyping().catch(() => null);
      await answer(message, content);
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
