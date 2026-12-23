/**
 * Accords d'enregistrement des joueurs, gardés d'une partie à l'autre dans
 * <dataDir>/accords.json.
 *
 * Sans accord enregistré, un joueur n'est pas enregistré : l'absence de réponse ne vaut
 * pas accord. Chaque changement est daté dans un historique, qui sert de preuve que
 * l'accord a bien été recueilli, et quand.
 *
 * Qui s'en sert :
 * - recording/session.js demande, à chaque prise de parole, si le joueur est d'accord ;
 * - commands/ enregistre les réponses (boutons, /ecoute-accord, lancement de l'écoute) ;
 * - le transcripteur relit le fichier la nuit (transcriber/.../storage/consents.py) :
 *   le dernier choix s'applique aussi aux parties pas encore publiées.
 *
 *   {
 *     "schema_version": 1,
 *     "users": {
 *       "<userId>": {
 *         "name": "Lyra",
 *         "record": true,        accepte d'être enregistrée et retranscrite
 *         "keep_audio": false,   accepte qu'on garde son audio (/ecoute-debut conserver:True)
 *         "history": [{ "at": "…", "record": true, "keep_audio": false, "via": "bouton" }]
 *       }
 *     }
 *   }
 */

import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';

export const CONSENT_FILE = 'accords.json';
const SCHEMA_VERSION = 1;

/**
 * @typedef {object} ConsentChoice
 * @property {boolean} record  accepte que sa voix soit enregistrée et retranscrite
 * @property {boolean} keepAudio  accepte qu'on garde son audio après la transcription
 */

/**
 * @typedef {object} ConsentRecord
 * @property {string} name  pseudo au moment du dernier choix, pour qui relit le fichier
 * @property {boolean} record
 * @property {boolean} keep_audio
 * @property {Array<{ at: string, record: boolean, keep_audio: boolean, via: string }>} history
 */

export class ConsentRegistry {
  #file;
  /** @type {Map<string, ConsentRecord>} */
  #records;
  /** @type {Promise<void>} les écritures passent l'une après l'autre, jamais en même temps */
  #writing = Promise.resolve();

  /**
   * @param {string} file
   * @param {Map<string, ConsentRecord>} [records]
   */
  constructor(file, records = new Map()) {
    this.#file = file;
    this.#records = records;
  }

  /**
   * Un fichier illisible arrête le démarrage : repartir de zéro effacerait
   * l'historique des accords à la première écriture.
   * @param {string} dataDir
   */
  static async load(dataDir) {
    const file = path.join(dataDir, CONSENT_FILE);
    let raw;
    try {
      raw = await readFile(file, 'utf8');
    } catch (error) {
      if (/** @type {NodeJS.ErrnoException} */ (error).code === 'ENOENT') {
        return new ConsentRegistry(file);
      }
      throw error;
    }
    let data;
    try {
      data = JSON.parse(raw);
    } catch (error) {
      throw new Error(`${file} est illisible (JSON invalide) : corrige-le ou restaure une sauvegarde.`, {
        cause: error,
      });
    }
    if (data?.schema_version !== SCHEMA_VERSION) {
      throw new Error(`${file} : version de format ${data?.schema_version} inconnue (attendue : ${SCHEMA_VERSION}).`);
    }
    return new ConsentRegistry(file, new Map(Object.entries(data.users ?? {})));
  }

  /** @param {string} userId */
  get(userId) {
    return this.#records.get(userId);
  }

  /** @param {string} userId */
  allowsRecording(userId) {
    return this.#records.get(userId)?.record === true;
  }

  /** @param {string} userId */
  allowsKeepingAudio(userId) {
    const record = this.#records.get(userId);
    return record?.record === true && record.keep_audio === true;
  }

  /**
   * Le choix prend effet tout de suite en mémoire, avant même l'écriture du fichier :
   * un micro refusé est ignoré dès la prochaine prise de parole.
   * @param {string} userId
   * @param {string} name
   * @param {ConsentChoice} choice
   * @param {string} via  d'où vient le choix : bouton, commande, lancement de l'écoute…
   */
  async set(userId, name, choice, via) {
    // Garder l'audio suppose d'avoir accepté l'enregistrement
    const keepAudio = choice.record && choice.keepAudio;
    const previous = this.#records.get(userId);
    this.#records.set(userId, {
      name,
      record: choice.record,
      keep_audio: keepAudio,
      history: [
        ...(previous?.history ?? []),
        { at: new Date().toISOString(), record: choice.record, keep_audio: keepAudio, via },
      ],
    });
    await this.#save();
  }

  #save() {
    const content = `${JSON.stringify({ schema_version: SCHEMA_VERSION, users: Object.fromEntries(this.#records) }, null, 2)}\n`;
    const write = this.#writing.then(async () => {
      await mkdir(path.dirname(this.#file), { recursive: true });
      // Écriture atomique : un arrêt brutal ne laisse jamais un fichier à moitié écrit
      const tmp = `${this.#file}.tmp`;
      await writeFile(tmp, content, 'utf8');
      await rename(tmp, this.#file);
    });
    // Une écriture ratée est signalée à l'appelant, sans bloquer les suivantes
    this.#writing = write.catch(() => {});
    return write;
  }
}
