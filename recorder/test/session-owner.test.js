import assert from 'node:assert/strict';
import { mkdtemp } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, mock, test } from 'node:test';

import { RecordingSession } from '../src/recording/session.js';

beforeEach(() => mock.timers.enable({ apis: ['setTimeout'] }));
afterEach(() => mock.timers.reset());

/** Session réelle, sans connexion Discord (start() n'est pas appelé). */
async function makeSession() {
  const dataDir = await mkdtemp(path.join(tmpdir(), 'scribe-'));
  /** @type {(summary: import('../src/recording/session.js').SessionSummary) => void} */
  let resolveEnd = () => {};
  const ended = new Promise((resolve) => (resolveEnd = resolve));
  const session = new RecordingSession({
    channel: /** @type {any} */ ({ id: 'taverne', name: 'Taverne', guild: { id: '1', members: { cache: new Map() } } }),
    textChannelId: 'texte',
    startedBy: 'gaetan',
    startedByName: 'Gaetan',
    consents: { allowsRecording: () => true, allowsKeepingAudio: () => false },
    config: { dataDir, inactivityMs: 30 * 60_000, segmentSilenceMs: 1000, ownerGraceMs: 60_000, keepAllAudio: false, narrationEnabled: false, token: '', guildId: null, allowedRoleId: null },
    onEnd: (_session, summary) => resolveEnd(summary),
  });
  return { session, ended };
}

test('le lanceur quitte le salon : arrêt après 60 s, raison « owner-left »', async () => {
  const { session, ended } = await makeSession();

  session.ownerMoved(null); // parti
  mock.timers.tick(59_000);
  assert.equal(session.isStopping, false);
  mock.timers.tick(1_000);

  const summary = await ended;
  assert.equal(summary.reason, 'owner-left');
});

test('le lanceur passe dans un autre salon puis revient : l\'écoute continue', async () => {
  const { session } = await makeSession();

  session.ownerMoved('autre-salon');
  mock.timers.tick(30_000);
  session.ownerMoved('taverne');
  mock.timers.tick(120_000);

  assert.equal(session.isStopping, false);
});

test('se couper le micro ne compte pas comme un départ', async () => {
  const { session } = await makeSession();

  session.ownerMoved('taverne'); // événement vocal, mais toujours dans le salon
  mock.timers.tick(120_000);

  assert.equal(session.isStopping, false);
});

test('le choix de conserver l\'audio est porté par la session', async () => {
  const { session } = await makeSession();
  assert.equal(session.keepAudio, false); // par défaut : supprimé après transcription
});
