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

/**
 * @typedef {object} Config
 * @property {string} token
 * @property {string | null} guildId
 * @property {string | null} allowedRoleId
 * @property {string} dataDir
 * @property {number} inactivityMs
 * @property {number} segmentSilenceMs
 * @property {number} ownerGraceMs  délai avant l'arrêt quand le lanceur quitte le salon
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
  });
}
