/**
 * Aiguillage des interactions Discord vers les commandes du Scribe.
 *
 * Chaque commande vit dans son propre fichier et exporte la même chose, comme le
 * recommande le guide de discord.js :
 *   - data    : la définition envoyée à Discord (nom, description, options) ;
 *   - execute : ce qui se passe quand quelqu'un tape la commande.
 * Ajouter une commande, c'est donc écrire un fichier et l'ajouter à la liste ci-dessous.
 *
 * Les commandes partagent un « contexte » : la configuration, les accords des joueurs et
 * le registre des écoutes en cours. Il leur est passé en paramètre plutôt que gardé dans
 * des variables globales : chaque fichier dit ainsi clairement de quoi il dépend.
 */

import * as consentCommand from './consent.js';
import * as help from './help.js';
import { ListeningRegistry } from './listening.js';
import { replyError } from './messages.js';
import * as start from './start.js';
import * as status from './status.js';
import * as stop from './stop.js';
import { onVoiceStateUpdate } from './voice-states.js';

// Réexportés pour index.js à la racine, qui n'a ainsi qu'un seul fichier à connaître ici
export { CONSENT_BUTTON_PREFIX } from './buttons.js';
export { replyError } from './messages.js';

/**
 * @typedef {object} CommandContext  ce que toutes les commandes partagent
 * @property {import('../config.js').Config} config
 * @property {import('../consent/registry.js').ConsentRegistry} consents
 * @property {ListeningRegistry} listening  écoutes en cours, une par serveur
 */

const commands = [start, stop, status, consentCommand, help];

/** Définitions à enregistrer auprès de Discord au démarrage du bot. */
export const commandDefinitions = commands.map((command) => command.data);

/**
 * @param {import('../config.js').Config} config
 * @param {import('../consent/registry.js').ConsentRegistry} consents
 */
export function createCommandHandler(config, consents) {
  /** @type {CommandContext} */
  const context = { config, consents, listening: new ListeningRegistry(config, consents) };
  const byName = new Map(commands.map((command) => [command.data.name, command]));

  return {
    /** @param {import('discord.js').ChatInputCommandInteraction} interaction */
    async handle(interaction) {
      const command = byName.get(interaction.commandName);
      if (!command) return;
      if (!interaction.inCachedGuild()) {
        await replyError(interaction, 'Cette commande ne fonctionne que sur un serveur.');
        return;
      }
      await command.execute(interaction, context);
    },

    /** @param {import('discord.js').ButtonInteraction} interaction */
    handleButton: (interaction) => consentCommand.handleButton(interaction, context),

    /**
     * @param {import('discord.js').VoiceState} oldState
     * @param {import('discord.js').VoiceState} newState
     */
    onVoiceStateUpdate: (oldState, newState) => onVoiceStateUpdate(oldState, newState, context),

    /** @param {import('../recording/session.js').EndReason} reason */
    stopAll: (reason) => context.listening.stopAll(reason),
  };
}
