// Mises à jour du serveur Discord, appliquées seulement avec /update (ou +update), une seule fois chacune.
// Le bot ne touche jamais au serveur au démarrage : ce que vous changez à la main sur Discord est gardé.
// Pour une nouvelle demande : ajouter une entrée à la fin, avec le numéro suivant, qui ne modifie QUE
// ce qui a été demandé.
import { ChannelType } from 'discord.js';
import { construire, publierMessages, renommer, salonsActuels } from './construire.js';
import { etat, log, sauver } from './outils.js';
import { creerCategorieTickets } from './tickets.js';

export const MIGRATIONS = [
  {
    n: 1,
    titre: 'Construction du serveur (rôles, salons, permissions, messages)',
    // déjà faite si le 1er bot (version Python) a construit le serveur
    dejaFaite: () => !!etat.construit,
    async faire(g) { await construire(g); },
  },
  {
    n: 2,
    titre: 'Salon jeu responsable : ⚠️ au lieu de 🛟 · titres en ## · messages en cartes avec boutons',
    async faire(g) {
      const renommes = await renommer(g);
      await publierMessages(g, await salonsActuels(g));
      return renommes;
    },
  },
  {
    n: 3,
    titre: 'Catégories sans emoji, première lettre seulement en majuscule',
    async faire(g) {
      await g.channels.fetch();
      return renommer(g, (c) => c.type === ChannelType.GuildCategory);
    },
  },
  {
    n: 4,
    titre: 'Catégorie Tickets (pour /ticket)',
    async faire(g) {
      await creerCategorieTickets(g);
    },
  },
];

export const version = () => etat.version ?? (etat.construit ? 1 : 0);
export const enAttente = () => MIGRATIONS.filter((m) => m.n > version() && !m.dejaFaite?.());

/** Applique les mises à jour en attente, dans l'ordre. Renvoie la liste des titres appliqués. */
export async function appliquer(g) {
  const faites = [];
  for (const m of MIGRATIONS) {
    if (m.n <= version()) continue;
    if (m.dejaFaite?.()) { etat.version = m.n; sauver(); continue; }
    log(`Mise à jour ${m.n} : ${m.titre}`);
    await m.faire(g);
    etat.version = m.n;
    sauver();
    faites.push(`**${m.n}.** ${m.titre}`);
  }
  return faites;
}
