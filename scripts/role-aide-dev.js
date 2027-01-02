// Regle une seule fois les permissions du role « Aide developpeur » sur le serveur staff.
// Lancer sur le VPS :  cd ~/parislife-bot && node scripts/role-aide-dev.js
// (le bot en ligne n'est pas arrete : ce script se connecte, applique, puis se deconnecte)
import 'dotenv/config';
import { Client, Events, GatewayIntentBits, PermissionFlagsBits, ChannelType } from 'discord.js';

const STAFF_GUILD_ID = process.env.STAFF_GUILD_ID || '1586998852534407211';
const ROLE_ID = process.argv[2] || '1588898223232262266';

// Permissions du role sur tout le serveur : parler, lire, vocal, commandes.
// Rien pour gerer le serveur, les roles, les salons, les messages des autres, ni sanctionner.
const ROLE_PERMISSIONS = [
  PermissionFlagsBits.ViewChannel,
  PermissionFlagsBits.SendMessages,
  PermissionFlagsBits.SendMessagesInThreads,
  PermissionFlagsBits.CreatePublicThreads,
  PermissionFlagsBits.ReadMessageHistory,
  PermissionFlagsBits.EmbedLinks,
  PermissionFlagsBits.AttachFiles,
  PermissionFlagsBits.AddReactions,
  PermissionFlagsBits.UseExternalEmojis,
  PermissionFlagsBits.UseApplicationCommands,
  PermissionFlagsBits.ChangeNickname,
  PermissionFlagsBits.Connect,
  PermissionFlagsBits.Speak,
  PermissionFlagsBits.Stream,
  PermissionFlagsBits.UseVAD
];

// Categories ouvertes au role (nom sans accent ni symbole, ex : « ❯ Développement » -> developpement)
const OPEN_CATEGORIES = ['general', 'developpement'];
const CHANNEL_ALLOW = {
  ViewChannel: true,
  SendMessages: true,
  ReadMessageHistory: true,
  EmbedLinks: true,
  AttachFiles: true,
  AddReactions: true,
  Connect: true,
  Speak: true
};

const clean = (name) => String(name || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
  .toLowerCase().replace(/[^a-z0-9]+/g, '');

const client = new Client({ intents: [GatewayIntentBits.Guilds] });

client.once(Events.ClientReady, async () => {
  try {
    const guild = await client.guilds.fetch(STAFF_GUILD_ID);
    await guild.roles.fetch();
    await guild.channels.fetch();
    const role = guild.roles.cache.get(ROLE_ID);
    if (!role) throw new Error(`Role ${ROLE_ID} introuvable sur le serveur staff.`);

    const me = await guild.members.fetchMe();
    if (me.roles.highest.comparePositionTo(role) <= 0) {
      throw new Error(`Le role du bot doit etre AU-DESSUS de « ${role.name} » dans Parametres du serveur > Roles.`);
    }

    await role.setPermissions(ROLE_PERMISSIONS, 'Permissions du role Aide developpeur');
    console.log(`Role « ${role.name} » : permissions appliquees (sans administrateur).`);

    for (const category of guild.channels.cache.filter(c => c.type === ChannelType.GuildCategory).values()) {
      if (!OPEN_CATEGORIES.includes(clean(category.name))) continue;
      await category.permissionOverwrites.edit(role, CHANNEL_ALLOW, { reason: 'Acces Aide developpeur' });
      let count = 0;
      for (const child of guild.channels.cache.filter(c => c.parentId === category.id).values()) {
        await child.permissionOverwrites.edit(role, CHANNEL_ALLOW, { reason: 'Acces Aide developpeur' }).catch(() => null);
        count++;
      }
      console.log(`Acces donne : ${category.name} (${count} salons)`);
    }
    console.log('Termine.');
  } catch (err) {
    console.error('Erreur :', err.message);
    process.exitCode = 1;
  } finally {
    client.destroy();
  }
});

client.login(process.env.DISCORD_TOKEN);
