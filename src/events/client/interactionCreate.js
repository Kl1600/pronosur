import { isCommandDisabledIn } from '../../utils/commandScope.js';
import { handleComponentInteraction } from '../../handlers/componentHandler.js';
import { handleTicketCategorySelect, handleTicketRemoveSelect, handleTicketAddModal, handleReplyEditModal } from '../../services/ticketService.js';
import { handleStaffApplySelectMenu, handleStaffApplyModalSubmit } from '../../services/recruitmentService.js';
import { handleStreamerLiveModalSubmit } from '../../services/streamerService.js';
import { logCommand } from '../../services/logService.js';
import { MessageFlags } from 'discord.js';
import * as logger from '../../utils/logger.js';
import { handleBanListSearchModal } from '../../commands/admin/banlist.js';
import { handleBanUserModalSubmit } from '../../commands/admin/banUser.js';
import { handleKickUserModalSubmit } from '../../commands/admin/kickUser.js';
import { handleMuteUserModalSubmit } from '../../commands/admin/muteUser.js';
import { handleDmUserModalSubmit } from '../../commands/admin/dmUser.js';
import { handleVoiceUserSelect, handleVoiceModalSubmit } from '../../services/voiceService.js';
import { handleRolePanelModalSubmit } from '../../services/rolePanelService.js';
import { handlePatchNoteModalSubmit } from '../../commands/admin/patchnote.js';

const SLASH_MODAL_COMMANDS = new Set(['patchnote']);
const SLASH_EPHEMERAL_COMMANDS = new Set(['help', 'restart', 'sync', 'setup', 'clear', 'categorie', 'r', 'ano', 'anonyme', 'ping']);
const BUTTON_MODAL_PREFIXES = [
  'staffapply_open',
  'staffapply_start',
  'staffapply_continue_',
  'streamer_go_live',
  'rolepanel_choose_',
  'voice_limit_',
  'ticket_close',
  'ticket_add',
  'ticket_reply_edit:'
];
const AUTO_ACK_DELAY_MS = 1200;

function getInteractionCommand(client, interaction) {
  const typeKey = interaction.isUserContextMenuCommand()
    ? 'user'
    : interaction.isMessageContextMenuCommand()
      ? 'message'
      : 'chat';

  if (isCommandDisabledIn(interaction.commandName, interaction.guildId)) return null;
  return client.applicationCommands?.get(`${typeKey}:${interaction.commandName}`)
    || client.commands?.get(interaction.commandName)
    || null;
}

async function replyInteractionFailure(interaction, lang, error) {
  const errMsg = 'Une erreur est survenue.';
  if (interaction.replied || interaction.deferred) {
    await interaction.followUp({ content: errMsg, flags: MessageFlags.Ephemeral }).catch(() => null);
    return;
  }
  await interaction.reply({ content: errMsg, flags: MessageFlags.Ephemeral }).catch(() => null);
}

function patchReplyCompat(interaction) {
  if (interaction.__plReplyCompatPatched) return;

  const originalReply = typeof interaction.reply === 'function' ? interaction.reply.bind(interaction) : null;
  if (!originalReply) return;

  Object.defineProperty(interaction, '__plReplyCompatPatched', {
    value: true, enumerable: false, configurable: true
  });

  interaction.reply = async (options = {}) => {
    if (interaction.deferred || interaction.replied) {
      const wantsEphemeral = Boolean(
        options?.ephemeral ||
        (typeof options?.flags === 'number' && (options.flags & MessageFlags.Ephemeral))
      );
      if ((interaction.__plAckMode === 'update' || wantsEphemeral) && typeof interaction.followUp === 'function') {
        return interaction.followUp(options);
      }
      return interaction.editReply(options);
    }
    return originalReply(options);
  };

  if (typeof interaction.deferReply === 'function') {
    const originalDeferReply = interaction.deferReply.bind(interaction);
    interaction.deferReply = async (options = {}) => {
      interaction.__plAckMode = 'reply';
      return originalDeferReply(options);
    };
  }

  if (typeof interaction.deferUpdate === 'function') {
    const originalDeferUpdate = interaction.deferUpdate.bind(interaction);
    interaction.deferUpdate = async (...args) => {
      interaction.__plAckMode = 'update';
      return originalDeferUpdate(...args);
    };
  }

  if (typeof interaction.showModal === 'function') {
    const originalShowModal = interaction.showModal.bind(interaction);
    interaction.showModal = async (...args) => {
      interaction.__plAckMode = 'modal';
      return originalShowModal(...args);
    };
  }
}

function scheduleAutoAck(interaction) {
  const isSlash = interaction.isChatInputCommand();
  const isButton = interaction.isButton();
  const isSelect = interaction.isAnySelectMenu();

  if (!isSlash && !isButton && !isSelect) return () => {};
  if (isSlash && SLASH_MODAL_COMMANDS.has(interaction.commandName)) return () => {};
  if (isButton && BUTTON_MODAL_PREFIXES.some(prefix => interaction.customId.startsWith(prefix))) return () => {};

  const timeout = setTimeout(async () => {
    if (interaction.deferred || interaction.replied) return;
    try {
      if (isSlash) {
        const deferOptions = SLASH_EPHEMERAL_COMMANDS.has(interaction.commandName)
          ? { flags: MessageFlags.Ephemeral } : {};
        interaction.__plAckMode = 'reply';
        await interaction.deferReply(deferOptions);
      } else if (isButton || isSelect) {
        interaction.__plAckMode = 'update';
        await interaction.deferUpdate();
      }
    } catch (err) {
      logger.debug?.(`Auto-ack impossible pour ${interaction.customId || interaction.commandName}: ${err?.message || err}`);
    }
  }, AUTO_ACK_DELAY_MS);

  return () => clearTimeout(timeout);
}

export default {
  name: 'interactionCreate',
  once: false,
  async execute(interaction, client) {
    // Autocompletion (ex : /add joueur)
    if (interaction.isAutocomplete()) {
      const command = getInteractionCommand(client, interaction);
      if (typeof command?.autocomplete === 'function') {
        await command.autocomplete(interaction).catch(err => logger.error(`Erreur autocompletion /${interaction.commandName}:`, err));
      }
      return;
    }

    patchReplyCompat(interaction);
    const cancelAutoAck = scheduleAutoAck(interaction);

    // Slash Commands
    if (interaction.isChatInputCommand()) {
      try {
        if (isCommandDisabledIn(interaction.commandName, interaction.guildId)) {
          await interaction.reply({ content: 'Cette commande est désactivée sur ce serveur.', flags: MessageFlags.Ephemeral }).catch(() => null);
          return;
        }
        const command = getInteractionCommand(client, interaction);
        if (!command) return;

        logger.debug(`Slash: /${interaction.commandName} par ${interaction.user.tag}`);
        await command.executeSlash(interaction, 'fr');

        const optionsText = interaction.options.data
          .map(option => `${option.name}=${option.value ?? ''}`)
          .join(' | ') || 'aucune option';

        await logCommand(client, {
          title: 'Commande slash',
          description: `\`/${interaction.commandName}\` dans <#${interaction.channelId}>`,
          fields: [
            { name: 'Utilisateur', value: `<@${interaction.user.id}>`, inline: true },
            { name: 'Salon', value: `<#${interaction.channelId}>`, inline: true },
            { name: 'Options', value: optionsText.slice(0, 1024), inline: false }
          ]
        }).catch(() => null);
      } catch (err) {
        logger.error(`Erreur /${interaction.commandName}:`, err);
        await replyInteractionFailure(interaction, 'fr', err);
      }
      cancelAutoAck();
      return;
    }

    // Context Menu (message)
    if (interaction.isMessageContextMenuCommand()) {
      const command = getInteractionCommand(client, interaction);
      if (!command) return;
      try {
        if (typeof command.executeContextMenu === 'function') {
          await command.executeContextMenu(interaction, 'fr');
        } else if (typeof command.executeSlash === 'function') {
          await command.executeSlash(interaction, 'fr');
        }
      } catch (err) {
        logger.error(`Erreur menu message ${interaction.commandName}:`, err);
        await replyInteractionFailure(interaction, 'fr', err);
      }
      cancelAutoAck();
      return;
    }

    // Context Menu (user)
    if (interaction.isUserContextMenuCommand()) {
      const command = getInteractionCommand(client, interaction);
      if (!command) return;
      try {
        if (typeof command.executeUserContextMenu === 'function') {
          await command.executeUserContextMenu(interaction, 'fr');
        }
      } catch (err) {
        logger.error(`Erreur menu user ${interaction.commandName}:`, err);
        await replyInteractionFailure(interaction, 'fr', err);
      }
      cancelAutoAck();
      return;
    }

    // Buttons
    if (interaction.isButton()) {
      logger.debug(`Bouton: ${interaction.customId} par ${interaction.user.tag}`);
      try {
        await handleComponentInteraction(interaction);
      } catch (err) {
        logger.error(`Erreur bouton ${interaction.customId}:`, err);
        await replyInteractionFailure(interaction, 'fr', err);
      }
      cancelAutoAck();
      return;
    }

    // Select Menus
    if (interaction.isAnySelectMenu()) {
      logger.debug(`Select: ${interaction.customId} par ${interaction.user.tag}`);
      try {
        if (interaction.customId.startsWith('staffapply_select_')) {
          await handleStaffApplySelectMenu(interaction);
        } else if (interaction.customId === 'ticket_category_select') {
          await handleTicketCategorySelect(interaction);
        } else if (interaction.customId === 'ticket_remove_select') {
          await handleTicketRemoveSelect(interaction);
        } else if (interaction.customId.startsWith('voice_')) {
          await handleVoiceUserSelect(interaction);
        }
      } catch (err) {
        logger.error(`Erreur select ${interaction.customId}:`, err);
        await replyInteractionFailure(interaction, 'fr', err);
      }
      cancelAutoAck();
      return;
    }

    // Modals
    if (interaction.isModalSubmit()) {
      logger.debug(`Modal: ${interaction.customId} par ${interaction.user.tag}`);
      try {
        if (interaction.customId.startsWith('ticket_reply_edit_modal:')) {
          await handleReplyEditModal(interaction);
        } else if (interaction.customId === 'ticket_add_modal') {
          await handleTicketAddModal(interaction);
        } else if (interaction.customId.startsWith('voice_limit_modal_')) {
          await handleVoiceModalSubmit(interaction);
        } else if (interaction.customId.startsWith('rolepanel_modal_')) {
          await handleRolePanelModalSubmit(interaction);
        } else if (interaction.customId.startsWith('patchnote_modal')) {
          await handlePatchNoteModalSubmit(interaction);
        } else if (interaction.customId.startsWith('staffapply_modal_')) {
          await handleStaffApplyModalSubmit(interaction);
        } else if (interaction.customId.startsWith('banlist_search_modal_')) {
          await handleBanListSearchModal(interaction);
        } else if (interaction.customId === 'streamer_live_modal') {
          await handleStreamerLiveModalSubmit(interaction);
        } else if (interaction.customId.startsWith('userctx_ban_reason_')) {
          await handleBanUserModalSubmit(interaction);
        } else if (interaction.customId.startsWith('userctx_kick_reason_')) {
          await handleKickUserModalSubmit(interaction);
        } else if (interaction.customId.startsWith('userctx_mute_reason_')) {
          await handleMuteUserModalSubmit(interaction);
        } else if (interaction.customId.startsWith('userctx_dm_message_')) {
          await handleDmUserModalSubmit(interaction);
        }
      } catch (err) {
        logger.error(`Erreur modal ${interaction.customId}:`, err);
        await replyInteractionFailure(interaction, 'fr', err);
      }
      cancelAutoAck();
    }
  }
};
