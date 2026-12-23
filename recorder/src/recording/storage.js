/**
 * Arborescence des données partagée avec le transcripteur Python.
 * Toute modification ici doit être reportée dans
 * transcriber/src/scribe_transcriber/storage/layout.py (voir README, « Contrat de données »).
 *
 *   <dataDir>/accords.json             choix des joueurs (voir consent/registry.js)
 *   <dataDir>/sessions/<sessionId>/
 *     audio/<userId>/<débutEnMs>.ogg   une prise de parole
 *     session.json                     écrit à la fin : la session est prête à transcrire
 */

import { mkdir, rename, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';

export const SESSION_FILE = 'session.json';
export const SCHEMA_VERSION = 1;

/**
 * Identifiant lisible et triable : 2026-12-18_20-14-05_<idDuSalon>
 * @param {Date} startedAt
 * @param {string} channelId
 */
export function buildSessionId(startedAt, channelId) {
  const stamp = startedAt.toISOString().slice(0, 19).replace('T', '_').replaceAll(':', '-');
  return `${stamp}_${channelId}`;
}

/**
 * @param {string} dataDir
 * @param {string} sessionId
 */
export function sessionDir(dataDir, sessionId) {
  return path.join(dataDir, 'sessions', sessionId);
}

/**
 * Crée le dossier de l'utilisateur si besoin et renvoie le chemin du segment.
 * @param {string} dir dossier de la session
 * @param {string} userId
 * @param {number} startedAtMs
 */
export async function prepareSegmentPath(dir, userId, startedAtMs) {
  const userDir = path.join(dir, 'audio', userId);
  await mkdir(userDir, { recursive: true });
  return path.join(userDir, `${startedAtMs}.ogg`);
}

/**
 * Écriture atomique : le transcripteur ne verra jamais un fichier à moitié écrit,
 * car un renommage dans le même dossier est instantané.
 * @param {string} dir
 * @param {object} metadata
 */
export async function writeSessionFile(dir, metadata) {
  const target = path.join(dir, SESSION_FILE);
  const tmp = `${target}.tmp`;
  await writeFile(tmp, `${JSON.stringify({ schema_version: SCHEMA_VERSION, ...metadata }, null, 2)}\n`, 'utf8');
  await rename(tmp, target);
}

/** @param {string} dir */
export async function removeSessionDir(dir) {
  await rm(dir, { recursive: true, force: true });
}
