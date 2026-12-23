/**
 * /ecoute-fin : arrête l'écoute et sauvegarde la session pour le passage de nuit.
 *
 * Réservé à celui qui l'a lancée, et aux modérateurs qui peuvent de toute façon sortir
 * le bot du salon (voir recording/ownership.js).
 */

import { InteractionContextType, PermissionFlagsBits, SlashCommandBuilder } from 'discord.js';

import { canStopSession } from '../recording/ownership.js';
import { formatSummary, replyError } from './messages.js';

/** Définition envoyée à Discord. */
export const data = new SlashCommandBuilder()
  .setName('ecoute-fin')
  .setDescription("Arrête l'écoute ; la transcription sera publiée après le passage de nuit")
  .setContexts(InteractionContextType.Guild);

/**
 * @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction
 * @param {import('./index.js').CommandContext} context
 */
export async function execute(interaction, { config, listening }) {
  const session = listening.get(interaction.guildId);
  if (!session) {
    return replyError(interaction, "Je n'écoute aucun salon en ce moment.");
  }
  const allowed = canStopSession({
    userId: interaction.user.id,
    ownerId: session.startedBy,
    canMoveMembers: interaction.memberPermissions.has(PermissionFlagsBits.MoveMembers),
  });
  if (!allowed) {
    return replyError(
      interaction,
      `Seul **${session.startedByName}**, qui a lancé l'écoute, peut l'arrêter. ` +
        "Elle s'arrête aussi toute seule s'il quitte le salon vocal.",
    );
  }
  if (session.isStopping) {
    return replyError(interaction, "L'écoute est déjà en train de s'arrêter.");
  }
  // Terminer les fichiers et écrire session.json prend quelques secondes
  await interaction.deferReply();
  const summary = await session.stop('command');
  await interaction.editReply({
    content: formatSummary(summary, session, config),
    allowedMentions: { parse: [] },
  });
}
