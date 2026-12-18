/**
 * Rétablissement des pauses à l'intérieur d'une prise de parole.
 *
 * Discord n'envoie aucun paquet quand quelqu'un se tait : sans correction, les silences
 * entre les phrases disparaissent du fichier et la parole est collée bout à bout, comme
 * prononcée sans respirer. Whisper entend moins bien un tel enregistrement, et les heures
 * des répliques glissent. Les enregistreurs Discord sérieux réinsèrent ces silences ;
 * on fait de même, d'après l'heure d'arrivée des paquets (la bibliothèque n'expose pas
 * les horodatages du protocole de transport).
 */

import { performance } from 'node:perf_hooks';

/** Durée d'un paquet Opus envoyé par Discord. */
export const OPUS_FRAME_MS = 20;

/** Trame Opus de 20 ms de silence : celle que Discord envoie lui-même en fin de parole. */
export const OPUS_SILENCE_FRAME = Buffer.from([0xf8, 0xff, 0xfe]);

/**
 * En dessous de ce délai entre deux paquets, c'est la gigue du réseau, pas une pause :
 * on n'insère rien.
 */
export const MIN_PAUSE_MS = 100;

/**
 * Nombre de trames de silence à insérer pour un écart donné entre deux paquets.
 * @param {number} gapMs  temps écoulé entre l'arrivée de deux paquets successifs
 * @param {object} [options]
 * @param {number} [options.minPauseMs]
 * @param {number} [options.maxPauseMs]  plafond (la prise de parole se termine au-delà)
 */
export function silenceFramesForGap(gapMs, { minPauseMs = MIN_PAUSE_MS, maxPauseMs = 1000 } = {}) {
  if (!(gapMs >= minPauseMs)) return 0; // couvre aussi NaN
  // Le paquet qui arrive occupe lui-même la dernière tranche de 20 ms de l'écart
  return Math.max(Math.round(Math.min(gapMs, maxPauseMs) / OPUS_FRAME_MS) - 1, 0);
}

/**
 * Recopie les paquets de ``source`` dans ``target`` en réinsérant les pauses,
 * puis termine ``target`` quand ``source`` se ferme.
 *
 * Les écouteurs sont attachés immédiatement (fonction synchrone) : aucun paquet perdu.
 * @param {import('node:stream').Readable} source  paquets Opus reçus de Discord
 * @param {import('node:stream').Writable} target  écrivain Ogg
 * @param {object} options
 * @param {number} options.maxPauseMs
 * @param {number} [options.minPauseMs]
 * @param {() => number} [options.now]  horloge en millisecondes, injectable pour les tests
 * @returns {{ insertedFrames: () => number }}
 */
export function forwardWithPauses(source, target, { maxPauseMs, minPauseMs, now = () => performance.now() }) {
  /** @type {number | null} */
  let lastPacketAt = null;
  let inserted = 0;

  source.on('data', (packet) => {
    const at = now();
    if (lastPacketAt !== null) {
      const frames = silenceFramesForGap(at - lastPacketAt, { minPauseMs, maxPauseMs });
      for (let i = 0; i < frames; i += 1) target.write(OPUS_SILENCE_FRAME);
      inserted += frames;
    }
    lastPacketAt = at;
    target.write(packet);
  });
  // La bibliothèque détruit le flux juste après sa fin : on termine sur « close »
  // (émis dans tous les cas) pour ne jamais perdre les derniers paquets.
  source.once('close', () => target.end());

  return { insertedFrames: () => inserted };
}
