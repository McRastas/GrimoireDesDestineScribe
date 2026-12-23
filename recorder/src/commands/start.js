/**
 * /ecoute-debut : le Scribe rejoint le salon vocal de celui qui tape la commande.
 *
 * L'annonce est publique (tout le monde doit savoir que le salon est écouté) et porte la
 * demande d'accord. Celui qui lance l'écoute en devient responsable : lui seul peut
 * l'arrêter, et elle s'arrête s'il quitte le salon (voir recording/ownership.js).
 */

import { InteractionContextType, PermissionFlagsBits, SlashCommandBuilder, channelMention } from 'discord.js';

import { RecordingSession } from '../recording/session.js';
import { consentButtons } from './buttons.js';
import { formatSummary, replyError } from './messages.js';

/** Définition envoyée à Discord : nom, description, option « conserver ». */
export const data = new SlashCommandBuilder()
  .setName('ecoute-debut')
  .setDescription('Le Scribe rejoint ton salon vocal et retranscrit la partie')
  .setContexts(InteractionContextType.Guild)
  .addBooleanOption((option) =>
    option
      .setName('conserver')
      .setDescription("Garder l'enregistrement audio après la transcription (sinon il est supprimé)"),
  );

/**
 * @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction
 * @param {import('./index.js').CommandContext} context
 */
export async function execute(interaction, { config, consents, listening }) {
  // Avec SCRIBE_ROLE_ID, seul ce rôle peut lancer l'écoute
  if (config.allowedRoleId && !interaction.member.roles.cache.has(config.allowedRoleId)) {
    return replyError(interaction, "Tu n'as pas le rôle nécessaire pour lancer l'écoute.");
  }
  const voiceChannel = interaction.member.voice.channel;
  if (!voiceChannel) {
    return replyError(interaction, "Rejoins d'abord un salon vocal, puis relance la commande.");
  }
  const existing = listening.get(interaction.guildId);
  if (existing) {
    return replyError(
      interaction,
      `**${existing.startedByName}** a déjà lancé l'écoute dans ${channelMention(existing.currentChannelId)}. ` +
        "Elle s'arrêtera quand il utilisera `/ecoute-fin` ou quittera le salon vocal.",
    );
  }
  const me = interaction.guild.members.me;
  if (!me || !voiceChannel.permissionsFor(me).has([PermissionFlagsBits.ViewChannel, PermissionFlagsBits.Connect])) {
    return replyError(interaction, `Je n'ai pas la permission de rejoindre ${channelMention(voiceChannel.id)}.`);
  }

  const keepAudio = interaction.options.getBoolean('conserver') ?? false;
  const session = new RecordingSession({
    keepAudio,
    consents,
    channel: voiceChannel,
    textChannelId: interaction.channelId,
    startedBy: interaction.user.id,
    startedByName: interaction.member.displayName,
    config,
    onEnd: async (ended, summary) => {
      listening.remove(ended);
      // Arrêt par /ecoute-fin : c'est la commande qui répond (voir stop.js)
      if (summary.reason === 'command') return;
      const channel = await interaction.client.channels.fetch(ended.textChannelId).catch(() => null);
      if (channel?.isSendable()) {
        await channel.send({ content: formatSummary(summary, ended, config), allowedMentions: { parse: [] } });
      }
    },
  });
  // Inscrite avant toute attente : deux commandes simultanées ne lanceront pas deux sessions
  listening.add(session);

  // Réponse publique : tout le monde doit savoir que le salon est écouté
  await interaction.deferReply();
  try {
    // Lancer l'écoute vaut accord pour soi-même ; demander à conserver l'audio aussi
    const previous = consents.get(interaction.user.id);
    await consents.set(
      interaction.user.id,
      interaction.member.displayName,
      { record: true, keepAudio: keepAudio || (previous?.keep_audio ?? false) },
      "lancement de l'écoute",
    );
    await session.start();
  } catch (error) {
    listening.remove(session);
    console.error(error);
    await interaction.editReply(`❌ ${error instanceof Error ? error.message : String(error)}`);
    return;
  }

  const announcement = await interaction.editReply({
    content: listening.announcementContent(session),
    components: [consentButtons()],
    allowedMentions: { parse: [] },
  });
  listening.setAnnouncement(interaction.guildId, announcement);
  // Les présents qui n'ont jamais répondu sont mentionnés, une seule fois
  await listening
    .askForConsent(session, listening.presence(session).undecided, (payload) => interaction.followUp(payload))
    .catch((error) => console.error('Impossible de mentionner les joueurs sans réponse :', error));
}
