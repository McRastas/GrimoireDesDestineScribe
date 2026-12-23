/**
 * Boutons de la demande d'accord.
 *
 * Chaque bouton porte un identifiant (customId) qui commence par CONSENT_BUTTON_PREFIX :
 * c'est ainsi que index.js reconnaît un clic destiné au Scribe et le transmet à
 * commands/consent.js. Discord renvoie cet identifiant tel quel à chaque clic, même des
 * jours plus tard : les boutons d'une ancienne annonce fonctionnent toujours, et
 * enregistrent le choix pour les prochaines parties.
 */

import { ActionRowBuilder, ButtonBuilder, ButtonStyle } from 'discord.js';

/** Préfixe des identifiants de nos boutons */
export const CONSENT_BUTTON_PREFIX = 'scribe-accord:';

/**
 * Boutons de la demande d'accord. Même couleur pour les deux : aucun choix n'est
 * mis en avant, pour que l'accord soit vraiment libre.
 */
export function consentButtons() {
  return new ActionRowBuilder().addComponents(
    new ButtonBuilder()
      .setCustomId(`${CONSENT_BUTTON_PREFIX}oui`)
      .setLabel("J'accepte")
      .setStyle(ButtonStyle.Secondary),
    new ButtonBuilder()
      .setCustomId(`${CONSENT_BUTTON_PREFIX}non`)
      .setLabel('Je refuse')
      .setStyle(ButtonStyle.Secondary),
  );
}

/**
 * Second choix, proposé après « J'accepte » : garder ou non son audio quand le meneur
 * demande de conserver la partie (/ecoute-debut conserver:True).
 * @param {boolean} keep  choix actuel, mis en évidence
 */
export function keepAudioButtons(keep) {
  return new ActionRowBuilder().addComponents(
    new ButtonBuilder()
      .setCustomId(`${CONSENT_BUTTON_PREFIX}audio-oui`)
      .setLabel('Garder aussi mon audio')
      .setStyle(keep ? ButtonStyle.Primary : ButtonStyle.Secondary),
    new ButtonBuilder()
      .setCustomId(`${CONSENT_BUTTON_PREFIX}audio-non`)
      .setLabel('Supprimer mon audio après la transcription')
      .setStyle(keep ? ButtonStyle.Secondary : ButtonStyle.Primary),
  );
}
