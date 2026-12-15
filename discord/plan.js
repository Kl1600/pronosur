// Plan du serveur Discord AvisFoot : rôles, catégories, salons, accès et textes.
// Titres des messages : toujours « ## » (jamais « # »). ⚠️ pour attirer l'attention.
// Catégories : pas d'emoji, seulement la première lettre en majuscule.
import { PermissionFlagsBits as P, Colors } from 'discord.js';

export const NOM_SERVEUR = 'AvisFoot';

export const COULEURS = {
  or: 0xf5b301,
  vert: 0x22c55e,
  rouge: 0xef4444,
  bleu: 0x3b82f6,
  violet: 0x8b5cf6,
};

// du plus haut au plus bas
export const ROLES = [
  { cle: 'fondateur', nom: '👑 Fondateur', couleur: Colors.Gold, perms: [P.Administrator], separe: true },
  {
    cle: 'modo', nom: '🛡️ Modérateur', couleur: Colors.Blue, separe: true,
    perms: [P.ManageMessages, P.ModerateMembers, P.KickMembers, P.MuteMembers, P.MoveMembers, P.ViewAuditLog, P.ManageThreads],
  },
  { cle: 'vip', nom: '💎 VIP', couleur: Colors.Purple, perms: [], separe: true },
  { cle: 'notif_pronos', nom: '🔔 Notif pronos', couleur: 0, perms: [], mention: true },
  { cle: 'notif_resultats', nom: '📊 Notif résultats', couleur: 0, perms: [], mention: true },
];

// accès : lecture (membres lisent, staff/bot écrivent), ecriture, vocal, vip_lecture, vip_ecriture, staff
export const PLAN = [
  { nom: 'Bienvenue', acces: 'public', salons: [
    { cle: 'bienvenue', nom: '👋・bienvenue', acces: 'lecture', sujet: 'Bienvenue sur AvisFoot' },
    { cle: 'reglement', nom: '📜・règlement', acces: 'lecture', sujet: 'Les règles du serveur' },
    { cle: 'annonces', nom: '📢・annonces', acces: 'lecture', sujet: "Les nouveautés d'AvisFoot" },
    { cle: 'roles', nom: '🔔・choisir-ses-rôles', acces: 'lecture', sujet: 'Choisis tes notifications' },
    { cle: 'jeu', nom: '⚠️・jeu-responsable', acces: 'lecture', sujet: 'Parier comporte des risques : aide et contacts' },
  ] },
  { nom: 'Pronos', acces: 'public', salons: [
    { cle: 'pronos', nom: '🎯・pronos-du-jour', acces: 'lecture', sujet: 'Les pronos AvisFoot du jour' },
    { cle: 'audacieux', nom: '🔥・paris-audacieux', acces: 'lecture', sujet: 'Paris plus risqués, chacun avec un argument' },
    { cle: 'resultats', nom: '✅・résultats', acces: 'lecture', sujet: 'Résultats des pronos, à la fin de chaque match' },
    { cle: 'bilans', nom: '📊・bilans', acces: 'lecture', sujet: 'Bilans des soirées et des semaines' },
  ] },
  { nom: 'Vip', acces: 'vip_lecture', salons: [
    { cle: 'pronos_vip', nom: '💎・pronos-vip', acces: 'vip_lecture', sujet: 'Pronos réservés aux VIP' },
    { cle: 'discussion_vip', nom: '💬・discussion-vip', acces: 'vip_ecriture', sujet: 'Entre VIP' },
  ] },
  { nom: 'Communauté', acces: 'public', salons: [
    { cle: 'general', nom: '💬・discussion-générale', acces: 'ecriture', sujet: 'On parle foot' },
    { cle: 'avant_match', nom: '⚽・avant-match', acces: 'ecriture', sujet: 'Compos, absents, vos avis avant les matchs' },
    { cle: 'tickets', nom: '🧾・vos-tickets', acces: 'ecriture', sujet: 'Partagez vos tickets' },
    { cle: 'suggestions', nom: '💡・suggestions', acces: 'ecriture', sujet: 'Vos idées pour AvisFoot' },
    { cle: 'vocal_match', nom: '🔊 Match en direct', acces: 'vocal' },
    { cle: 'vocal_discussion', nom: '🔊 Discussion', acces: 'vocal' },
  ] },
  { cle: 'tickets', nom: 'Tickets', acces: 'staff', salons: [] },
  { nom: 'Staff', acces: 'staff', salons: [
    { cle: 'staff', nom: '🛡️・staff', acces: 'staff', sujet: 'Entre fondateurs et modos' },
    { cle: 'logs', nom: '🤖・logs-bot', acces: 'staff', sujet: 'Journal du bot' },
  ] },
];

// anciens noms -> nouveaux : le salon est renommé au lieu d'être recréé
export const ANCIENS_NOMS = {
  '🛟・jeu-responsable': '⚠️・jeu-responsable',
  // catégories : sans emoji, seulement la première lettre en majuscule (mise à jour 3)
  '📌 BIENVENUE': 'Bienvenue',
  '⚽ PRONOS': 'Pronos',
  '💎 VIP': 'Vip',
  '💬 COMMUNAUTÉ': 'Communauté',
  '🛠️ STAFF': 'Staff',
};

// salons par défaut d'un serveur neuf (supprimés seulement si le serveur n'a rien d'autre)
export const SALONS_PAR_DEFAUT = ['général', 'general', 'Général', 'General', 'Salons textuels', 'Salons vocaux', 'Text Channels', 'Voice Channels'];
