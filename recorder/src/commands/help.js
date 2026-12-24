/**
 * /ecoute-aide : ce que fait le Scribe, ce qu'il ne fait jamais, et comment chacun garde
 * la main sur sa voix. Le texte suit la configuration : avec un modèle de langage local
 * (SCRIBE_NARRATION_URL), la chronique publiée est un récit, et l'aide le dit.
 *
 * Un accord n'est vraiment libre que s'il est éclairé : cette aide dit tout, simplement,
 * avant de cliquer sur « J'accepte ». Par défaut, seul celui qui tape la commande la voit,
 * avec son propre choix et les boutons pour répondre. Avec partager:True, le meneur la
 * montre à toute la table, sans afficher le choix de personne.
 *
 * Le texte vient de helpEmbed(), une fonction pure : les tests vérifient ses promesses et
 * qu'il tient dans les limites de Discord. Chaque promesse renvoie, en commentaire, au code
 * qui la tient : si ce code change, l'aide change avec lui.
 */

import {
  EmbedBuilder,
  InteractionContextType,
  MessageFlags,
  SlashCommandBuilder,
  roleMention,
} from 'discord.js';

import { consentButtons } from './buttons.js';
import { describeConsent } from './messages.js';

/** Code source public : chacun peut vérifier que le Scribe fait ce qu'il dit. */
export const SOURCE_URL = 'https://github.com/McRastas/GrimoireDesDestineScribe';

// Bleu : couleur neutre, ni alarme ni publicité
const HELP_COLOR = 0x3b82f6;

/** Définition envoyée à Discord : nom, description, option « partager ». */
export const data = new SlashCommandBuilder()
  .setName('ecoute-aide')
  .setDescription("Ce que fait le Scribe, ce qu'il ne fait jamais, et comment garder la main sur ta voix")
  .setContexts(InteractionContextType.Guild)
  .addBooleanOption((option) =>
    option.setName('partager').setDescription("Montrer l'aide à tout le salon (sinon, toi seul la vois)"),
  );

/**
 * @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction
 * @param {import('./index.js').CommandContext} context
 */
export async function execute(interaction, { config, consents }) {
  const embeds = [helpEmbed(config)];
  // Les boutons, ici comme sous l'annonce : chaque clic reste privé (voir consent.js)
  const components = [consentButtons()];
  if (interaction.options.getBoolean('partager')) {
    await interaction.reply({ embeds, components, allowedMentions: { parse: [] } });
    return;
  }
  await interaction.reply({
    content: `${describeConsent(consents.get(interaction.user.id))}\nTu peux répondre ou changer d'avis avec les boutons sous l'aide.`,
    embeds,
    components,
    flags: MessageFlags.Ephemeral,
  });
}

/**
 * L'aide, avec les réglages de ce Scribe (durées, rôle, récit, mode de dépannage).
 * @param {import('../config.js').Config} config
 */
export function helpEmbed(config) {
  const role = config.allowedRoleId ? ` (réservé au rôle ${roleMention(config.allowedRoleId)})` : '';
  const grace = plural(config.ownerGraceMs / 1000, 'seconde');
  const inactivity = plural(config.inactivityMs / 60_000, 'minute');
  const story = config.narrationEnabled;

  return new EmbedBuilder()
    .setColor(HELP_COLOR)
    .setTitle('📜 Le Scribe, en clair')
    .setDescription(
      'Le Scribe écoute les parties de jeu de rôle dans un salon vocal et publie, la nuit ' +
        'suivante, une **chronique écrite** : qui a dit quoi, et à quelle heure. Le meneur ' +
        "n'oublie aucun détail, et les absents peuvent rattraper la partie.",
    )
    .addFields(
      {
        name: '🎙️ Pendant la partie',
        value: bullets([
          `Un joueur lance l'écoute avec \`/ecoute-debut\` depuis son salon vocal${role}. ` +
            "Le Scribe l'annonce publiquement et demande l'accord de chacun.",
          // recording/session.js : un fichier Ogg par prise de parole et par personne
          "Seules les voix de ceux qui ont cliqué sur **J'accepte** sont enregistrées : " +
            'un petit fichier audio par prise de parole.',
          // stop.js, recording/ownership.js, recording/session.js (inactivité)
          `L'écoute s'arrête avec \`/ecoute-fin\`, quand celui qui l'a lancée quitte le salon ` +
            `(après ${grace}), ou après ${inactivity} sans personne qui parle.`,
        ]),
      },
      {
        name: '🌙 La nuit suivante',
        value: bullets([
          // transcriber/ : Whisper tourne sur la machine, sans service en ligne ; le modèle de
          // langage aussi, sur le réseau local (narration/client.py refuse toute autre adresse)
          story
            ? "La reconnaissance vocale (Whisper), puis un modèle de langage qui écrit le récit, " +
              "tournent **sur les machines de l'organisateur** : aucun service en ligne, aucune " +
              'intelligence artificielle sur internet ne reçoit les enregistrements ni leur texte.'
            : "La reconnaissance vocale (Whisper) tourne **sur la machine de l'organisateur qui " +
              "héberge le Scribe** : aucun service en ligne, aucune intelligence artificielle sur " +
              'internet ne reçoit les enregistrements.',
          story
            ? 'La chronique publiée est un **récit** de la partie, scène par scène : le hors-jeu ' +
              "personnel n'y figure pas. La transcription complète reste sur la machine, jamais publiée."
            : 'La chronique, du texte seulement, est publiée dans le salon des chroniques.',
          // transcriber : SCRIBE_KEEP_AUDIO, réglage de dépannage partagé dans le .env
          config.keepAllAudio
            ? "⚠️ **Mode de dépannage actif** : l'audio de tous les joueurs enregistrés est " +
              'gardé après la transcription.'
            : "Les fichiers audio sont ensuite supprimés, sauf celui des joueurs qui ont accepté " +
              "qu'on le garde, quand le meneur l'a demandé (`/ecoute-debut conserver`).",
        ]),
      },
      {
        name: '🔒 Ce que le Scribe ne fait jamais',
        value: bullets([
          // recording/session.js : #recordSegment ne s'abonne qu'au flux des joueurs d'accord
          "Enregistrer quelqu'un qui n'a pas dit oui : sans réponse, rien n'est reçu ni écrit.",
          // start.js : l'annonce est la réponse publique à /ecoute-debut
          "Écouter en cachette : chaque écoute est annoncée là où elle est lancée, avec la " +
            'liste des enregistrés.',
          // index.js : intentions Guilds et GuildVoiceStates seulement
          "Lire les salons écrits ou les messages privés : il n'y a pas accès.",
          // recording/session.js : Discord envoie un flux séparé par personne
          "Reconnaître les voix ou analyser ta façon de parler : c'est Discord qui lui dit qui parle.",
          'Publier ou partager ta voix : seule la chronique écrite est publiée.',
          // messages.js : formatAnnouncement ne donne que le nombre des non-enregistrés
          'Nommer ceux qui refusent : seul leur nombre apparaît.',
        ]),
      },
      {
        name: '✋ Tes choix, à tout moment',
        value: bullets([
          "`/ecoute-accord` montre ton choix et permet de le changer. Personne d'autre ne voit ta réponse.",
          // consent/registry.js : accords.json, un choix par joueur pour tous les serveurs
          'Ton choix vaut pour les prochaines parties, sur tous les serveurs où se trouve le Scribe.',
          // consent.js (« non ») et transcriber/storage/consents.py
          'Refuser en cours de partie efface tout ce que tu as dit depuis son début. Les parties ' +
            "pas encore retranscrites n'auront pas ta voix, et ton audio conservé est supprimé la nuit suivante.",
          'Les chroniques déjà publiées ne changent pas : demande au meneur de retirer un passage.',
          "Garder ton audio est un second choix, proposé seulement si tu acceptes d'être enregistré.",
          "Moins de 18 ans : l'accord doit venir de tes parents, à voir avec le meneur avant de répondre.",
        ]),
      },
      {
        name: '⚠️ Les limites',
        value: bullets([
          ...(story
            ? [
                'Le récit est écrit par un modèle de langage : il peut se tromper, résumer trop ' +
                  'vite ou mal attribuer une réplique. Chaque scène porte ses heures, pour vérifier.',
              ]
            : []),
          'La chronique est un aide-mémoire, pas un procès-verbal : la reconnaissance vocale se ' +
            'trompe, surtout sur les noms propres et quand plusieurs personnes parlent en même temps.',
          story
            ? "Tout ce qui est dit pendant l'écoute est retranscrit sur la machine, hors-jeu " +
              'compris ; le récit publié laisse de côté le hors-jeu personnel.'
            : "Tout ce qui est dit pendant l'écoute est retranscrit, hors-jeu et apartés compris : " +
              "le tri entre jeu et hors-jeu n'est pas fait.",
          // transcriber/transcription/cleanup.py : phrases inventées signalées, jamais mêlées au texte
          'Whisper « entend » parfois des phrases dans le silence : elles sont signalées et écartées.',
          // transcriber/chronicle/timing.py
          'Les heures sont justes à quelques dixièmes de seconde ; les heures douteuses sont signalées.',
        ]),
      },
      {
        name: '🗂️ Où sont tes données',
        value: bullets([
          story
            ? "Sur les machines de l'organisateur : les fichiers audio jusqu'à la transcription " +
              "(plus longtemps si tu as accepté qu'on les garde), la transcription complète, jamais " +
              "publiée (effacée si tu retires ton accord), et l'historique daté de tes choix, qui " +
              'prouve ton accord.'
            : "Sur la machine de l'organisateur : les fichiers audio jusqu'à la transcription (plus " +
              "longtemps si tu as accepté qu'on les garde), une transcription brute jamais publiée " +
              "(effacée si tu retires ton accord), et l'historique daté de tes choix, qui prouve ton accord.",
          'La chronique reste lisible par tous ceux qui ont accès au salon des chroniques.',
          `Le code du Scribe est public : chacun peut vérifier qu'il fait ce qu'il dit, sur [GitHub](${SOURCE_URL}).`,
        ]),
      },
    )
    .setFooter({ text: '/ecoute-aide partager:True montre cette aide à toute la table.' });
}

/**
 * Une liste à puces Discord.
 * @param {string[]} items
 */
function bullets(items) {
  return items.map((item) => `- ${item}`).join('\n');
}

/**
 * « 1 minute », « 30 minutes ».
 * @param {number} count
 * @param {string} unit  au singulier
 */
function plural(count, unit) {
  return `${count} ${unit}${count > 1 ? 's' : ''}`;
}
