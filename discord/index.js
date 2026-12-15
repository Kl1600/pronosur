// Bot Discord AvisFoot (discord.js 14, Components V2).
// Au démarrage, il ne modifie PAS le serveur : les mises à jour se font avec /update (ou +update).
import { Client, Events, GatewayIntentBits, MessageFlags, Partials } from 'discord.js';
import { COMMANDES, ctxPrefixe, ctxSlash, PREFIXE, slashJSON } from './commandes.js';
import { enAttente } from './migrations.js';
import { fermer, ouvrir } from './tickets.js';
import { ROLES } from './plan.js';
import { etat, lireToken, log } from './outils.js';

const TOKEN = lireToken();
if (!TOKEN) { log('token_discord.txt manquant'); process.exit(1); }

function nouveauClient(lireMessages) {
  const intents = [GatewayIntentBits.Guilds, GatewayIntentBits.GuildMessages];
  if (lireMessages) intents.push(GatewayIntentBits.MessageContent); // nécessaire pour les commandes « + »
  const client = new Client({ intents, partials: [Partials.GuildMember] });

  client.once(Events.ClientReady, async (c) => {
    log(`Connecté : ${c.user.tag} — serveurs : ${c.guilds.cache.map((g) => g.name).join(', ') || 'aucun'}`);
    if (!lireMessages) log('⚠️ Commandes « + » désactivées : active « Message Content Intent » dans le Developer Portal (Bot).');
    for (const g of c.guilds.cache.values()) {
      await g.commands.set(slashJSON()).then(() => log(`  commandes / installées sur ${g.name}`))
        .catch((e) => log(`  commandes / non installées sur ${g.name} :`, e.message));
    }
    const n = enAttente().length;
    log(n ? `${n} mise(s) à jour en attente : tape /update sur Discord pour l'appliquer.` : 'Serveur à jour (rien en attente).');
  });

  client.on(Events.GuildCreate, (g) => g.commands.set(slashJSON()).catch(() => {}));

  client.on(Events.InteractionCreate, async (inter) => {
    try {
      if (inter.isChatInputCommand()) {
        const cmd = COMMANDES.find((x) => x.nom === inter.commandName);
        if (cmd) await cmd.faire(ctxSlash(inter));
      } else if (inter.isButton() && inter.customId === 'ticket:ouvrir') {
        await ouvrir(inter);
      } else if (inter.isButton() && inter.customId.startsWith('ticket:fermer')) {
        await fermer(inter, inter.customId === 'ticket:fermer_ok');
      } else if (inter.isButton() && inter.customId.startsWith('role:')) {
        const cle = inter.customId.slice(5);
        const role = inter.guild.roles.cache.get(etat.roles?.[cle]) ?? inter.guild.roles.cache.find((r) => r.name === ROLES.find((x) => x.cle === cle)?.nom);
        if (!role) return inter.reply({ content: 'Rôle introuvable, préviens le staff.', flags: MessageFlags.Ephemeral });
        const a = inter.member.roles.cache.has(role.id);
        await (a ? inter.member.roles.remove(role, 'Choix du membre') : inter.member.roles.add(role, 'Choix du membre'));
        await inter.reply({ content: a ? `Rôle ${role.name} retiré.` : `Rôle ${role.name} ajouté ✅`, flags: MessageFlags.Ephemeral });
      }
    } catch (e) {
      log('Erreur interaction :', e);
      // le détail de l'erreur est montré (en privé) pour pouvoir le corriger
      const r = { content: `⚠️ Une erreur est survenue : \`${String(e?.message || e).slice(0, 300)}\``, flags: MessageFlags.Ephemeral };
      (inter.deferred || inter.replied ? inter.editReply({ content: r.content }) : inter.reply(r)).catch(() => {});
    }
  });

  client.on(Events.MessageCreate, async (msg) => {
    if (msg.author.bot || !msg.guild || !msg.content.startsWith(PREFIXE)) return;
    const [nom, ...reste] = msg.content.slice(PREFIXE.length).trim().split(/\s+/);
    const cmd = COMMANDES.find((x) => x.nom === nom?.toLowerCase());
    if (!cmd) return;
    if (cmd.admin && !msg.member.permissions.has('ManageGuild')) return msg.reply('Commande réservée au staff.').catch(() => {});
    try {
      await cmd.faire(ctxPrefixe(msg, msg.content.slice(PREFIXE.length + nom.length).trim()));
    } catch (e) {
      log('Erreur commande + :', e);
      msg.reply(`⚠️ Une erreur est survenue : \`${String(e?.message || e).slice(0, 300)}\``).catch(() => {});
    }
  });
  return client;
}

// on essaie avec la lecture des messages (commandes « + ») ; si Discord la refuse, on repart sans
try {
  await nouveauClient(true).login(TOKEN);
} catch (e) {
  if (String(e?.message || e).includes('disallowed intents') || e?.code === 4014) {
    log('Message Content Intent refusé par Discord : démarrage sans les commandes « + ».');
    await nouveauClient(false).login(TOKEN);
  } else {
    log('Connexion impossible :', e?.message || e);
    process.exit(1);
  }
}
