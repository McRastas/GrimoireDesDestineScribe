import assert from 'node:assert/strict';
import { mkdtemp } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';

import { MessageFlags } from 'discord.js';

import { CONSENT_BUTTON_PREFIX, consentButtons } from '../src/commands/buttons.js';
import { commandDefinitions, createCommandHandler } from '../src/commands/index.js';
import { describeConsent, formatAnnouncement, formatDuration } from '../src/commands/messages.js';
import { ConsentRegistry } from '../src/consent/registry.js';

/** Configuration minimale pour créer l'aiguillage des commandes */
const CONFIG = /** @type {import('../src/config.js').Config} */ ({
  token: '',
  guildId: null,
  allowedRoleId: null,
  dataDir: '',
  inactivityMs: 30 * 60_000,
  segmentSilenceMs: 1000,
  ownerGraceMs: 60_000,
  keepAllAudio: false,
  narrationEnabled: false,
});

async function handlerWithEmptyConsents() {
  const consents = await ConsentRegistry.load(await mkdtemp(path.join(tmpdir(), 'scribe-cmd-')));
  return { consents, handler: createCommandHandler(CONFIG, consents) };
}

/**
 * Faux clic sur un bouton : garde la trace des réponses du Scribe.
 * @param {string} action
 */
function click(action) {
  /** @type {any[]} */
  const replies = [];
  const interaction = /** @type {any} */ ({
    customId: `${CONSENT_BUTTON_PREFIX}${action}`,
    guildId: '1',
    user: { id: 'lyra', displayName: 'Lyra' },
    inCachedGuild: () => false,
    deferReply: async (/** @type {any} */ options) => replies.push({ deferred: options }),
    editReply: async (/** @type {any} */ payload) => replies.push(payload),
  });
  return { interaction, replies };
}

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

test('les cinq commandes sont déclarées à Discord', () => {
  assert.deepEqual(
    commandDefinitions.map((c) => c.toJSON().name),
    ['ecoute-debut', 'ecoute-fin', 'ecoute-statut', 'ecoute-accord', 'ecoute-aide'],
  );
});

test("/ecoute-statut sans écoute en cours répond, en privé", async () => {
  const { handler } = await handlerWithEmptyConsents();
  /** @type {any[]} */
  const replies = [];
  await handler.handle(
    /** @type {any} */ ({
      commandName: 'ecoute-statut',
      guildId: '1',
      inCachedGuild: () => true,
      reply: async (/** @type {any} */ payload) => replies.push(payload),
    }),
  );
  assert.match(replies[0].content, /Je n'écoute aucun salon/);
  assert.equal(replies[0].flags, MessageFlags.Ephemeral);
});

test('« Je refuse » est enregistré, et la réponse reste privée', async () => {
  const { consents, handler } = await handlerWithEmptyConsents();
  const { interaction, replies } = click('non');

  await handler.handleButton(interaction);

  assert.equal(consents.get('lyra')?.record, false);
  assert.equal(replies[0].deferred.flags, MessageFlags.Ephemeral);
  assert.match(replies[1].content, /ignore ton micro/);
});

test("« J'accepte » puis « Garder aussi mon audio »", async () => {
  const { consents, handler } = await handlerWithEmptyConsents();

  await handler.handleButton(click('oui').interaction);
  assert.equal(consents.allowsRecording('lyra'), true);
  assert.equal(consents.allowsKeepingAudio('lyra'), false); // pas sans le demander

  await handler.handleButton(click('audio-oui').interaction);
  assert.equal(consents.allowsKeepingAudio('lyra'), true);
});

test("garder son audio sans avoir accepté l'enregistrement n'a pas de sens", async () => {
  const { consents, handler } = await handlerWithEmptyConsents();
  const { interaction, replies } = click('audio-oui');

  await handler.handleButton(interaction);

  assert.equal(consents.get('lyra'), undefined);
  assert.match(replies[1].content, /Accepte d'abord/);
});
