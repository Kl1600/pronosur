import { MessageFlags } from 'discord.js';
import {
  handleTicketCategorySelect,
  handleTicketClose,
  handleTicketConfirmClose,
  handleTicketCancelClose,
  handleTicketCloseDm,
  handleTicketMemberButton,
  handleTicketLeaveDm,
  handleReplyEditButton
} from '../services/ticketService.js';
import { handleStaffApplyOpen, handleStaffApplyStart, handleStaffApplyContinue, handleStaffApplyReject, handleStaffApplyContact, handleStaffApplySetReview, handleStaffApplyStatusView } from '../services/recruitmentService.js';
import { handleStreamerGoLive } from '../services/streamerService.js';
import { handleRolePanelButton } from '../services/rolePanelService.js';
import { handleBetaAccessButton } from '../services/betaService.js';
import { handleBanListButton } from '../commands/admin/banlist.js';
import { handleVoiceButton } from '../services/voiceService.js';

export async function handleComponentInteraction(interaction) {
  if (!interaction.isButton()) return;

  const customId = interaction.customId;

  if (await handleVoiceButton(interaction)) {
    return;
  }

  if (customId === 'staffapply_open') {
    await handleStaffApplyOpen(interaction);
    return;
  }
  if (customId === 'staffapply_start') {
    await handleStaffApplyStart(interaction);
    return;
  }
  if (customId.startsWith('staffapply_continue_')) {
    await handleStaffApplyContinue(interaction);
    return;
  }
  if (customId.startsWith('staffapply_review_')) {
    const appId = parseInt(customId.split('_')[2], 10);
    await handleStaffApplySetReview(interaction, appId);
    return;
  }
  if (customId.startsWith('staffapply_status_view_')) {
    const appId = parseInt(customId.split('_')[3], 10);
    await handleStaffApplyStatusView(interaction, appId);
    return;
  }
  if (customId === 'streamer_go_live') {
    await handleStreamerGoLive(interaction);
    return;
  }
  if (customId.startsWith('banlist_')) {
    const handled = await handleBanListButton(interaction);
    if (handled !== false) {
      return;
    }
  }
  if (customId === 'beta_access') {
    const handled = await handleBetaAccessButton(interaction);
    if (handled !== false) {
      return;
    }
  }
  if (await handleRolePanelButton(interaction)) {
    return;
  }

  // Ticket system
  if (customId.startsWith('ticket_reply_edit:')) {
    await handleReplyEditButton(interaction);
    return;
  }

  switch (customId) {
    case 'ticket_close':
      await handleTicketClose(interaction);
      break;
    case 'ticket_confirm_close':
      await handleTicketConfirmClose(interaction);
      break;
    case 'ticket_cancel_close':
      await handleTicketCancelClose(interaction);
      break;
    case 'ticket_add':
    case 'ticket_remove':
      await handleTicketMemberButton(interaction);
      break;
    case 'ticket_leave_dm':
      await handleTicketLeaveDm(interaction);
      break;
    case 'ticket_close_dm':
      await handleTicketCloseDm(interaction);
      break;
    default:
      if (customId.startsWith('staffapply_reject_')) {
        const appId = parseInt(customId.split('_')[2], 10);
        await handleStaffApplyReject(interaction, appId);
      } else if (customId.startsWith('staffapply_contact_')) {
        const appId = parseInt(customId.split('_')[2], 10);
        await handleStaffApplyContact(interaction, appId);
      }
      break;
  }
}

export default {
  handleComponentInteraction
};
