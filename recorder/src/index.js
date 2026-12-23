/**
 * Point d'entrée de l'enregistreur du Scribe : branche les modules sur Discord.
 *
 * Organisation du code, par fonctionnalité :
 *
 *   src/
 *   ├── index.js       ce fichier : connexion à Discord, aiguillage des événements
 *   ├── config.js      réglages, lus dans les variables d'environnement
 *   ├── commands/      ce que voient les joueurs : une commande par fichier, annonce, boutons
 *   ├── recording/     l'écoute elle-même : session, fichiers Ogg, pauses, dossier data/
 *   └── consent/       accords des joueurs, gardés dans data/accords.json
 *
 * Sens des dépendances : index.js → commands/ → recording/, consent/ → config.js.
 * recording/ ne connaît pas Discord au-delà du salon vocal, et rien n'importe commands/
 * à part ce fichier : chaque morceau se comprend et se teste seul.
 */

import { generateDependencyReport } from '@discordjs/voice';
import { Client, DiscordAPIError, Events, GatewayIntentBits, RESTJSONErrorCodes } from 'discord.js';

import { CONSENT_BUTTON_PREFIX, commandDefinitions, createCommandHandler, replyError } from './commands/index.js';
import { loadConfig } from './config.js';
import { ConsentRegistry } from './consent/registry.js';

const config = loadConfig();
// Un fichier d'accords illisible arrête le démarrage (voir consent/registry.js)
const consents = await ConsentRegistry.load(config.dataDir);
const commands = createCommandHandler(config, consents);

const client = new Client({
  // GuildVoiceStates suffit pour connaître les membres présents dans les salons vocaux :
  // aucune intention privilégiée n'est nécessaire.
  intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates],
});

client.once(Events.ClientReady, async (readyClient) => {
  console.log(`Le Scribe est connecté en tant que ${readyClient.user.tag}`);
  console.log(generateDependencyReport());

  try {
    await registerCommands(readyClient);
  } catch (error) {
    // Sans commandes, le bot est inutile : on s'arrête avec un message clair
    console.error(explainRegistrationError(error));
    await readyClient.destroy();
    process.exit(1);
  }
});

/** @param {import('discord.js').Client<true>} readyClient */
async function registerCommands(readyClient) {
  const body = commandDefinitions.map((command) => command.toJSON());
  if (config.guildId) {
    await readyClient.application.commands.set(body, config.guildId);
    console.log(`Commandes enregistrées sur le serveur ${config.guildId}`);
  } else {
    await readyClient.application.commands.set(body);
    console.log("Commandes globales enregistrées (propagation jusqu'à une heure)");
  }
}

/** @param {unknown} error */
function explainRegistrationError(error) {
  if (error instanceof DiscordAPIError && error.code === RESTJSONErrorCodes.MissingAccess) {
    return [
      `❌ Impossible d'enregistrer les commandes sur le serveur ${config.guildId} (Missing Access).`,
      '   Causes possibles :',
      "   - le bot n'a pas encore été invité sur ce serveur ;",
      "   - il a été invité sans la portée « applications.commands » : réinvite-le avec bot + applications.commands ;",
      '   - DISCORD_GUILD_ID ne correspond pas au bon serveur.',
    ].join('\n');
  }
  return `❌ Impossible d'enregistrer les commandes : ${error instanceof Error ? error.message : String(error)}`;
}

client.on(Events.InteractionCreate, (interaction) => {
  if (interaction.isButton() && interaction.customId.startsWith(CONSENT_BUTTON_PREFIX)) {
    commands.handleButton(interaction).catch(async (error) => {
      console.error("Erreur sur un bouton de la demande d'accord :", error);
      await replyError(interaction, "Ton choix n'a pas pu être enregistré : réessaie dans un instant.").catch(() => {});
    });
    return;
  }
  if (!interaction.isChatInputCommand()) return;
  commands.handle(interaction).catch(async (error) => {
    console.error(`Erreur dans /${interaction.commandName} :`, error);
    await replyError(interaction, 'Une erreur inattendue est survenue.').catch(() => {});
  });
});

// Départ du joueur qui a lancé l'écoute, arrivées et départs (voir commands/voice-states.js)
client.on(Events.VoiceStateUpdate, (oldState, newState) => {
  commands.onVoiceStateUpdate(oldState, newState);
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
