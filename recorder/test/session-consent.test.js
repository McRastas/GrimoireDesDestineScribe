/**
 * La session n'enregistre que les joueurs d'accord, et efface la voix de ceux qui se
 * rétractent. Discord est remplacé par une fausse connexion vocale : on y « parle » en
 * poussant des paquets Opus dans le flux de chaque joueur.
 */

import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { access, mkdtemp, readFile, readdir } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { PassThrough } from 'node:stream';
import { afterEach, test } from 'node:test';

import { ConsentRegistry } from '../src/consent/registry.js';
import { OPUS_SILENCE_FRAME } from '../src/recording/pauses.js';
import { RecordingSession } from '../src/recording/session.js';

/** Fausse connexion vocale : juste ce que la session utilise. */
class FakeConnection extends EventEmitter {
  state = { status: 'ready' };
  joinConfig = { channelId: 'taverne' };
  receiver = {
    speaking: new EventEmitter(),
    /** @type {Map<string, PassThrough>} */
    subscriptions: new Map(),
    /** @param {string} userId */
    subscribe: (userId) => {
      const stream = new PassThrough({ objectMode: true });
      this.receiver.subscriptions.set(userId, stream);
      // Comme la vraie bibliothèque : l'abonnement disparaît quand le flux se ferme
      stream.once('close', () => this.receiver.subscriptions.delete(userId));
      return stream;
    },
  };

  destroy() {
    this.state.status = 'destroyed';
    for (const stream of this.receiver.subscriptions.values()) stream.destroy();
    this.emit('destroyed');
  }

  /**
   * Un joueur dit quelque chose : prise de parole complète, du début au silence.
   * @param {string} userId
   */
  async say(userId) {
    this.receiver.speaking.emit('start', userId);
    const stream = this.receiver.subscriptions.get(userId);
    if (!stream) return false; // pas abonné : sa voix n'est ni reçue ni écrite
    for (let i = 0; i < 5; i += 1) stream.write(OPUS_SILENCE_FRAME);
    stream.end();
    await new Promise((resolve) => stream.once('close', resolve));
    return true;
  }
}

/** @param {string} id @param {string} name @param {boolean} [bot] */
function member(id, name, bot = false) {
  return { id, displayName: name, user: { bot } };
}

/** @type {RecordingSession[]} sessions à arrêter après chaque test (leur minuterie garderait le processus en vie) */
const started = [];
afterEach(async () => {
  await Promise.all(started.splice(0).map((session) => session.stop('shutdown')));
});

const MEMBERS = [member('gaetan', 'Gaetan'), member('lyra', 'Lyra'), member('bob', 'Bob'), member('musique', 'Musique', true)];

/**
 * Gaetan est d'accord (et pour garder son audio), Lyra a refusé, Bob n'a jamais répondu.
 * @param {{ keepAudio?: boolean }} [options]
 */
async function startScene({ keepAudio = false } = {}) {
  const dataDir = await mkdtemp(path.join(tmpdir(), 'scribe-session-'));
  const consents = await ConsentRegistry.load(dataDir);
  await consents.set('gaetan', 'Gaetan', { record: true, keepAudio: true }, 'test');
  await consents.set('lyra', 'Lyra', { record: false, keepAudio: false }, 'test');

  const connection = new FakeConnection();
  /** @type {(summary: import('../src/recording/session.js').SessionSummary) => void} */
  let resolveEnd = () => {};
  const ended = new Promise((resolve) => (resolveEnd = resolve));
  const cache = new Map(MEMBERS.map((m) => [m.id, m]));
  const session = new RecordingSession({
    channel: /** @type {any} */ ({
      id: 'taverne',
      name: 'Taverne',
      members: cache,
      guild: { id: '1', members: { cache, fetch: async (/** @type {string} */ id) => cache.get(id) } },
    }),
    textChannelId: 'texte',
    startedBy: 'gaetan',
    startedByName: 'Gaetan',
    keepAudio,
    consents,
    config: {
      dataDir,
      inactivityMs: 30 * 60_000,
      segmentSilenceMs: 1000,
      ownerGraceMs: 60_000,
      keepAllAudio: false,
      narrationEnabled: false,
      token: '',
      guildId: null,
      allowedRoleId: null,
    },
    onEnd: (_session, summary) => resolveEnd(summary),
    connect: async () => /** @type {any} */ (connection),
  });
  await session.start();
  started.push(session);
  return { session, connection, consents, ended };
}

/** @param {RecordingSession} session */
async function readSessionFile(session) {
  return JSON.parse(await readFile(path.join(session.dir, 'session.json'), 'utf8'));
}

/** @param {string} target */
async function exists(target) {
  return access(target).then(
    () => true,
    () => false,
  );
}

/**
 * Le fichier d'une prise de parole est écrit juste après la fin du flux : on attend
 * qu'il apparaisse, sans dépendre d'un délai fixe.
 * @param {string} target
 */
async function waitForFile(target, timeoutMs = 2000) {
  const deadline = Date.now() + timeoutMs;
  while (!(await exists(target))) {
    if (Date.now() > deadline) throw new Error(`${target} n'est jamais apparu`);
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
}

test("seuls les joueurs d'accord sont écoutés", async () => {
  const { session, connection } = await startScene();

  assert.equal(await connection.say('gaetan'), true);
  assert.equal(await connection.say('lyra'), false); // a refusé
  assert.equal(await connection.say('bob'), false); // n'a pas répondu
  assert.equal(await connection.say('musique'), false); // bot

  const summary = await session.stop('command');
  assert.deepEqual(summary.participantNames, ['Gaetan']);
  assert.equal(summary.notRecorded, 2); // Lyra et Bob, jamais le bot
  assert.deepEqual(await readdir(path.join(session.dir, 'audio')), ['gaetan']);
});

test('session.json dit combien de personnes ne sont pas enregistrées, et qui garde son audio', async () => {
  const { session, connection } = await startScene({ keepAudio: true });
  await connection.say('gaetan');
  await session.stop('command');

  const saved = await readSessionFile(session);
  assert.deepEqual(saved.participants, { gaetan: 'Gaetan' });
  assert.equal(saved.not_recorded, 2);
  assert.equal(saved.keep_audio, true);
  assert.deepEqual(saved.keep_audio_users, ['gaetan']);
});

test("une personne arrivée en cours de route compte parmi les non-enregistrés", async () => {
  const { session, connection } = await startScene();
  await connection.say('gaetan');
  session.noteMember('zed'); // arrivée après le lancement, sans répondre

  const summary = await session.stop('command');
  assert.equal(summary.notRecorded, 3);
});

test("un joueur qui se rétracte est effacé de la partie, et n'est plus écouté", async () => {
  const { session, connection, consents } = await startScene();
  await consents.set('bob', 'Bob', { record: true, keepAudio: false }, 'test');
  await connection.say('gaetan');
  await connection.say('bob');
  await waitForFile(path.join(session.dir, 'audio', 'bob'));

  await consents.set('bob', 'Bob', { record: false, keepAudio: false }, 'test');
  await session.revoke('bob');
  assert.equal(await exists(path.join(session.dir, 'audio', 'bob')), false);
  assert.equal(await connection.say('bob'), false);

  const summary = await session.stop('command');
  assert.deepEqual(summary.participantNames, ['Gaetan']);
  assert.equal(summary.notRecorded, 2); // Lyra, et Bob qui s'est rétracté
  assert.deepEqual((await readSessionFile(session)).participants, { gaetan: 'Gaetan' });
});

test('le retrait interrompt une prise de parole en cours', async () => {
  const { session, connection, consents } = await startScene();
  connection.receiver.speaking.emit('start', 'gaetan');
  connection.receiver.subscriptions.get('gaetan')?.write(OPUS_SILENCE_FRAME);

  await consents.set('gaetan', 'Gaetan', { record: false, keepAudio: false }, 'test');
  await session.revoke('gaetan');

  assert.equal(connection.receiver.subscriptions.has('gaetan'), false);
  assert.equal(await exists(path.join(session.dir, 'audio', 'gaetan')), false);
});

test("filet de sécurité : la voix d'un joueur qui n'est plus d'accord n'est jamais sauvegardée", async () => {
  const { session, connection, consents } = await startScene();
  await connection.say('gaetan');
  // Refus enregistré sans passer par revoke (par exemple depuis un autre serveur)
  await consents.set('gaetan', 'Gaetan', { record: false, keepAudio: false }, 'test');

  const summary = await session.stop('command');
  assert.equal(summary.segmentCount, 0);
  assert.equal(summary.saved, false);
  assert.equal(await exists(session.dir), false); // personne d'enregistré : rien n'est gardé
});
