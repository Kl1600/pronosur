import config from '../../config/config.js';
import { handleMemberLeftMainGuild } from '../../services/ticketService.js';
import { removeGuildTagMember } from '../../services/guildTagService.js';
import { updateMemberCountChannel } from '../../services/memberCountService.js';
import * as logger from '../../utils/logger.js';

export default {
  name: 'guildMemberRemove',
  once: false,
  async execute(member) {
    void updateMemberCountChannel(member.client).catch(err => {
      logger.error('Impossible d\'actualiser le compteur apres le depart d\'un membre:', err);
    });

    await removeGuildTagMember(member).catch(err => {
      logger.error(`Impossible de supprimer l'etat du tag serveur de ${member.id}:`, err);
    });

    // Depart du serveur principal : ferme son ticket (ou le retire du ticket ou il avait ete ajoute)
    if (member.guild.id !== config.guildId) return;
    const result = await handleMemberLeftMainGuild(member.client, member.user).catch(err => {
      logger.error(`Impossible de traiter le ticket de ${member.id} apres son depart:`, err);
      return null;
    });
    if (result) logger.info(`[TICKET] ${member.user.tag} a quitte le serveur : ticket ${result}`);
  }
};
