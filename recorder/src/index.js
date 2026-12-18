/**
 * Point d'entrée de l'enregistreur du Scribe.
 */

import { generateDependencyReport } from '@discordjs/voice';
import { Client, Events, GatewayIntentBits } from 'discord.js';

import { commandDefinitions, createCommandHandler, replyError } from './commands.js';
import { loadConfig } from './config.js';

const config = loadConfig();
const commands = createCommandHandler(config);

const client = new Client({
  // GuildVoiceStates suffit pour connaître les membres présents dans les salons vocaux :
  // aucune intention privilégiée n'est nécessaire.
  intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates],
});

client.once(Events.ClientReady, async (readyClient) => {
  console.log(`Le Scribe est connecté en tant que ${readyClient.user.tag}`);
  console.log(generateDependencyReport());

  const body = commandDefinitions.map((command) => command.toJSON());
  if (config.guildId) {
    await readyClient.application.commands.set(body, config.guildId);
    console.log(`Commandes enregistrées sur le serveur ${config.guildId}`);
  } else {
    await readyClient.application.commands.set(body);
    console.log('Commandes globales enregistrées (propagation jusqu\'à une heure)');
  }
});

client.on(Events.InteractionCreate, (interaction) => {
  if (!interaction.isChatInputCommand()) return;
  commands.handle(interaction).catch(async (error) => {
    console.error(`Erreur dans /${interaction.commandName} :`, error);
    await replyError(interaction, 'Une erreur inattendue est survenue.').catch(() => {});
  });
});

let shuttingDown = false;

/** @param {NodeJS.Signals} signal */
async function shutdown(signal) {
  if (shuttingDown) return;
  shuttingDown = true;
  console.log(`${signal} reçu : sauvegarde des sessions en cours…`);
  // Les sessions sont sauvegardées et annoncées avant la déconnexion du client
  await commands.stopAll('shutdown');
  await client.destroy();
  process.exit(0);
}

process.on('SIGTERM', () => void shutdown('SIGTERM'));
process.on('SIGINT', () => void shutdown('SIGINT'));

await client.login(config.token);
