import { REST, Routes } from 'discord.js';
import config from '../../config/config.js';
import { commandsForGuild } from '../../utils/commandScope.js';
import * as logger from '../../utils/logger.js';

// Quand le bot rejoint un serveur : ses commandes slash y sont enregistrees tout de suite
// (sinon elles n'apparaissent qu'au prochain redemarrage du bot).
export default {
  name: 'guildCreate',
  once: false,
  async execute(guild, client) {
    const commands = commandsForGuild(client.slashCommandsData || [], guild.id);
    if (!config.token || commands.length === 0) return;

    try {
      const rest = new REST({ version: '10' }).setToken(config.token);
      await rest.put(Routes.applicationGuildCommands(client.user.id, guild.id), { body: commands });
      logger.info(`[COMMANDES] ${commands.length} commandes enregistrees sur ${guild.name} (${guild.id})`);
    } catch (err) {
      logger.error(`Impossible d'enregistrer les commandes sur ${guild.name}:`, err);
    }
  }
};
