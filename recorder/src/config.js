/**
 * Lecture de la configuration depuis les variables d'environnement.
 * Tout est validé au démarrage : mieux vaut planter tout de suite
 * qu'au milieu d'une session.
 */

/**
 * @param {string} name
 * @returns {string}
 */
function required(name) {
  const value = process.env[name]?.trim();
  if (!value) {
    throw new Error(`Variable d'environnement manquante : ${name}`);
  }
  return value;
}

/**
 * @param {string} name
 * @returns {string | null}
 */
function optional(name) {
  return process.env[name]?.trim() || null;
}

/**
 * @param {string} name
 * @param {number} fallback
 * @returns {number}
 */
function positiveInt(name, fallback) {
  const raw = optional(name);
  if (raw === null) return fallback;
  const value = Number.parseInt(raw, 10);
  if (!Number.isInteger(value) || value <= 0) {
    throw new Error(`${name} doit être un entier positif (reçu : "${raw}")`);
  }
  return value;
}

// Mêmes valeurs que le transcripteur (transcriber/.../config.py), qui lit le même .env
const TRUE_VALUES = new Set(['1', 'true', 'yes', 'oui', 'on']);
const FALSE_VALUES = new Set(['0', 'false', 'no', 'non', 'off', '']);

/**
 * Oui ou non : true/false, oui/non, 1/0…
 * @param {string} name
 * @param {boolean} fallback
 * @returns {boolean}
 */
function boolean(name, fallback) {
  const raw = process.env[name];
  if (raw === undefined) return fallback;
  const normalized = raw.trim().toLowerCase();
  if (TRUE_VALUES.has(normalized)) return true;
  if (FALSE_VALUES.has(normalized)) return false;
  throw new Error(`${name} doit valoir true ou false (reçu : "${raw}")`);
}

/**
 * @typedef {object} Config
 * @property {string} token
 * @property {string | null} guildId
 * @property {string | null} allowedRoleId
 * @property {string} dataDir
 * @property {number} inactivityMs
 * @property {number} segmentSilenceMs
 * @property {number} ownerGraceMs  délai avant l'arrêt quand le lanceur quitte le salon
 * @property {boolean} keepAllAudio  SCRIBE_KEEP_AUDIO, réglage de dépannage du transcripteur :
 *   l'audio de tous les joueurs est gardé après publication ; /ecoute-aide le signale
 * @property {boolean} narrationEnabled  SCRIBE_NARRATION_URL renseignée : le transcripteur
 *   publie un récit écrit par un modèle de langage local ; /ecoute-aide l'explique
 */

/** @returns {Readonly<Config>} */
export function loadConfig() {
  return Object.freeze({
    token: required('DISCORD_TOKEN'),
    guildId: optional('DISCORD_GUILD_ID'),
    allowedRoleId: optional('SCRIBE_ROLE_ID'),
    dataDir: optional('SCRIBE_DATA_DIR') ?? '/data',
    inactivityMs: positiveInt('SCRIBE_INACTIVITY_MINUTES', 30) * 60_000,
    segmentSilenceMs: positiveInt('SCRIBE_SEGMENT_SILENCE_MS', 1000),
    ownerGraceMs: positiveInt('SCRIBE_OWNER_GRACE_SECONDS', 60) * 1000,
    keepAllAudio: boolean('SCRIBE_KEEP_AUDIO', false),
    narrationEnabled: optional('SCRIBE_NARRATION_URL') !== null,
  });
}
