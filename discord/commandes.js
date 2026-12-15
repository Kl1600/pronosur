// Commandes du bot, utilisables en « / » (commandes slash) et avec le préfixe « + » (+aide, +vip @membre…).
// Chaque commande est écrite une seule fois : ctx cache la différence entre les deux.
import { ButtonStyle, MessageFlags, PermissionFlagsBits as P, SlashCommandBuilder } from 'discord.js';
import { bouton, carte, section, V2 } from './messages.js';
import { appliquer, enAttente, version } from './migrations.js';
import { COULEURS, ROLES } from './plan.js';
import { etat } from './outils.js';
import { panneau } from './tickets.js';

export const PREFIXE = '+';

const role = (g, cle) => g.roles.cache.get(etat.roles?.[cle]) ?? g.roles.cache.find((r) => r.name === ROLES.find((x) => x.cle === cle)?.nom);
const salon = (g, cle) => g.channels.cache.get(etat.salons?.[cle]);

export const COMMANDES = [
  {
    nom: 'aide', description: 'Liste des commandes du bot',
    async faire(ctx) {
      const admin = ctx.membre.permissions.has(P.ManageGuild);
      const lignes = COMMANDES.filter((c) => admin || !c.admin)
        .map((c) => `**/${c.nom}** · \`${PREFIXE}${c.nom}${c.usage ? ` ${c.usage}` : ''}\`\n-# ${c.description}`);
      return ctx.repondre({ components: [carte(COULEURS.or, ['## 🤖 Commandes AvisFoot', '---', lignes.join('\n'),
        '---', `-# Chaque commande marche avec \`/\` ou avec le préfixe \`${PREFIXE}\`.`])], prive: true });
    },
  },
  {
    nom: 'ping', description: 'Vérifie que le bot répond',
    async faire(ctx) {
      return ctx.repondre({ components: [carte(COULEURS.vert, [`## 🏓 Pong !\nLatence : **${Math.round(ctx.client.ws.ping)} ms**`])], prive: true });
    },
  },
  {
    nom: 'notif', description: 'Choisir tes notifications (pronos, résultats)',
    async faire(ctx) {
      const a = (cle) => (ctx.membre.roles.cache.has(role(ctx.g, cle)?.id) ? '✅ activée' : '❌ coupée');
      return ctx.repondre({ prive: true, components: [carte(COULEURS.violet, [
        '## 🔔 Tes notifications', '---',
        section(`🔔 **Notif pronos** · ${a('notif_pronos')}`, bouton('role:notif_pronos', 'Activer / couper', ButtonStyle.Primary)),
        section(`📊 **Notif résultats** · ${a('notif_resultats')}`, bouton('role:notif_resultats', 'Activer / couper')),
      ])] });
    },
  },
  {
    nom: 'vip', description: 'Donner ou retirer le rôle VIP à un membre', admin: true, usage: '@membre',
    options: (b) => b.addUserOption((o) => o.setName('membre').setDescription('Le membre').setRequired(true)),
    async faire(ctx) {
      const cible = await ctx.membreOption('membre');
      if (!cible) return ctx.repondre({ texte: `Indique un membre : \`${PREFIXE}vip @membre\``, prive: true });
      const vip = role(ctx.g, 'vip');
      const avait = cible.roles.cache.has(vip.id);
      await (avait ? cible.roles.remove(vip, `Par ${ctx.membre.user.tag}`) : cible.roles.add(vip, `Par ${ctx.membre.user.tag}`));
      return ctx.repondre({ components: [carte(avait ? COULEURS.rouge : COULEURS.violet,
        [`## 💎 VIP\n${cible} ${avait ? "n'est plus VIP." : 'est maintenant VIP ✨'}`])], prive: true });
    },
  },
  {
    nom: 'annonce', description: 'Publier une annonce dans #annonces', admin: true, usage: 'Titre | texte',
    options: (b) => b
      .addStringOption((o) => o.setName('titre').setDescription("Titre de l'annonce").setRequired(true).setMaxLength(100))
      .addStringOption((o) => o.setName('texte').setDescription("Texte de l'annonce (\\n pour aller à la ligne)").setRequired(true).setMaxLength(3500))
      .addBooleanOption((o) => o.setName('mention').setDescription('Mentionner @everyone ?')),
    async faire(ctx) {
      let titre = ctx.option('titre');
      let corps = ctx.option('texte');
      if (ctx.prefixe) [titre, corps] = ctx.reste.split('|').map((x) => x?.trim());
      if (!titre || !corps) return ctx.repondre({ texte: `Format : \`${PREFIXE}annonce Titre | texte\``, prive: true });
      const s = salon(ctx.g, 'annonces');
      if (!s) return ctx.repondre({ texte: 'Salon #annonces introuvable (supprimé ou renommé ?).', prive: true });
      const mention = ctx.option('mention') === true;
      await s.send({ flags: V2, allowedMentions: { parse: mention ? ['everyone'] : [] }, components: [
        carte(COULEURS.or, [`## 📢 ${titre}`, corps.replaceAll('\\n', '\n'), '---', `-# Publié par ${ctx.membre.displayName}`]),
      ] });
      if (mention) await s.send({ content: '@everyone', allowedMentions: { parse: ['everyone'] } });
      return ctx.repondre({ texte: `✅ Annonce publiée dans ${s}.`, prive: true });
    },
  },
  {
    nom: 'ticket', description: 'Envoyer le panneau des tickets dans ce salon', admin: true,
    async faire(ctx) {
      await ctx.salon.send({ flags: V2, components: [panneau()], allowedMentions: { parse: [] } });
      return ctx.repondre({ texte: '✅ Panneau des tickets envoyé.', prive: true });
    },
  },
  {
    nom: 'update', description: 'Appliquer les mises à jour du serveur demandées (rien d\'autre n\'est touché)', admin: true,
    async faire(ctx) {
      const attente = enAttente();
      if (!attente.length) {
        return ctx.repondre({ prive: true, components: [carte(COULEURS.vert, ['## ✅ Serveur déjà à jour',
          `Aucune mise à jour en attente (version ${version()}).`])] });
      }
      await ctx.attendre();
      const faites = await appliquer(ctx.g);
      return ctx.repondre({ prive: true, components: [carte(COULEURS.vert, ['## ✅ Mise à jour appliquée', '---',
        faites.join('\n') || 'Rien à faire.', '---', '-# Seul ce qui est listé a été modifié.'])] });
    },
  },
];

export const slashJSON = () => COMMANDES.map((c) => {
  const b = new SlashCommandBuilder().setName(c.nom).setDescription(c.description).setContexts(0);
  if (c.admin) b.setDefaultMemberPermissions(P.ManageGuild);
  return (c.options ? c.options(b) : b).toJSON();
});

// ------------------------------------------------------------------ contexte commun / et +
const contenu = ({ texte: t, components, prive }, ephemere) => ({
  ...(components ? { components, flags: V2 | (ephemere && prive ? MessageFlags.Ephemeral : 0) }
    : { content: t, flags: ephemere && prive ? MessageFlags.Ephemeral : 0 }),
  allowedMentions: { parse: [] },
});

export function ctxSlash(inter) {
  return {
    client: inter.client, g: inter.guild, membre: inter.member, salon: inter.channel, prefixe: false, reste: '',
    option: (n) => inter.options.get(n)?.value ?? null,
    membreOption: async (n) => inter.options.getMember(n),
    attendre: () => inter.deferReply({ flags: MessageFlags.Ephemeral }),
    repondre: (r) => (inter.deferred || inter.replied
      ? inter.editReply(contenu({ ...r, prive: false }, false))
      : inter.reply(contenu(r, true))),
  };
}

export function ctxPrefixe(msg, reste) {
  return {
    client: msg.client, g: msg.guild, membre: msg.member, salon: msg.channel, prefixe: true, reste,
    option: () => null,
    membreOption: async () => msg.mentions.members.first() ?? null,
    attendre: () => msg.channel.sendTyping().catch(() => {}),
    repondre: (r) => msg.reply(contenu(r, false)),
  };
}
