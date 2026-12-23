/**
 * /ecoute-accord et les boutons de la demande d'accord.
 *
 * Les deux mènent au même endroit : le joueur voit son choix et peut le changer, à tout
 * moment, sans que personne d'autre ne voie sa réponse (réponses « éphémères »).
 * Le choix est gardé par consent/registry.js ; ici, on ne fait que l'afficher et l'enregistrer.
 */

import { InteractionContextType, MessageFlags, SlashCommandBuilder } from 'discord.js';

import { CONSENT_BUTTON_PREFIX, consentButtons, keepAudioButtons } from './buttons.js';
import { describeConsent } from './messages.js';

/** Définition envoyée à Discord. */
export const data = new SlashCommandBuilder()
  .setName('ecoute-accord')
  .setDescription('Voir ou changer ton accord pour être enregistré par le Scribe')
  .setContexts(InteractionContextType.Guild);

/**
 * Affiche le choix actuel, avec les boutons pour le changer.
 * @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction
 * @param {import('./index.js').CommandContext} context
 */
export async function execute(interaction, { consents }) {
  const record = consents.get(interaction.user.id);
  const components = [consentButtons()];
  // Le choix « garder mon audio » n'a de sens qu'une fois l'enregistrement accepté
  if (record?.record) components.push(keepAudioButtons(record.keep_audio));
  await interaction.reply({
    content: [describeConsent(record), "Tu peux changer d'avis ici, à tout moment. Personne d'autre ne voit cette réponse."].join('\n'),
    components,
    flags: MessageFlags.Ephemeral,
  });
}

/**
 * Clic sur un bouton de la demande d'accord (annonce, mention ou /ecoute-accord).
 * @param {import('discord.js').ButtonInteraction} interaction
 * @param {import('./index.js').CommandContext} context
 */
export async function handleButton(interaction, { consents, listening }) {
  const action = interaction.customId.slice(CONSENT_BUTTON_PREFIX.length);
  if (!['oui', 'non', 'audio-oui', 'audio-non'].includes(action)) return;
  // Retirer un accord attend la fin des écritures en cours : on répond d'abord « en cours »
  await interaction.deferReply({ flags: MessageFlags.Ephemeral });

  const userId = interaction.user.id;
  const name = interaction.inCachedGuild() ? interaction.member.displayName : interaction.user.displayName;
  const session = interaction.guildId ? listening.get(interaction.guildId) : undefined;
  const previous = consents.get(userId);
  /** @type {string[]} */
  let lines;
  /** @type {import('discord.js').ActionRowBuilder<import('discord.js').ButtonBuilder>[]} */
  let components = [];

  if (action === 'oui') {
    // Accepter l'enregistrement ne change pas le choix déjà fait pour l'audio
    await consents.set(userId, name, { record: true, keepAudio: previous?.keep_audio ?? false }, 'bouton');
    lines = ["✅ C'est noté : ta voix sera retranscrite dans la chronique."];
    if (session?.keepAudio) {
      lines.push("Le meneur a demandé de conserver l'audio de cette partie : à toi de choisir pour le tien.");
      components = [keepAudioButtons(consents.allowsKeepingAudio(userId))];
    } else if (consents.allowsKeepingAudio(userId)) {
      lines.push('Ton audio est gardé quand le meneur demande de conserver une partie.');
    } else {
      lines.push('Ton audio est supprimé après la transcription.');
    }
    lines.push('Ce choix vaut pour les prochaines parties ; `/ecoute-accord` permet de le changer.');
  } else if (action === 'non') {
    try {
      await consents.set(userId, name, { record: false, keepAudio: false }, 'bouton');
    } finally {
      // Même si le fichier n'a pas pu être écrit, le refus vaut tout de suite.
      // L'accord vaut pour tous les serveurs : sa voix est effacée de chaque écoute en cours.
      await Promise.all(listening.all().map((active) => active.revoke(userId)));
    }
    lines = [
      listening.all().length > 0
        ? "🔇 C'est noté : le Scribe ignore ton micro, et ce que tu as dit depuis le début de la partie est effacé."
        : "🔇 C'est noté : le Scribe ignore ton micro.",
      "Les parties pas encore retranscrites n'auront pas ta voix, et ton audio déjà conservé sera supprimé " +
        'au prochain passage de nuit. Les chroniques déjà publiées ne changent pas.',
      "Personne d'autre ne voit ta réponse.",
    ];
  } else if (!consents.allowsRecording(userId)) {
    // « Garder mon audio » sans avoir accepté l'enregistrement : il n'y a pas d'audio à garder
    lines = ["Accepte d'abord d'être enregistré : ce choix ne concerne que ta voix enregistrée."];
    components = [consentButtons()];
  } else {
    const keep = action === 'audio-oui';
    await consents.set(userId, name, { record: true, keepAudio: keep }, 'bouton');
    lines = [
      keep
        ? "💾 C'est noté : ton audio sera gardé quand le meneur demande de conserver une partie."
        : "C'est noté : ton audio sera supprimé après la transcription.",
    ];
  }

  await interaction.editReply({ content: lines.join('\n'), components });
  // L'annonce publique compte les enregistrés et les autres : elle change avec ce choix
  if (session && interaction.guildId) listening.refreshAnnouncement(interaction.guildId);
}
