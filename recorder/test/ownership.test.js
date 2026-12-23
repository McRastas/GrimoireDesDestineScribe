import assert from 'node:assert/strict';
import { afterEach, beforeEach, mock, test } from 'node:test';

import { OwnerWatch, canStopSession } from '../src/recording/ownership.js';

test('seul le propriétaire, ou un modérateur, peut arrêter l\'écoute', () => {
  assert.equal(canStopSession({ userId: 'gaetan', ownerId: 'gaetan', canMoveMembers: false }), true);
  assert.equal(canStopSession({ userId: 'lyra', ownerId: 'gaetan', canMoveMembers: false }), false);
  assert.equal(canStopSession({ userId: 'modo', ownerId: 'gaetan', canMoveMembers: true }), true);
});

beforeEach(() => mock.timers.enable({ apis: ['setTimeout'] }));
afterEach(() => mock.timers.reset());

function watch() {
  let gone = 0;
  const ownerWatch = new OwnerWatch({ graceMs: 60_000, onGone: () => (gone += 1) });
  return { ownerWatch, goneCount: () => gone };
}

test('le propriétaire part pour de bon : arrêt après le délai de grâce', () => {
  const { ownerWatch, goneCount } = watch();
  ownerWatch.left();
  assert.equal(ownerWatch.isAway, true);
  mock.timers.tick(59_999);
  assert.equal(goneCount(), 0);
  mock.timers.tick(1);
  assert.equal(goneCount(), 1);
  assert.equal(ownerWatch.isAway, false);
});

test('simple déconnexion : le propriétaire revient à temps, l\'écoute continue', () => {
  const { ownerWatch, goneCount } = watch();
  ownerWatch.left();
  mock.timers.tick(10_000);
  ownerWatch.returned();
  mock.timers.tick(120_000);
  assert.equal(goneCount(), 0);
  assert.equal(ownerWatch.isAway, false);
});

test('plusieurs départs signalés : le délai n\'est pas relancé à chaque fois', () => {
  // Couper son micro ou changer de salon génère plusieurs événements de suite
  const { ownerWatch, goneCount } = watch();
  ownerWatch.left();
  mock.timers.tick(40_000);
  ownerWatch.left();
  mock.timers.tick(20_000);
  assert.equal(goneCount(), 1);
});

test('une écoute arrêtée autrement ne déclenche plus rien', () => {
  const { ownerWatch, goneCount } = watch();
  ownerWatch.left();
  ownerWatch.dispose();
  mock.timers.tick(120_000);
  assert.equal(goneCount(), 0);
});
