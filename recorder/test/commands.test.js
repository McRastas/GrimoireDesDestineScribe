import assert from 'node:assert/strict';
import { test } from 'node:test';

import { commandDefinitions, formatDuration } from '../src/commands.js';

test('/ecoute-debut propose l\'option facultative « conserver »', () => {
  const start = commandDefinitions.map((c) => c.toJSON()).find((c) => c.name === 'ecoute-debut');
  assert.ok(start);
  const [option] = start.options ?? [];
  assert.equal(option.name, 'conserver');
  assert.equal(option.type, 5); // booléen
  assert.notEqual(option.required, true);
  assert.ok(option.description.length <= 100, 'limite de Discord : 100 caractères');
});

test('durées lisibles', () => {
  assert.equal(formatDuration(30_000), "moins d'une minute");
  assert.equal(formatDuration(45 * 60_000), '45 min');
  assert.equal(formatDuration(2 * 3_600_000), '2 h');
  assert.equal(formatDuration(3 * 3_600_000 + 5 * 60_000), '3 h 05 min');
});
