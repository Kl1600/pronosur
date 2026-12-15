// Tickets : /ticket envoie le panneau ; le bouton « Ouvrir un ticket » crée un salon privé dans la
// catégorie Tickets (le membre + le staff) ; « Fermer » supprime le salon après confirmation.
import { ButtonStyle, ChannelType, MessageFlags, PermissionFlagsBits as P } from 'discord.js';
import { droits, trouver } from './construire.js';
import { bouton, carte, section, V2 } from './messages.js';
import { COULEURS, ROLES } from './plan.js';
import { etat, log, sauver } from './outils.js';

const roleModo = (g) => g.roles.cache.get(etat.roles?.modo) ?? g.roles.cache.find((r) => r.name === ROLES.find((x) => x.cle === 'modo').nom);

export async function creerCategorieTickets(g) {
  await g.channels.fetch();
  await g.roles.fetch();
  const moi = await g.members.fetchMe();
  let cat = g.channels.cache.get(etat.categories?.tickets) ?? trouver(g, 'Tickets', [ChannelType.GuildCategory]);
  if (!cat) {
    cat = await g.channels.create({ name: 'Tickets', type: ChannelType.GuildCategory,
      permissionOverwrites: droits('staff', g, { modo: roleModo(g) }, moi), reason: 'Tickets AvisFoot' });
    log('  catégorie créée : Tickets');
  }
  (etat.categories ??= {}).tickets = cat.id;
  sauver();
  return cat;
}

export const panneau = () => carte(COULEURS.bleu, [
  '## 🎫 Besoin d\'aide ?',
  'Une question, un problème, une demande pour le staff ? Ouvre un ticket : un salon privé entre toi et l\'équipe AvisFoot.',
  '---',
  section('Un seul ticket ouvert à la fois par membre.', bouton('ticket:ouvrir', 'Ouvrir un ticket', ButtonStyle.Primary, '🎫')),
]);

const nomSalon = (u) => `ticket-${u.username}`.toLowerCase().replace(/[^a-z0-9-]/g, '').slice(0, 90) || `ticket-${u.id}`;

export async function ouvrir(inter) {
  const g = inter.guild;
  await inter.deferReply({ flags: MessageFlags.Ephemeral });
  await g.channels.fetch();
  const cat = g.channels.cache.get(etat.categories?.tickets) ?? trouver(g, 'Tickets', [ChannelType.GuildCategory]);
  if (!cat) return inter.editReply({ content: '⚠️ La catégorie Tickets n\'existe pas : un admin doit faire /update.' });
  const deja = g.channels.cache.find((c) => c.parentId === cat.id && c.topic?.includes(`membre:${inter.user.id}`));
  if (deja) return inter.editReply({ content: `Tu as déjà un ticket ouvert : ${deja}` });
  const modo = roleModo(g);
  const moi = await g.members.fetchMe();
  const salon = await g.channels.create({
    name: nomSalon(inter.user), type: ChannelType.GuildText, parent: cat.id,
    topic: `Ticket de ${inter.user.tag} · membre:${inter.user.id}`,
    permissionOverwrites: [
      { id: g.roles.everyone.id, deny: [P.ViewChannel] },
      { id: inter.user.id, allow: [P.ViewChannel, P.SendMessages, P.AttachFiles, P.EmbedLinks, P.ReadMessageHistory] },
      ...(modo ? [{ id: modo.id, allow: [P.ViewChannel, P.SendMessages, P.AttachFiles, P.ReadMessageHistory, P.ManageMessages] }] : []),
      { id: moi.id, allow: [P.ViewChannel, P.SendMessages, P.ManageChannels, P.ReadMessageHistory] },
    ],
    reason: `Ticket ouvert par ${inter.user.tag}`,
  });
  await salon.send({
    flags: V2, allowedMentions: { users: [inter.user.id] },
    components: [carte(COULEURS.bleu, [
      `## 🎫 Ticket de ${inter.user.displayName}`,
      `Salut ${inter.user} ! Explique ta demande ici, un membre du staff va te répondre.`,
      '---',
      section('Quand c\'est réglé, ferme le ticket.', bouton('ticket:fermer', 'Fermer le ticket', ButtonStyle.Danger, '🔒')),
    ])],
  });
  log(`Ticket ouvert : ${salon.name}`);
  return inter.editReply({ content: `✅ Ton ticket est ouvert : ${salon}` });
}

export async function fermer(inter, confirme) {
  const c = inter.channel;
  const auteur = c.topic?.match(/membre:(\d+)/)?.[1];
  const staff = inter.member.permissions.has(P.ManageMessages);
  if (!auteur || (inter.user.id !== auteur && !staff)) {
    return inter.reply({ content: 'Seul l\'auteur du ticket ou le staff peut le fermer.', flags: MessageFlags.Ephemeral });
  }
  if (!confirme) {
    return inter.reply({ flags: V2 | MessageFlags.Ephemeral, components: [carte(COULEURS.rouge, [
      '## 🔒 Fermer le ticket ?', 'Le salon sera supprimé avec tous ses messages.',
      [bouton('ticket:fermer_ok', 'Oui, fermer', ButtonStyle.Danger)],
    ])] });
  }
  await inter.reply({ content: '🔒 Ticket fermé, le salon va être supprimé dans 5 secondes.' });
  log(`Ticket fermé : ${c.name} (par ${inter.user.tag})`);
  setTimeout(() => c.delete(`Ticket fermé par ${inter.user.tag}`).catch((e) => log('Suppression du ticket impossible :', e.message)), 5000);
}
