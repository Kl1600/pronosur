// Messages du bot en Components V2 : des « cartes » (containers) avec texte, séparateurs et boutons à l'intérieur.
import {
  ActionRowBuilder, ButtonBuilder, ButtonStyle, ContainerBuilder, MessageFlags, SectionBuilder,
  SeparatorBuilder, SeparatorSpacingSize, TextDisplayBuilder,
} from 'discord.js';
import { COULEURS } from './plan.js';

export const V2 = MessageFlags.IsComponentsV2;

export const texte = (t) => new TextDisplayBuilder().setContent(t);
export const separateur = (grand = false) =>
  new SeparatorBuilder().setDivider(true).setSpacing(grand ? SeparatorSpacingSize.Large : SeparatorSpacingSize.Small);

/** Section : texte à gauche, bouton à droite (dans la carte). */
export const section = (t, bouton) => new SectionBuilder().addTextDisplayComponents(texte(t)).setButtonAccessory(bouton);

export const boutonLien = (label, url, emoji) => {
  const b = new ButtonBuilder().setStyle(ButtonStyle.Link).setLabel(label).setURL(url);
  return emoji ? b.setEmoji(emoji) : b;
};
export const bouton = (id, label, style = ButtonStyle.Secondary, emoji) => {
  const b = new ButtonBuilder().setCustomId(id).setLabel(label).setStyle(style);
  return emoji ? b.setEmoji(emoji) : b;
};

/** Carte : morceaux = textes (string), sections, séparateurs ('---'), rangées de boutons (Array de boutons). */
export function carte(couleur, morceaux) {
  const c = new ContainerBuilder().setAccentColor(couleur);
  for (const m of morceaux) {
    if (m === '---') c.addSeparatorComponents(separateur());
    else if (m === '===') c.addSeparatorComponents(separateur(true));
    else if (typeof m === 'string') c.addTextDisplayComponents(texte(m));
    else if (m instanceof SectionBuilder) c.addSectionComponents(m);
    else if (Array.isArray(m)) c.addActionRowComponents(new ActionRowBuilder().addComponents(...m));
  }
  return c;
}

export const lienSalon = (g, salon) => `https://discord.com/channels/${g.id}${salon ? `/${salon.id}` : ''}`;

// ------------------------------------------------------------------ messages fixes des salons
export function messagesFixes(g, s) {
  return {
    bienvenue: carte(COULEURS.or, [
      '## ⚽ Bienvenue sur AvisFoot !',
      'Ici, on partage nos **analyses et pronos foot** : les pronos du jour, des paris plus audacieux avec leurs arguments, et les résultats à la fin de chaque match.',
      '---',
      section('📜 **Le règlement**\nÀ lire avant de participer.', boutonLien('Lire', lienSalon(g, s.reglement))),
      section('🔔 **Tes notifications**\nSois prévenu des pronos et des résultats.', boutonLien('Choisir', lienSalon(g, s.roles))),
      section('🎯 **Les pronos du jour**\nNos analyses, match par match.', boutonLien('Voir', lienSalon(g, s.pronos))),
      '---',
      "-# ⚠️ Aucun pari n'est sûr. Ne mise jamais plus que ce que tu peux te permettre de perdre. Serveur réservé aux 18 ans et plus.",
    ]),
    reglement: carte(COULEURS.bleu, [
      "## 📜 Règlement d'AvisFoot",
      '**1.** Respect de tout le monde : pas d\'insultes, de racisme, de harcèlement.\n'
      + '**2.** Pas de spam ni de pub (autres serveurs, liens d\'affiliation, codes promo) sans accord du staff.\n'
      + '**3.** Pas de vente ou d\'achat de pronos, pas de « pronos garantis » : ça n\'existe pas.\n'
      + '**4.** Restez dans le thème de chaque salon.\n'
      + '**5.** Serveur réservé aux **18 ans et plus**. Les jeux d\'argent sont interdits aux mineurs.\n'
      + '**6.** Nos pronos sont des **avis**, pas des certitudes : chacun est responsable de ses mises.',
      '---',
      '-# Le staff peut supprimer un message ou exclure un membre qui ne respecte pas ces règles.',
    ]),
    annonces: carte(COULEURS.or, ['## 📢 Annonces', "Les nouveautés d'AvisFoot seront publiées ici."]),
    roles: carte(COULEURS.violet, [
      '## 🔔 Tes notifications',
      'Appuie sur un bouton pour recevoir une mention, et appuie à nouveau pour l\'enlever.',
      '---',
      section('🔔 **Notif pronos**\nQuand les pronos du jour sont publiés.',
        bouton('role:notif_pronos', 'Activer / couper', ButtonStyle.Primary)),
      section('📊 **Notif résultats**\nQuand les résultats tombent.',
        bouton('role:notif_resultats', 'Activer / couper', ButtonStyle.Secondary)),
    ]),
    jeu: carte(COULEURS.rouge, [
      '## ⚠️ Jouer reste un jeu',
      "• Aucun pari n'est sûr : même un prono à 80 % perd 1 fois sur 5.\n"
      + '• Fixe-toi un budget et ne le dépasse pas. Ne cherche jamais à « te refaire » après une perte.\n'
      + "• Ne mise pas l'argent du loyer, des courses ou des factures.",
      '---',
      section('Si le jeu devient un problème pour toi ou un proche : **Joueurs Info Service**, **09 74 75 13 13** '
        + '(anonyme, non surtaxé, 7 j/7 de 8 h à 2 h).',
      boutonLien('Joueurs Info Service', 'https://www.joueurs-info-service.fr')),
      section("Tu peux aussi demander ton interdiction de jeux auprès de l'ANJ.",
        boutonLien('ANJ', 'https://anj.fr')),
    ]),
  };
}
