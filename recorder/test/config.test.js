import assert from 'node:assert/strict';
import { test } from 'node:test';

import { loadConfig } from '../src/config.js';

/**
 * Charge la configuration avec ces variables d'environnement, le temps de l'appel.
 * @param {Record<string, string>} env
 */
function configWith(env) {
  const saved = { ...process.env };
  try {
    process.env = { DISCORD_TOKEN: 'jeton', ...env };
    return loadConfig();
  } finally {
    process.env = saved;
  }
}

test('le récit est activé dès que SCRIBE_NARRATION_URL est renseignée', () => {
  assert.equal(configWith({}).narrationEnabled, false);
  assert.equal(configWith({ SCRIBE_NARRATION_URL: '  ' }).narrationEnabled, false);
  assert.equal(configWith({ SCRIBE_NARRATION_URL: 'http://192.168.1.20:1234/v1' }).narrationEnabled, true);
});

test("SCRIBE_KEEP_AUDIO se lit comme dans le transcripteur, faux par défaut", () => {
  assert.equal(configWith({}).keepAllAudio, false);
  assert.equal(configWith({ SCRIBE_KEEP_AUDIO: 'true' }).keepAllAudio, true);
  assert.equal(configWith({ SCRIBE_KEEP_AUDIO: ' Oui ' }).keepAllAudio, true);
  assert.equal(configWith({ SCRIBE_KEEP_AUDIO: 'false' }).keepAllAudio, false);
  assert.equal(configWith({ SCRIBE_KEEP_AUDIO: '' }).keepAllAudio, false);
  assert.throws(() => configWith({ SCRIBE_KEEP_AUDIO: 'peut-être' }), /SCRIBE_KEEP_AUDIO doit valoir true ou false/);
});
