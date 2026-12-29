import { REST, Routes } from 'discord.js';
import { ensureBetaAccess } from '../../services/betaService.js';
import { startTempBanScheduler } from '../../services/moderationService.js';
import { initializeVoiceState } from '../../services/voiceService.js';
import { consumeRestartPending } from '../../services/restartService.js';
import { startStatusMaintenance } from '../../services/statusService.js';
import { initializeGuildTagTracking } from '../../services/guildTagService.js';
import { updateMemberCountChannel } from '../../services/memberCountService.js';
import { loadTicketData, registerTicketListeners, initTicketSystem } from '../../services/ticketService.js';
import { warmOwnerCache } from '../../utils/owner.js';
import { syncReferents } from '../../services/referentService.js';
import dbService from '../../database/dbProxy.js';
import config from '../../config/config.js';
import * as logger from '../../utils/logger.js';

const RESTART_SUCCESS_MESSAGE = 'Bot redemarre avec succes.';

function isUnknownWebhookError(error) {
  return Number(error?.code ?? error?.rawError?.code) === 10015;
}

async function sendRestartSuccessInChannel(client, channelId) {
  if (!channelId) return false;

  const channel = client.channels.cache.get(channelId)
    || await client.channels.fetch(channelId).catch(() => null);
  if (!channel?.isTextBased()) return false;

  return channel.send({
    content: RESTART_SUCCESS_MESSAGE,
    allowedMentions: { parse: [] }
  }).then(() => true).catch(() => false);
}

export default {
  name: 'clientReady',
  once: true,
  async execute(client) {
    logger.setDiscordClient(client);
    console.log('\n  PARISLIFE RP - BOT EN LIGNE\n');
    startStatusMaintenance(client);

    try {
      await dbService.initDb();
    } catch (err) {
      logger.error('Base de donnees indisponible au demarrage:', err);
    }

    // Charger les donnees de tickets et enregistrer les listeners MP
    loadTicketData();
    registerTicketListeners(client);

    await client.guilds.fetch().catch(err => {
      logger.error('Impossible de recuperer les serveurs au demarrage:', err);
      return null;
    });
    await warmOwnerCache(client);
    await initTicketSystem(client);
    await syncReferents(client).catch(err => logger.error('[REFERENTS] Synchronisation impossible:', err));
    await updateMemberCountChannel(client).catch(err => {
      logger.error('Impossible d\'initialiser le compteur de membres:', err);
    });
    await initializeGuildTagTracking(client).catch(err => {
      logger.error('Impossible d\'initialiser le suivi des tags serveur:', err);
    });
    await initializeVoiceState(client).catch(err => {
      logger.error('Impossible de restaurer les salons vocaux temporaires:', err);
    });
    for (const guild of client.guilds.cache.values()) {
      await ensureBetaAccess(guild).catch(err => {
        logger.error(`Impossible de verifier l'acces beta sur le serveur ${guild.id}:`, err);
      });
    }

    startTempBanScheduler(client).catch(err => {
      logger.error('Impossible de demarrer le planificateur des bannissements temporaires:', err);
    });

    const pendingRestart = await consumeRestartPending().catch(() => null);
    if (pendingRestart?.mode === 'slash' && pendingRestart?.token) {
      await client.rest.patch(
        Routes.webhookMessage(pendingRestart.applicationId || client.user.id, pendingRestart.token, '@original'),
        { body: { content: RESTART_SUCCESS_MESSAGE } }
      ).catch(err => {
        if (isUnknownWebhookError(err)) {
          void sendRestartSuccessInChannel(client, pendingRestart.channelId);
          return;
        }
        logger.error('Impossible de mettre a jour la reponse de restart slash:', err);
      });
    } else if (pendingRestart?.channelId && pendingRestart?.messageId) {
      const channel = await client.channels.fetch(pendingRestart.channelId).catch(() => null);
      if (channel?.isTextBased()) {
        const message = await channel.messages.fetch(pendingRestart.messageId).catch(() => null);
        if (message) {
          await message.edit({ content: RESTART_SUCCESS_MESSAGE }).catch(err => {
            logger.error('Impossible de mettre a jour le message de restart:', err);
          });
        }
      }
    }

    const slashCommandsData = client.slashCommandsData || [];
    if (!config.token || slashCommandsData.length === 0) return;

    const rest = new REST({ version: '10' }).setToken(config.token);

    try {
      const targetGuildIds = [...new Set([
        ...client.guilds.cache.keys(),
        config.guildId,
        config.staffGuildId
      ].filter(Boolean))];

      for (const guildId of targetGuildIds) {
        await rest.put(Routes.applicationGuildCommands(client.user.id, guildId), {
          body: slashCommandsData
        });
      }

      await rest.put(Routes.applicationCommands(client.user.id), {
        body: []
      });
    } catch (err) {
      logger.error('Echec enregistrement des slash commands', err);
    }
  }
};
