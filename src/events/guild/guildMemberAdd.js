import config from '../../config/config.js';
import * as logger from '../../utils/logger.js';
import { ensureBetaAccess } from '../../services/betaService.js';
import { syncGuildTagMember } from '../../services/guildTagService.js';
import { updateMemberCountChannel } from '../../services/memberCountService.js';

export default {
  name: 'guildMemberAdd',
  once: false,
  async execute(member, client) {
    void updateMemberCountChannel(client).catch(err => {
      logger.error('Impossible d’actualiser le compteur après l’arrivée d’un membre:', err);
    });

    const autoroleId = config.roles.autorole;
    if (autoroleId) {
      const role = member.guild.roles.cache.get(autoroleId) || await member.guild.roles.fetch(autoroleId).catch(() => null);
      if (role) {
        await member.roles.add(role).catch(err => logger.error(`Failed to assign autorole ${autoroleId} to ${member.user.tag}:`, err));
      }
    }

    await ensureBetaAccess(member.guild).catch(() => null);
    await syncGuildTagMember(member, member.user).catch(err => {
      logger.error(`Impossible de vérifier le tag serveur de ${member.id}:`, err);
    });
  }
};
