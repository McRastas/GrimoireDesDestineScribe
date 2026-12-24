import assert from 'node:assert/strict';
import { mkdtemp } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';

import { MessageFlags } from 'discord.js';

import { CONSENT_BUTTON_PREFIX } from '../src/commands/buttons.js';
import { SOURCE_URL, helpEmbed } from '../src/commands/help.js';
import { commandDefinitions, createCommandHandler } from '../src/commands/index.js';
import { ConsentRegistry } from '../src/consent/registry.js';

/** Configuration par défaut du Scribe */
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

/** Tout le texte de l'aide, rubriques comprises. */
function helpText(config = CONFIG) {
  const { title = '', description = '', fields = [], footer } = helpEmbed(config).toJSON();
  return [title, description, ...fields.flatMap((field) => [field.name, field.value]), footer?.text ?? ''].join('\n');
}

/**
 * Tape /ecoute-aide et renvoie la réponse du Scribe.
 * @param {boolean | null} share  option « partager »
 */
async function askForHelp(share) {
  const consents = await ConsentRegistry.load(await mkdtemp(path.join(tmpdir(), 'scribe-aide-')));
  await consents.set('lyra', 'Lyra', { record: false, keepAudio: false }, 'bouton');
  /** @type {any[]} */
  const replies = [];
  await createCommandHandler(CONFIG, consents).handle(
    /** @type {any} */ ({
      commandName: 'ecoute-aide',
      guildId: '1',
      user: { id: 'lyra' },
      inCachedGuild: () => true,
      options: { getBoolean: (/** @type {string} */ name) => (name === 'partager' ? share : null) },
      reply: async (/** @type {any} */ payload) => replies.push(payload),
    }),
  );
  return replies[0];
}

test("/ecoute-aide est déclarée, avec l'option facultative « partager »", () => {
  const help = commandDefinitions.map((c) => c.toJSON()).find((c) => c.name === 'ecoute-aide');
  assert.ok(help);
  assert.ok(help.description.length <= 100, 'limite de Discord : 100 caractères');
  const [option] = help.options ?? [];
  assert.equal(option.name, 'partager');
  assert.equal(option.type, 5); // booléen
  assert.notEqual(option.required, true);
  assert.ok(option.description.length <= 100);
});

test("l'aide tient dans les limites de Discord", () => {
  const everything = { ...CONFIG, allowedRoleId: '123456789012345678', keepAllAudio: true, narrationEnabled: true };
  for (const config of [CONFIG, everything]) {
    const embed = helpEmbed(config).toJSON();
    const fields = embed.fields ?? [];
    assert.ok((embed.title ?? '').length <= 256);
    assert.ok((embed.description ?? '').length <= 4096);
    assert.ok(fields.length <= 25);
    for (const field of fields) {
      assert.ok(field.name.length <= 256, field.name);
      assert.ok(field.value.length <= 1024, `${field.name} : ${field.value.length} caractères`);
    }
    // Discord refuse un message dont les encadrés dépassent 6 000 caractères en tout
    assert.ok(helpText(config).length <= 6000);
  }
});

test("l'aide fait les promesses qui rassurent, et dit ses limites", () => {
  const text = helpText();
  assert.match(text, /sans réponse, rien n'est reçu ni écrit/);
  assert.match(text, /aucun service en ligne/);
  assert.match(text, /Lire les salons écrits ou les messages privés/);
  assert.match(text, /seul leur nombre apparaît/);
  assert.match(text, /`\/ecoute-accord` montre ton choix et permet de le changer/);
  assert.match(text, /Les chroniques déjà publiées ne changent pas/);
  assert.match(text, /l'accord doit venir de tes parents/);
  assert.match(text, /hors-jeu et apartés compris/);
  assert.ok(text.includes(SOURCE_URL));
});

test("l'aide reprend les réglages de ce Scribe", () => {
  const usual = helpText();
  assert.match(usual, /après 60 secondes\), ou après 30 minutes sans personne qui parle/);
  assert.match(usual, /Les fichiers audio sont ensuite supprimés/);
  assert.doesNotMatch(usual, /réservé au rôle/);

  const custom = helpText({ ...CONFIG, inactivityMs: 60_000, allowedRoleId: '42', keepAllAudio: true });
  assert.match(custom, /après 1 minute sans personne qui parle/);
  assert.match(custom, /réservé au rôle <@&42>/);
  // Réglage de dépannage : l'aide ne promet plus la suppression de l'audio
  assert.match(custom, /Mode de dépannage actif/);
  assert.doesNotMatch(custom, /Les fichiers audio sont ensuite supprimés/);
});

test("avec le récit, l'aide explique ce qui est publié et ce qui ne l'est pas", () => {
  const plain = helpText();
  assert.match(plain, /La chronique, du texte seulement/);
  assert.doesNotMatch(plain, /modèle de langage/);

  const story = helpText({ ...CONFIG, narrationEnabled: true });
  assert.match(story, /un modèle de langage qui écrit le récit, tournent \*\*sur les machines de l'organisateur\*\*/);
  assert.match(story, /ne reçoit les enregistrements ni leur texte/);
  assert.match(story, /le hors-jeu personnel n'y figure pas/);
  assert.match(story, /La transcription complète reste sur la machine, jamais publiée/);
  assert.match(story, /Le récit est écrit par un modèle de langage : il peut se tromper/);
});

test('en privé, chacun voit son propre choix et les boutons pour répondre', async () => {
  const reply = await askForHelp(null);
  assert.equal(reply.flags, MessageFlags.Ephemeral);
  assert.match(reply.content, /Tu as refusé/);
  assert.equal(reply.embeds.length, 1);
  const buttons = reply.components[0].toJSON().components.map((/** @type {any} */ b) => b.custom_id);
  assert.deepEqual(buttons, [`${CONSENT_BUTTON_PREFIX}oui`, `${CONSENT_BUTTON_PREFIX}non`]);
});

test('partager:True montre l\'aide à toute la table, sans le choix de personne', async () => {
  const reply = await askForHelp(true);
  assert.equal(reply.flags, undefined); // visible par tous
  assert.equal(reply.content, undefined);
  assert.equal(reply.embeds.length, 1);
  assert.deepEqual(reply.allowedMentions, { parse: [] });
});
