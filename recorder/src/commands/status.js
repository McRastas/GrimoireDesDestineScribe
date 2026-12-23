/**
 * /ecoute-statut : état de l'écoute en cours, visible seulement par celui qui demande.
 */

import { InteractionContextType, MessageFlags, SlashCommandBuilder, channelMention } from 'discord.js';

import { formatDuration } from './messages.js';

/** Définition envoyée à Discord. */
export const data = new SlashCommandBuilder()
  .setName('ecoute-statut')
  .setDescription("Affiche l'état de l'écoute en cours")
  .setContexts(InteractionContextType.Guild);

/**
 * @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction
 * @param {import('./index.js').CommandContext} context
 */
export async function execute(interaction, { listening }) {
  const session = listening.get(interaction.guildId);
  const content = session
    ? [
        `🎙️ J'écoute ${channelMention(session.currentChannelId)} depuis ${formatDuration(Date.now() - session.startedAt.getTime())}, à la demande de **${session.startedByName}**.`,
        `${session.participantCount} participant(s) enregistré(s) · ${session.segmentCount} prises de parole` +
          (session.keepAudio ? " · audio conservé pour ceux qui l'acceptent." : '.'),
        listening.presenceLine(session),
      ].join('\n')
    : "🔇 Je n'écoute aucun salon en ce moment.";
  await interaction.reply({ content, flags: MessageFlags.Ephemeral });
}
