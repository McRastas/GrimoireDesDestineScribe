/**
 * Commandes slash du Scribe et registre des sessions (une par serveur).
 */

import {
  InteractionContextType,
  MessageFlags,
  PermissionFlagsBits,
  SlashCommandBuilder,
  channelMention,
} from 'discord.js';

import { canStopSession } from './ownership.js';
import { RecordingSession } from './session.js';

export const commandDefinitions = [
  new SlashCommandBuilder()
    .setName('ecoute-debut')
    .setDescription('Le Scribe rejoint ton salon vocal et retranscrit la partie')
    .setContexts(InteractionContextType.Guild)
    .addBooleanOption((option) =>
      option
        .setName('conserver')
        .setDescription("Garder l'enregistrement audio après la transcription (sinon il est supprimé)"),
    ),
  new SlashCommandBuilder()
    .setName('ecoute-fin')
    .setDescription("Arrête l'écoute ; la transcription sera publiée après le passage de nuit")
    .setContexts(InteractionContextType.Guild),
  new SlashCommandBuilder()
    .setName('ecoute-statut')
    .setDescription("Affiche l'état de l'écoute en cours")
    .setContexts(InteractionContextType.Guild),
];

/**
 * @type {Record<
 *   import('./session.js').EndReason,
 *   (config: import('./config.js').Config, session: RecordingSession) => string
 * >}
 */
const END_REASON_LABELS = {
  command: () => 'arrêt demandé',
  inactivity: (config) => `${config.inactivityMs / 60_000} minutes sans personne qui parle`,
  disconnected: () => 'le Scribe a été déconnecté du salon',
  'owner-left': (_config, session) => `${session.startedByName} a quitté le salon vocal`,
  shutdown: () => 'redémarrage du Scribe',
};

/** @param {number} ms */
export function formatDuration(ms) {
  const totalMinutes = Math.floor(ms / 60_000);
  if (totalMinutes < 1) return "moins d'une minute";
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours === 0) return `${minutes} min`;
  return minutes === 0 ? `${hours} h` : `${hours} h ${String(minutes).padStart(2, '0')} min`;
}

/**
 * @param {import('discord.js').ChatInputCommandInteraction} interaction
 * @param {string} content
 */
export async function replyError(interaction, content) {
  const payload = { content: `❌ ${content}`, flags: MessageFlags.Ephemeral };
  if (interaction.deferred || interaction.replied) {
    await interaction.followUp(payload);
  } else {
    await interaction.reply(payload);
  }
}

/** @param {import('./config.js').Config} config */
export function createCommandHandler(config) {
  /** @type {Map<string, RecordingSession>} identifiant du serveur -> session */
  const sessions = new Map();

  /**
   * @param {import('./session.js').SessionSummary} summary
   * @param {RecordingSession} session
   */
  function formatSummary(summary, session) {
    const reason = END_REASON_LABELS[summary.reason](config, session);
    if (summary.segmentCount === 0) {
      return `🔇 Fin de l'écoute (${reason}) : personne n'a parlé, rien n'a été enregistré.`;
    }
    if (!summary.saved) {
      return `⚠️ Fin de l'écoute (${reason}), mais l'enregistrement n'a pas pu être sauvegardé. Regarde les journaux du Scribe.`;
    }
    return [
      `📜 **Fin de l'écoute** (${reason})`,
      `Durée : ${formatDuration(summary.durationMs)} · ${summary.participantNames.length} participant(s) · ${summary.segmentCount} prises de parole`,
      'La chronique sera publiée après le passage de nuit.',
    ].join('\n');
  }

  /**
   * Appelé par la session quand elle se termine, quelle qu'en soit la raison.
   * @param {import('discord.js').Client} client
   * @param {RecordingSession} session
   * @param {import('./session.js').SessionSummary} summary
   */
  async function onSessionEnd(client, session, summary) {
    if (sessions.get(session.channel.guild.id) === session) {
      sessions.delete(session.channel.guild.id);
    }
    // Arrêt par commande : c'est la commande qui répond.
    if (summary.reason === 'command') return;
    const channel = await client.channels.fetch(session.textChannelId).catch(() => null);
    if (channel?.isSendable()) {
      await channel.send({ content: formatSummary(summary, session), allowedMentions: { parse: [] } });
    }
  }

  /** @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction */
  function isAllowed(interaction) {
    return !config.allowedRoleId || interaction.member.roles.cache.has(config.allowedRoleId);
  }

  /** @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction */
  async function handleStart(interaction) {
    if (!isAllowed(interaction)) {
      return replyError(interaction, "Tu n'as pas le rôle nécessaire pour lancer l'écoute.");
    }
    const voiceChannel = interaction.member.voice.channel;
    if (!voiceChannel) {
      return replyError(interaction, "Rejoins d'abord un salon vocal, puis relance la commande.");
    }
    const existing = sessions.get(interaction.guildId);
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
      channel: voiceChannel,
      textChannelId: interaction.channelId,
      startedBy: interaction.user.id,
      startedByName: interaction.member.displayName,
      config,
      onEnd: (s, summary) => onSessionEnd(interaction.client, s, summary),
    });
    // Enregistré avant toute attente : deux commandes simultanées ne lanceront pas deux sessions
    sessions.set(interaction.guildId, session);

    // Réponse publique : tout le monde doit savoir que le salon est enregistré
    await interaction.deferReply();
    try {
      await session.start();
    } catch (error) {
      sessions.delete(interaction.guildId);
      console.error(error);
      await interaction.editReply(`❌ ${error instanceof Error ? error.message : String(error)}`);
      return;
    }

    await interaction.editReply({
      content: [
        `🎙️ **Le Scribe écoute ${channelMention(voiceChannel.id)}**, à la demande de **${interaction.member.displayName}**`,
        'Ce qui est dit dans ce salon est enregistré pour être retranscrit dans une chronique écrite.',
        keepAudio
          ? `💾 L'enregistrement audio de cette partie sera **conservé** après la transcription, à la demande de ${interaction.member.displayName}.`
          : 'Les fichiers audio sont supprimés après la transcription.',
        `Arrêt : \`/ecoute-fin\` par ${interaction.member.displayName}, son départ du salon, ou ${config.inactivityMs / 60_000} minutes de silence.`,
      ].join('\n'),
      allowedMentions: { parse: [] },
    });
  }

  /** @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction */
  async function handleStop(interaction) {
    const session = sessions.get(interaction.guildId);
    if (!session) {
      return replyError(interaction, "Je n'écoute aucun salon en ce moment.");
    }
    const allowed = canStopSession({
      userId: interaction.user.id,
      ownerId: session.startedBy,
      canMoveMembers: interaction.memberPermissions.has(PermissionFlagsBits.MoveMembers),
    });
    if (!allowed) {
      return replyError(
        interaction,
        `Seul **${session.startedByName}**, qui a lancé l'écoute, peut l'arrêter. ` +
          "Elle s'arrête aussi toute seule s'il quitte le salon vocal.",
      );
    }
    if (session.isStopping) {
      return replyError(interaction, "L'écoute est déjà en train de s'arrêter.");
    }
    await interaction.deferReply();
    const summary = await session.stop('command');
    await interaction.editReply({
      content: formatSummary(summary, session),
      allowedMentions: { parse: [] },
    });
  }

  /** @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction */
  async function handleStatus(interaction) {
    const session = sessions.get(interaction.guildId);
    const content = session
      ? [
          `🎙️ J'écoute ${channelMention(session.currentChannelId)} depuis ${formatDuration(Date.now() - session.startedAt.getTime())}, à la demande de **${session.startedByName}**.`,
          `${session.participantCount} participant(s) · ${session.segmentCount} prises de parole enregistrées` +
            (session.keepAudio ? ' · audio conservé après la transcription.' : '.'),
        ].join('\n')
      : "🔇 Je n'écoute aucun salon en ce moment.";
    await interaction.reply({ content, flags: MessageFlags.Ephemeral });
  }

  /** @type {Record<string, (interaction: import('discord.js').ChatInputCommandInteraction<'cached'>) => Promise<unknown>>} */
  const handlers = {
    'ecoute-debut': handleStart,
    'ecoute-fin': handleStop,
    'ecoute-statut': handleStatus,
  };

  return {
    /** @param {import('discord.js').ChatInputCommandInteraction} interaction */
    async handle(interaction) {
      const handler = handlers[interaction.commandName];
      if (!handler) return;
      if (!interaction.inCachedGuild()) {
        await replyError(interaction, 'Cette commande ne fonctionne que sur un serveur.');
        return;
      }
      await handler(interaction);
    },

    /**
     * Suit le joueur qui a lancé l'écoute : s'il quitte le salon, l'écoute s'arrête
     * après le délai de grâce.
     * @param {import('discord.js').VoiceState} _oldState
     * @param {import('discord.js').VoiceState} newState
     */
    onVoiceStateUpdate(_oldState, newState) {
      const session = sessions.get(newState.guild.id);
      if (session && newState.id === session.startedBy) {
        session.ownerMoved(newState.channelId);
      }
    },

    /** @param {import('./session.js').EndReason} reason */
    async stopAll(reason) {
      await Promise.allSettled([...sessions.values()].map((session) => session.stop(reason)));
    },
  };
}
