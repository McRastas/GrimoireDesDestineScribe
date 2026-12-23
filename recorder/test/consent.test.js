import assert from 'node:assert/strict';
import { mkdtemp, readFile, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';

import { CONSENT_FILE, ConsentRegistry } from '../src/consent/registry.js';

async function emptyDataDir() {
  return mkdtemp(path.join(tmpdir(), 'scribe-accords-'));
}

test("sans fichier d'accords, personne n'est enregistré", async () => {
  const registry = await ConsentRegistry.load(await emptyDataDir());
  assert.equal(registry.get('lyra'), undefined);
  assert.equal(registry.allowsRecording('lyra'), false);
  assert.equal(registry.allowsKeepingAudio('lyra'), false);
});

test('un choix est enregistré, daté et relu au redémarrage', async () => {
  const dataDir = await emptyDataDir();
  const registry = await ConsentRegistry.load(dataDir);

  await registry.set('lyra', 'Lyra', { record: true, keepAudio: false }, 'bouton');
  await registry.set('lyra', 'Lyra', { record: true, keepAudio: true }, 'bouton');

  const reloaded = await ConsentRegistry.load(dataDir);
  assert.equal(reloaded.allowsRecording('lyra'), true);
  assert.equal(reloaded.allowsKeepingAudio('lyra'), true);
  const record = reloaded.get('lyra');
  assert.equal(record?.name, 'Lyra');
  // L'historique garde chaque changement : c'est la preuve que l'accord a été donné
  assert.equal(record?.history.length, 2);
  assert.deepEqual(
    record?.history.map(({ record: r, keep_audio: k, via }) => ({ r, k, via })),
    [
      { r: true, k: false, via: 'bouton' },
      { r: true, k: true, via: 'bouton' },
    ],
  );
  assert.ok(!Number.isNaN(Date.parse(record?.history[0].at ?? '')));

  const raw = JSON.parse(await readFile(path.join(dataDir, CONSENT_FILE), 'utf8'));
  assert.equal(raw.schema_version, 1);
});

test("garder l'audio suppose d'accepter l'enregistrement", async () => {
  const registry = await ConsentRegistry.load(await emptyDataDir());
  await registry.set('bob', 'Bob', { record: false, keepAudio: true }, 'bouton');
  assert.equal(registry.get('bob')?.keep_audio, false);
  assert.equal(registry.allowsKeepingAudio('bob'), false);
});

test('un refus vaut tout de suite, avant même la fin de l\'écriture du fichier', async () => {
  const registry = await ConsentRegistry.load(await emptyDataDir());
  await registry.set('lyra', 'Lyra', { record: true, keepAudio: false }, 'bouton');

  const writing = registry.set('lyra', 'Lyra', { record: false, keepAudio: false }, 'bouton');
  assert.equal(registry.allowsRecording('lyra'), false);
  await writing;
});

test('des choix simultanés sont tous gardés', async () => {
  const dataDir = await emptyDataDir();
  const registry = await ConsentRegistry.load(dataDir);

  await Promise.all(
    ['a', 'b', 'c', 'd'].map((id) => registry.set(id, id.toUpperCase(), { record: true, keepAudio: false }, 'bouton')),
  );

  const reloaded = await ConsentRegistry.load(dataDir);
  for (const id of ['a', 'b', 'c', 'd']) assert.equal(reloaded.allowsRecording(id), true);
});

test("un fichier d'accords illisible arrête le démarrage", async () => {
  const dataDir = await emptyDataDir();
  await writeFile(path.join(dataDir, CONSENT_FILE), '{ pas du json', 'utf8');
  await assert.rejects(ConsentRegistry.load(dataDir), /illisible/);
});

test('une version de format inconnue arrête le démarrage', async () => {
  const dataDir = await emptyDataDir();
  await writeFile(path.join(dataDir, CONSENT_FILE), JSON.stringify({ schema_version: 99, users: {} }), 'utf8');
  await assert.rejects(ConsentRegistry.load(dataDir), /version de format 99/);
});
