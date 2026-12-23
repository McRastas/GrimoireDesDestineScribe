import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  CONSENT_BUTTON_PREFIX,
  commandDefinitions,
  consentButtons,
  describeConsent,
  formatAnnouncement,
  formatDuration,
} from '../src/commands.js';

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

test('/ecoute-accord existe et ne fonctionne que sur un serveur', () => {
  const consent = commandDefinitions.map((c) => c.toJSON()).find((c) => c.name === 'ecoute-accord');
  assert.ok(consent);
  assert.deepEqual(consent.contexts, [0]); // 0 : serveur
});

/** @param {Partial<Parameters<typeof formatAnnouncement>[0]>} overrides */
function announcement(overrides = {}) {
  return formatAnnouncement({
    channelId: '42',
    launcherName: 'Gaetan',
    keepAudio: false,
    recordedNames: ['Gaetan', 'Lyra'],
    notRecordedCount: 0,
    inactivityMinutes: 30,
    ...overrides,
  });
}

test("l'annonce rappelle que, sans réponse, personne n'est enregistré", () => {
  const text = announcement();
  assert.match(text, /sans réponse, ta voix n'est pas enregistrée/);
  assert.match(text, /Enregistrés : Gaetan, Lyra/);
  assert.doesNotMatch(text, /Non enregistrés/);
});

test("l'annonce compte les refus sans jamais les nommer", () => {
  const two = announcement({ notRecordedCount: 2 });
  assert.match(two, /Non enregistrés : 2 personnes/);
  assert.match(announcement({ notRecordedCount: 1 }), /Non enregistrés : 1 personne$/m);
  assert.match(announcement({ recordedNames: [] }), /Enregistrés : personne pour l'instant/);
});

test("l'annonce précise que l'audio n'est conservé que pour ceux qui l'acceptent", () => {
  assert.match(announcement({ keepAudio: true }), /conserver l'audio\*\* de cette partie, seulement pour ceux qui l'acceptent/);
  assert.match(announcement({ keepAudio: false }), /supprimés après la transcription/);
});

test("un pseudo ne peut pas casser la mise en forme de l'annonce", () => {
  assert.match(announcement({ recordedNames: ['**Zed**'] }), /Enregistrés : \\\*\\\*Zed\\\*\\\*/);
});

test("chaque joueur peut relire son choix", () => {
  assert.match(describeConsent(undefined), /pas encore répondu/);
  assert.match(describeConsent({ name: 'L', record: false, keep_audio: false, history: [] }), /refusé/);
  assert.match(describeConsent({ name: 'L', record: true, keep_audio: false, history: [] }), /supprimé après la transcription/);
  assert.match(describeConsent({ name: 'L', record: true, keep_audio: true, history: [] }), /garde ton audio/);
});

test('les deux boutons de la demande ont la même couleur : aucun choix mis en avant', () => {
  const [accept, refuse] = consentButtons().toJSON().components;
  assert.equal(accept.custom_id, `${CONSENT_BUTTON_PREFIX}oui`);
  assert.equal(refuse.custom_id, `${CONSENT_BUTTON_PREFIX}non`);
  assert.equal(accept.style, refuse.style);
});
