import assert from 'node:assert/strict';
import { PassThrough, Writable } from 'node:stream';
import { test } from 'node:test';

import { opusPacketSamples } from '../src/recording/ogg-opus-writer.js';
import {
  OPUS_FRAME_MS,
  OPUS_SILENCE_FRAME,
  forwardWithPauses,
  silenceFramesForGap,
} from '../src/recording/pauses.js';

test('la trame de silence dure bien 20 ms', () => {
  assert.equal(opusPacketSamples(OPUS_SILENCE_FRAME), (48_000 * OPUS_FRAME_MS) / 1000);
});

test('rythme normal et gigue du réseau : rien à insérer', () => {
  for (const gap of [20, 25, 40, 60, 99]) {
    assert.equal(silenceFramesForGap(gap), 0, `écart de ${gap} ms`);
  }
});

test('une pause est rétablie à sa durée réelle', () => {
  assert.equal(silenceFramesForGap(100), 4); // 80 ms de silence + le paquet suivant
  assert.equal(silenceFramesForGap(300), 14); // pause courte entre deux phrases
  assert.equal(silenceFramesForGap(700), 34);
});

test('une pause ne dépasse jamais le seuil de fin de prise de parole', () => {
  assert.equal(silenceFramesForGap(5_000, { maxPauseMs: 1000 }), 49);
});

test('valeurs absurdes : rien à insérer', () => {
  assert.equal(silenceFramesForGap(Number.NaN), 0);
  assert.equal(silenceFramesForGap(-50), 0);
});

/** Lance forwardWithPauses avec une fausse horloge et renvoie ce qui a été écrit. */
async function simulate(arrivalsMs) {
  const source = new PassThrough({ objectMode: true });
  const written = [];
  const target = new Writable({
    objectMode: true,
    write(chunk, _encoding, callback) {
      written.push(chunk);
      callback();
    },
  });
  const finished = new Promise((resolve) => target.on('finish', resolve));

  let clock = 0;
  const forwarder = forwardWithPauses(source, target, { maxPauseMs: 1000, now: () => clock });
  arrivalsMs.forEach((at, index) => {
    clock = at;
    source.write(Buffer.from([0xfc, index])); // paquet de parole identifiable
  });
  source.destroy(); // comme la bibliothèque en fin de prise de parole
  await finished;
  return { written, inserted: forwarder.insertedFrames() };
}

test('flux complet : la pause de 300 ms est réinsérée, le reste est intact', async () => {
  // 3 paquets réguliers, une pause de 300 ms, puis 2 paquets
  const { written, inserted } = await simulate([0, 20, 40, 340, 360]);

  const speech = written.filter((packet) => !packet.equals(OPUS_SILENCE_FRAME));
  assert.deepEqual(
    speech.map((packet) => packet[1]),
    [0, 1, 2, 3, 4],
    'tous les paquets de parole, dans l\'ordre',
  );
  assert.equal(inserted, 14);
  // Les silences sont exactement à l'emplacement de la pause
  assert.ok(written.slice(3, 17).every((packet) => packet.equals(OPUS_SILENCE_FRAME)));
  // Durée totale = 340 ms de la première à la dernière arrivée + 20 ms du dernier paquet
  assert.equal(written.length * OPUS_FRAME_MS, 380);
});

test('flux complet : le fichier se termine même sans aucun paquet', async () => {
  const { written } = await simulate([]);
  assert.deepEqual(written, []);
});
