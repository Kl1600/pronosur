// Construction / remise en ordre du serveur : rôles, catégories, salons, permissions, messages fixes.
// Se relance sans rien casser : ce qui existe (même nom) est gardé et remis comme prévu, ce qui manque est créé.
import { ChannelType, PermissionFlagsBits as P } from 'discord.js';
import { ANCIENS_NOMS, NOM_SERVEUR, PLAN, ROLES, SALONS_PAR_DEFAUT } from './plan.js';
import { messagesFixes, V2 } from './messages.js';
import { etat, log, sauver } from './outils.js';

export function droits(acces, g, roles, moi) {
  const tous = g.roles.everyone.id;
  const bot = { id: moi.id, allow: [P.ViewChannel, P.SendMessages, P.EmbedLinks, P.AttachFiles, P.ManageMessages, P.ReadMessageHistory, P.Connect] };
  const modoLit = { id: roles.modo.id, allow: [P.ViewChannel, P.ReadMessageHistory] };
  switch (acces) {
    case 'public':
      return [{ id: tous, allow: [P.ViewChannel] }, bot];
    case 'lecture':
      return [{ id: tous, allow: [P.ViewChannel, P.ReadMessageHistory, P.AddReactions],
        deny: [P.SendMessages, P.CreatePublicThreads, P.CreatePrivateThreads, P.SendMessagesInThreads] }, bot];
    case 'ecriture':
      return [{ id: tous, allow: [P.ViewChannel, P.SendMessages, P.AttachFiles, P.EmbedLinks, P.AddReactions, P.ReadMessageHistory] }, bot];
    case 'vocal':
      return [{ id: tous, allow: [P.ViewChannel, P.Connect, P.Speak, P.Stream] }, bot];
    case 'vip_lecture':
    case 'vip_ecriture': {
      const ecrit = acces === 'vip_ecriture';
      return [
        { id: tous, deny: [P.ViewChannel] },
        { id: roles.vip.id, allow: [P.ViewChannel, P.ReadMessageHistory, P.AddReactions, ...(ecrit ? [P.SendMessages, P.AttachFiles] : [])],
          deny: ecrit ? [] : [P.SendMessages] },
        modoLit, bot,
      ];
    }
    case 'staff':
      return [{ id: tous, deny: [P.ViewChannel] }, { id: roles.modo.id, allow: [P.ViewChannel, P.SendMessages, P.ReadMessageHistory] }, bot];
    default:
      throw new Error(`accès inconnu : ${acces}`);
  }
}

export const trouver = (g, nom, types) => g.channels.cache.find((c) => c.name === nom && types.includes(c.type));

export async function construire(g) {
  log(`Construction du serveur « ${g.name} » (${g.id})`);
  await g.channels.fetch();
  await g.roles.fetch();
  const moi = await g.members.fetchMe();

  // 0) serveur neuf : on enlève seulement les salons créés par défaut par Discord
  if (!etat.construit && g.channels.cache.every((c) => SALONS_PAR_DEFAUT.includes(c.name))) {
    for (const c of [...g.channels.cache.values()]) {
      await c.delete('Serveur neuf : salons par défaut remplacés par ceux d\'AvisFoot');
    }
  }
  if (!etat.construit && g.name !== NOM_SERVEUR) await g.setName(NOM_SERVEUR).catch(() => {});
  await renommer(g);

  // 1) rôles, rangés sous le rôle du bot
  const roles = {};
  for (const r of ROLES) {
    let role = g.roles.cache.find((x) => x.name === r.nom);
    if (!role) {
      role = await g.roles.create({ name: r.nom, color: r.couleur, permissions: r.perms, hoist: !!r.separe,
        mentionable: !!r.mention, reason: 'Rôles AvisFoot' });
      log(`  rôle créé : ${r.nom}`);
    }
    roles[r.cle] = role;
  }
  const haut = moi.roles.highest.position;
  await g.roles.setPositions(ROLES.map((r, i) => ({ role: roles[r.cle].id, position: Math.max(1, haut - 1 - i) })))
    .catch((e) => log('  ordre des rôles non modifié :', e.message));
  try {
    const prop = await g.fetchOwner();
    if (!prop.roles.cache.has(roles.fondateur.id)) await prop.roles.add(roles.fondateur, 'Propriétaire du serveur');
  } catch (e) {
    log('  rôle Fondateur non donné au propriétaire :', e.message);
  }

  // 2) catégories et salons
  const salons = {};
  for (const [posCat, cat] of PLAN.entries()) {
    let categorie = trouver(g, cat.nom, [ChannelType.GuildCategory]);
    const ow = droits(cat.acces, g, roles, moi);
    if (!categorie) {
      categorie = await g.channels.create({ name: cat.nom, type: ChannelType.GuildCategory, permissionOverwrites: ow, position: posCat });
      log(`  catégorie créée : ${cat.nom}`);
    } else {
      await categorie.edit({ permissionOverwrites: ow, position: posCat });
    }
    if (cat.cle) (etat.categories ??= {})[cat.cle] = categorie.id;
    for (const [pos, s] of cat.salons.entries()) {
      const vocal = s.acces === 'vocal';
      const type = vocal ? ChannelType.GuildVoice : ChannelType.GuildText;
      const opts = { parent: categorie.id, permissionOverwrites: droits(s.acces, g, roles, moi), position: pos, ...(vocal ? {} : { topic: s.sujet }) };
      let c = trouver(g, s.nom, [type]);
      if (!c) {
        c = await g.channels.create({ name: s.nom, type, ...opts, reason: 'Salons AvisFoot' });
        log(`  salon créé : ${s.nom}`);
      } else {
        await c.edit(opts);
      }
      salons[s.cle] = c;
    }
  }

  await publierMessages(g, salons);

  etat.construit = true;
  etat.serveur = g.id;
  etat.salons = Object.fromEntries(Object.entries(salons).map(([k, v]) => [k, v.id]));
  etat.roles = Object.fromEntries(Object.entries(roles).map(([k, v]) => [k, v.id]));
  sauver();
  log('Serveur prêt ✅');
  await salons.logs?.send({ content: `✅ Serveur vérifié et mis à jour (${new Date().toLocaleString('fr-FR', { timeZone: 'Europe/Paris' })}).` }).catch(() => {});
  return { salons, roles };
}

/** Renomme les salons dont le nom a changé dans le plan (sans les recréer). */
export async function renommer(g, filtre = () => true) {
  const faits = [];
  for (const [ancien, nouveau] of Object.entries(ANCIENS_NOMS)) {
    const c = g.channels.cache.find((x) => x.name === ancien && filtre(x));
    if (c && !g.channels.cache.find((x) => x.name === nouveau)) {
      await c.setName(nouveau);
      faits.push(`${ancien} → ${nouveau}`);
      log(`  salon renommé : ${ancien} -> ${nouveau}`);
    }
  }
  return faits;
}

/** Salons du plan tels qu'ils existent sur le serveur (par id connu, sinon par nom). */
export async function salonsActuels(g) {
  await g.channels.fetch();
  const out = {};
  for (const cat of PLAN) for (const s of cat.salons) {
    const ids = [etat.salons?.[s.cle], etat.salons?.[s.nom]].filter(Boolean);
    out[s.cle] = ids.map((i) => g.channels.cache.get(i)).find(Boolean) ?? g.channels.cache.find((c) => c.name === s.nom);
  }
  etat.salons = Object.fromEntries(Object.entries(out).filter(([, v]) => v).map(([k, v]) => [k, v.id]));
  return out;
}

/** Publie ou met à jour les messages fixes (cartes Components V2) des salons. */
export async function publierMessages(g, salons) {
  etat.messages ??= {};
  // anciens messages du 1er bot (rangés par nom de salon) : on les reprend pour ne pas les dupliquer
  for (const cat of PLAN) for (const s of cat.salons) {
    for (const nom of [s.nom, ...Object.keys(ANCIENS_NOMS).filter((k) => ANCIENS_NOMS[k] === s.nom)]) {
      if (etat.messages[nom] && !etat.messages[s.cle]) etat.messages[s.cle] = etat.messages[nom];
      if (nom !== s.cle) delete etat.messages[nom];
    }
  }
  for (const [cle, conteneur] of Object.entries(messagesFixes(g, salons))) {
    const c = salons[cle];
    if (!c) { log(`  salon « ${cle} » introuvable (supprimé ?) : message non publié`); continue; }
    const contenu = { components: [conteneur], flags: V2, allowedMentions: { parse: [] } };
    let m = null;
    if (etat.messages[cle]) {
      m = await c.messages.fetch(String(etat.messages[cle])).catch(() => null);
      if (m && typeof m.edit !== 'function') m = null;
      if (m) {
        // un ancien message en texte simple ne peut pas devenir une carte : on le remplace
        const ok = await m.edit({ ...contenu, content: null }).then(() => true).catch(() => false);
        if (!ok) { await m.delete().catch(() => {}); m = null; }
      }
    }
    if (!m) {
      m = await c.send(contenu);
      log(`  message publié dans ${c.name}`);
    }
    etat.messages[cle] = m.id;
  }

  sauver();
}
