/**
 * Textes affichés aux joueurs : annonce publique, résumé de fin, choix d'accord, erreurs.
 *
 * Ce sont des fonctions pures (mêmes entrées, même texte, sans appel à Discord) : on peut
 * les tester directement, sans bot ni serveur. Les commandes se contentent de les envoyer.
 */

import { MessageFlags, channelMention, escapeMarkdown } from 'discord.js';

/**
 * Durée lisible : « 45 min », « 2 h », « 3 h 05 min ».
 * @param {number} ms
 */
export function formatDuration(ms) {
  const totalMinutes = Math.floor(ms / 60_000);
  if (totalMinutes < 1) return "moins d'une minute";
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours === 0) return `${minutes} min`;
  return minutes === 0 ? `${hours} h` : `${hours} h ${String(minutes).padStart(2, '0')} min`;
}

/**
 * Annonce publique de l'écoute, mise à jour quand quelqu'un répond, arrive ou part.
 * Les refus ne sont pas nommés : seul leur nombre apparaît, pour ne mettre la pression à personne.
 * @param {object} options
 * @param {string} options.channelId  salon écouté
 * @param {string} options.launcherName  joueur qui a lancé l'écoute
 * @param {boolean} options.keepAudio  /ecoute-debut conserver:True
 * @param {string[]} options.recordedNames  présents qui ont donné leur accord
 * @param {number} options.notRecordedCount  présents sans accord (refus ou pas de réponse)
 * @param {number} options.inactivityMinutes
 */
export function formatAnnouncement({
  channelId,
  launcherName,
  keepAudio,
  recordedNames,
  notRecordedCount,
  inactivityMinutes,
}) {
  // escapeMarkdown : un pseudo comme « **Zed** » ne doit pas casser la mise en forme
  const launcher = escapeMarkdown(launcherName);
  const recorded = recordedNames.length
    ? recordedNames.map((name) => escapeMarkdown(name)).join(', ')
    : "personne pour l'instant";
  const lines = [
    `🎙️ **Le Scribe écoute ${channelMention(channelId)}**, à la demande de **${launcher}**`,
    "Pour la chronique, j'ai besoin de ton accord : **sans réponse, ta voix n'est pas enregistrée**. " +
      'Ton choix vaut pour les prochaines parties, et `/ecoute-accord` permet de le changer à tout moment.',
    keepAudio
      ? `💾 ${launcher} a demandé de **conserver l'audio** de cette partie, seulement pour ceux qui l'acceptent : le choix est proposé après « J'accepte ».`
      : 'Les fichiers audio sont supprimés après la transcription.',
    `🎙️ Enregistrés : ${recorded}`,
  ];
  if (notRecordedCount > 0) {
    lines.push(`🔇 Non enregistrés : ${notRecordedCount} personne${notRecordedCount > 1 ? 's' : ''}`);
  }
  lines.push(`Arrêt : \`/ecoute-fin\` par ${launcher}, son départ du salon, ou ${inactivityMinutes} minutes de silence.`);
  return lines.join('\n');
}

/**
 * Le choix actuel d'un joueur, tel qu'il le relit dans /ecoute-accord.
 * @param {import('../consent/registry.js').ConsentRecord | undefined} record
 */
export function describeConsent(record) {
  if (!record) return "Tu n'as pas encore répondu : le Scribe ne t'enregistre pas.";
  if (!record.record) return '🔇 Tu as refusé : le Scribe ignore ton micro.';
  return record.keep_audio
    ? "✅ Tu as accepté d'être enregistré, et qu'on garde ton audio quand le meneur le demande."
    : "✅ Tu as accepté d'être enregistré. Ton audio est supprimé après la transcription.";
}

/**
 * Raison de la fin d'écoute, en clair.
 * @type {Record<
 *   import('../recording/session.js').EndReason,
 *   (config: import('../config.js').Config, session: import('../recording/session.js').RecordingSession) => string
 * >}
 */
const END_REASON_LABELS = {
  command: () => 'arrêt demandé',
  inactivity: (config) => `${config.inactivityMs / 60_000} minutes sans personne qui parle`,
  disconnected: () => 'le Scribe a été déconnecté du salon',
  'owner-left': (_config, session) => `${session.startedByName} a quitté le salon vocal`,
  shutdown: () => 'redémarrage du Scribe',
};

/**
 * Message de fin d'écoute, publié dans le salon où elle a été lancée.
 * @param {import('../recording/session.js').SessionSummary} summary
 * @param {import('../recording/session.js').RecordingSession} session
 * @param {import('../config.js').Config} config
 */
export function formatSummary(summary, session, config) {
  const reason = END_REASON_LABELS[summary.reason](config, session);
  if (summary.segmentCount === 0) {
    return `🔇 Fin de l'écoute (${reason}) : personne n'a parlé, rien n'a été enregistré.`;
  }
  if (!summary.saved) {
    return `⚠️ Fin de l'écoute (${reason}), mais l'enregistrement n'a pas pu être sauvegardé. Regarde les journaux du Scribe.`;
  }
  const notRecorded = summary.notRecorded ? ` · ${summary.notRecorded} non enregistré(s)` : '';
  return [
    `📜 **Fin de l'écoute** (${reason})`,
    `Durée : ${formatDuration(summary.durationMs)} · ${summary.participantNames.length} participant(s) enregistré(s)${notRecorded} · ${summary.segmentCount} prises de parole`,
    'La chronique sera publiée après le passage de nuit.',
  ].join('\n');
}

/**
 * Réponse d'erreur, visible seulement par celui qui a cliqué ou tapé la commande.
 * @param {import('discord.js').RepliableInteraction} interaction
 * @param {string} content
 */
export async function replyError(interaction, content) {
  const payload = { content: `❌ ${content}`, flags: MessageFlags.Ephemeral };
  // Discord n'accepte qu'une seule première réponse : ensuite, il faut un « suivi »
  if (interaction.deferred || interaction.replied) {
    await interaction.followUp(payload);
  } else {
    await interaction.reply(payload);
  }
}
