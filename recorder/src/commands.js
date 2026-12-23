/**
 * Commandes slash du Scribe, boutons de la demande d'accord,
 * et registre des sessions (une par serveur).
 */

import {
  ActionRowBuilder,
  ButtonBuilder,
  ButtonStyle,
  InteractionContextType,
  MessageFlags,
  PermissionFlagsBits,
  SlashCommandBuilder,
  channelMention,
  escapeMarkdown,
  userMention,
} from 'discord.js';

import { canStopSession } from './ownership.js';
import { RecordingSession } from './session.js';

/** Préfixe des boutons de la demande d'accord, pour les reconnaître dans index.js */
export const CONSENT_BUTTON_PREFIX = 'scribe-accord:';
/** Les mises à jour rapprochées de l'annonce sont regroupées : Discord limite les modifications */
const ANNOUNCEMENT_REFRESH_MS = 1500;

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
  new SlashCommandBuilder()
    .setName('ecoute-accord')
    .setDescription('Voir ou changer ton accord pour être enregistré par le Scribe')
    .setContexts(InteractionContextType.Guild),
];

/**
 * Boutons de la demande d'accord. Même couleur pour les deux : aucun choix n'est
 * mis en avant, pour que l'accord soit vraiment libre.
 */
export function consentButtons() {
  return new ActionRowBuilder().addComponents(
    new ButtonBuilder()
      .setCustomId(`${CONSENT_BUTTON_PREFIX}oui`)
      .setLabel("J'accepte")
      .setStyle(ButtonStyle.Secondary),
    new ButtonBuilder()
      .setCustomId(`${CONSENT_BUTTON_PREFIX}non`)
      .setLabel('Je refuse')
      .setStyle(ButtonStyle.Secondary),
  );
}

/** @param {boolean} keep  choix actuel, mis en évidence */
export function keepAudioButtons(keep) {
  return new ActionRowBuilder().addComponents(
    new ButtonBuilder()
      .setCustomId(`${CONSENT_BUTTON_PREFIX}audio-oui`)
      .setLabel('Garder aussi mon audio')
      .setStyle(keep ? ButtonStyle.Primary : ButtonStyle.Secondary),
    new ButtonBuilder()
      .setCustomId(`${CONSENT_BUTTON_PREFIX}audio-non`)
      .setLabel('Supprimer mon audio après la transcription')
      .setStyle(keep ? ButtonStyle.Secondary : ButtonStyle.Primary),
  );
}

/**
 * Annonce publique de l'écoute, mise à jour quand quelqu'un répond, arrive ou part.
 * Les refus ne sont pas nommés : seul leur nombre apparaît, pour ne mettre la pression à personne.
 * @param {object} options
 * @param {string} options.channelId
 * @param {string} options.launcherName
 * @param {boolean} options.keepAudio
 * @param {string[]} options.recordedNames
 * @param {number} options.notRecordedCount
 * @param {number} options.inactivityMinutes
 */
export function formatAnnouncement({
  channelId,
  launcherName,
  keepAudio,
  recordedNames,
  notRecordedCount,
  inactivityMinutes,
}) {
  const launcher = escapeMarkdown(launcherName);
  const recorded = recordedNames.length ? recordedNames.map((name) => escapeMarkdown(name)).join(', ') : "personne pour l'instant";
  const lines = [
    `🎙️ **Le Scribe écoute ${channelMention(channelId)}**, à la demande de **${launcher}**`,
    "Pour la chronique, j'ai besoin de ton accord : **sans réponse, ta voix n'est pas enregistrée**. " +
      'Ton choix vaut pour les prochaines parties, et `/ecoute-accord` permet de le changer à tout moment.',
    keepAudio
      ? `💾 ${launcher} a demandé de **conserver l'audio** de cette partie, seulement pour ceux qui l'acceptent : le choix est proposé après « J'accepte ».`
      : 'Les fichiers audio sont supprimés après la transcription.',
    `🎙️ Enregistrés : ${recorded}`,
  ];
  if (notRecordedCount > 0) {
    lines.push(`🔇 Non enregistrés : ${notRecordedCount} personne${notRecordedCount > 1 ? 's' : ''}`);
  }
  lines.push(`Arrêt : \`/ecoute-fin\` par ${launcher}, son départ du salon, ou ${inactivityMinutes} minutes de silence.`);
  return lines.join('\n');
}

/** @param {import('./consent.js').ConsentRecord | undefined} record */
export function describeConsent(record) {
  if (!record) return "Tu n'as pas encore répondu : le Scribe ne t'enregistre pas.";
  if (!record.record) return '🔇 Tu as refusé : le Scribe ignore ton micro.';
  return record.keep_audio
    ? "✅ Tu as accepté d'être enregistré, et qu'on garde ton audio quand le meneur le demande."
    : "✅ Tu as accepté d'être enregistré. Ton audio est supprimé après la transcription.";
}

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
 * @param {import('discord.js').RepliableInteraction} interaction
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

/**
 * @param {import('./config.js').Config} config
 * @param {import('./consent.js').ConsentRegistry} consents
 */
export function createCommandHandler(config, consents) {
  /** @type {Map<string, RecordingSession>} identifiant du serveur -> session */
  const sessions = new Map();
  /** @type {Map<string, import('discord.js').Message>} identifiant du serveur -> annonce publique */
  const announcements = new Map();
  /** @type {Map<string, NodeJS.Timeout>} mises à jour d'annonce en attente */
  const refreshTimers = new Map();
  /** @type {WeakMap<RecordingSession, Set<string>>} personnes déjà sollicitées pendant la session */
  const prompted = new WeakMap();

  /**
   * Personnes (hors bots) présentes dans le salon écouté, selon leur accord.
   * @param {RecordingSession} session
   */
  function presence(session) {
    const channel = session.channel.guild.channels.cache.get(session.currentChannelId);
    const humans = channel?.isVoiceBased() ? [...channel.members.values()].filter((member) => !member.user.bot) : [];
    const recorded = humans.filter((member) => consents.allowsRecording(member.id));
    return {
      recordedNames: recorded.map((member) => member.displayName),
      notRecordedCount: humans.length - recorded.length,
      undecided: humans.filter((member) => !consents.get(member.id)),
    };
  }

  /** @param {RecordingSession} session */
  function presenceLine(session) {
    const { recordedNames, notRecordedCount } = presence(session);
    const names = recordedNames.length ? recordedNames.map((name) => escapeMarkdown(name)).join(', ') : 'personne';
    return `Dans le salon : ${names} enregistré(s)` + (notRecordedCount ? `, ${notRecordedCount} non enregistré(s).` : '.');
  }

  /** @param {RecordingSession} session */
  function announcementContent(session) {
    const { recordedNames, notRecordedCount } = presence(session);
    return formatAnnouncement({
      channelId: session.currentChannelId,
      launcherName: session.startedByName,
      keepAudio: session.keepAudio,
      recordedNames,
      notRecordedCount,
      inactivityMinutes: config.inactivityMs / 60_000,
    });
  }

  /** @param {string} guildId */
  function refreshAnnouncement(guildId) {
    if (refreshTimers.has(guildId)) return;
    const timer = setTimeout(() => {
      refreshTimers.delete(guildId);
      const session = sessions.get(guildId);
      const message = announcements.get(guildId);
      if (!session || !message) return;
      message
        .edit({ content: announcementContent(session), allowedMentions: { parse: [] } })
        .catch((error) => console.error("Impossible de mettre l'annonce à jour :", error));
    }, ANNOUNCEMENT_REFRESH_MS);
    refreshTimers.set(guildId, timer);
  }

  /**
   * Mentionne une seule fois par session les personnes présentes qui n'ont jamais répondu.
   * @param {RecordingSession} session
   * @param {import('discord.js').GuildMember[]} members
   * @param {(payload: import('discord.js').MessageCreateOptions) => Promise<unknown>} send
   */
  async function askForConsent(session, members, send) {
    const asked = prompted.get(session) ?? new Set();
    prompted.set(session, asked);
    const newcomers = members.filter((member) => !asked.has(member.id));
    if (newcomers.length === 0) return;
    for (const member of newcomers) asked.add(member.id);
    await send({
      content:
        `${newcomers.map((member) => userMention(member.id)).join(' ')} : le Scribe écoute ce salon pour la chronique, ` +
        "mais n'enregistre que les joueurs qui ont donné leur accord. Sans réponse, tu n'es pas enregistré.",
      components: [consentButtons()],
      allowedMentions: { users: newcomers.map((member) => member.id) },
    });
  }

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
    const notRecorded = summary.notRecorded ? ` · ${summary.notRecorded} non enregistré(s)` : '';
    return [
      `📜 **Fin de l'écoute** (${reason})`,
      `Durée : ${formatDuration(summary.durationMs)} · ${summary.participantNames.length} participant(s) enregistré(s)${notRecorded} · ${summary.segmentCount} prises de parole`,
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
    const guildId = session.channel.guild.id;
    if (sessions.get(guildId) === session) {
      sessions.delete(guildId);
      announcements.delete(guildId);
      clearTimeout(refreshTimers.get(guildId));
      refreshTimers.delete(guildId);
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
      consents,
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
      sessions.delete(interaction.guildId);
      console.error(error);
      await interaction.editReply(`❌ ${error instanceof Error ? error.message : String(error)}`);
      return;
    }

    const announcement = await interaction.editReply({
      content: announcementContent(session),
      components: [consentButtons()],
      allowedMentions: { parse: [] },
    });
    announcements.set(interaction.guildId, announcement);
    await askForConsent(session, presence(session).undecided, (payload) => interaction.followUp(payload)).catch(
      (error) => console.error('Impossible de mentionner les joueurs sans réponse :', error),
    );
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
          `${session.participantCount} participant(s) enregistré(s) · ${session.segmentCount} prises de parole` +
            (session.keepAudio ? " · audio conservé pour ceux qui l'acceptent." : '.'),
          presenceLine(session),
        ].join('\n')
      : "🔇 Je n'écoute aucun salon en ce moment.";
    await interaction.reply({ content, flags: MessageFlags.Ephemeral });
  }

  /** @param {import('discord.js').ChatInputCommandInteraction<'cached'>} interaction */
  async function handleConsent(interaction) {
    const record = consents.get(interaction.user.id);
    const components = [consentButtons()];
    if (record?.record) components.push(keepAudioButtons(record.keep_audio));
    await interaction.reply({
      content: [describeConsent(record), "Tu peux changer d'avis ici, à tout moment. Personne d'autre ne voit cette réponse."].join('\n'),
      components,
      flags: MessageFlags.Ephemeral,
    });
  }

  /**
   * Clic sur un bouton de la demande d'accord (annonce, mention ou /ecoute-accord).
   * @param {import('discord.js').ButtonInteraction} interaction
   */
  async function handleButton(interaction) {
    const action = interaction.customId.slice(CONSENT_BUTTON_PREFIX.length);
    if (!['oui', 'non', 'audio-oui', 'audio-non'].includes(action)) return;
    // Retirer un accord attend la fin des écritures en cours : on répond d'abord « en cours »
    await interaction.deferReply({ flags: MessageFlags.Ephemeral });

    const userId = interaction.user.id;
    const name = interaction.inCachedGuild() ? interaction.member.displayName : interaction.user.displayName;
    const session = interaction.guildId ? sessions.get(interaction.guildId) : undefined;
    const previous = consents.get(userId);
    // L'accord vaut pour tous les serveurs : un refus efface sa voix de chaque écoute en cours
    const revokeEverywhere = () => Promise.all([...sessions.values()].map((active) => active.revoke(userId)));
    /** @type {string[]} */
    let lines;
    /** @type {ActionRowBuilder<ButtonBuilder>[]} */
    let components = [];

    if (action === 'oui') {
      await consents.set(userId, name, { record: true, keepAudio: previous?.keep_audio ?? false }, 'bouton');
      lines = ["✅ C'est noté : ta voix sera retranscrite dans la chronique."];
      if (session?.keepAudio) {
        lines.push("Le meneur a demandé de conserver l'audio de cette partie : à toi de choisir pour le tien.");
        components = [keepAudioButtons(consents.allowsKeepingAudio(userId))];
      } else if (consents.allowsKeepingAudio(userId)) {
        lines.push('Ton audio est gardé quand le meneur demande de conserver une partie.');
      } else {
        lines.push('Ton audio est supprimé après la transcription.');
      }
      lines.push('Ce choix vaut pour les prochaines parties ; `/ecoute-accord` permet de le changer.');
    } else if (action === 'non') {
      try {
        await consents.set(userId, name, { record: false, keepAudio: false }, 'bouton');
      } finally {
        // Même si le fichier n'a pas pu être écrit, le refus vaut tout de suite
        await revokeEverywhere();
      }
      lines = [
        sessions.size > 0
          ? "🔇 C'est noté : le Scribe ignore ton micro, et ce que tu as dit depuis le début de la partie est effacé."
          : "🔇 C'est noté : le Scribe ignore ton micro.",
        "Les parties pas encore retranscrites n'auront pas ta voix, et ton audio déjà conservé sera supprimé " +
          'au prochain passage de nuit. Les chroniques déjà publiées ne changent pas.',
        "Personne d'autre ne voit ta réponse.",
      ];
    } else if (!consents.allowsRecording(userId)) {
      lines = ["Accepte d'abord d'être enregistré : ce choix ne concerne que ta voix enregistrée."];
      components = [consentButtons()];
    } else {
      const keep = action === 'audio-oui';
      await consents.set(userId, name, { record: true, keepAudio: keep }, 'bouton');
      lines = [
        keep
          ? "💾 C'est noté : ton audio sera gardé quand le meneur demande de conserver une partie."
          : "C'est noté : ton audio sera supprimé après la transcription.",
      ];
    }

    await interaction.editReply({ content: lines.join('\n'), components });
    if (session && interaction.guildId) refreshAnnouncement(interaction.guildId);
  }

  /** @type {Record<string, (interaction: import('discord.js').ChatInputCommandInteraction<'cached'>) => Promise<unknown>>} */
  const handlers = {
    'ecoute-debut': handleStart,
    'ecoute-fin': handleStop,
    'ecoute-statut': handleStatus,
    'ecoute-accord': handleConsent,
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

    handleButton,

    /**
     * Suit le joueur qui a lancé l'écoute (s'il quitte le salon, l'écoute s'arrête après
     * le délai de grâce), et les arrivées et départs dans le salon écouté.
     * @param {import('discord.js').VoiceState} oldState
     * @param {import('discord.js').VoiceState} newState
     */
    onVoiceStateUpdate(oldState, newState) {
      const session = sessions.get(newState.guild.id);
      if (!session || session.isStopping) return;
      if (newState.id === session.startedBy) {
        session.ownerMoved(newState.channelId);
      }
      if (newState.id === newState.client.user.id && newState.channel) {
        // Un modérateur a déplacé le Scribe : les présents du nouveau salon comptent aussi
        for (const present of newState.channel.members.values()) {
          if (!present.user.bot) session.noteMember(present.id);
        }
        refreshAnnouncement(newState.guild.id);
        return;
      }
      const listened = session.currentChannelId;
      const joined = newState.channelId === listened && oldState.channelId !== listened;
      const left = oldState.channelId === listened && newState.channelId !== listened;
      const member = newState.member;
      if ((!joined && !left) || !member || member.user.bot) return;

      if (joined) {
        session.noteMember(member.id);
        if (!consents.get(member.id)) {
          void (async () => {
            const channel = await newState.client.channels.fetch(session.textChannelId);
            if (channel?.isSendable()) await askForConsent(session, [member], (payload) => channel.send(payload));
          })().catch((error) => console.error("Impossible de demander l'accord d'un nouvel arrivant :", error));
        }
      }
      refreshAnnouncement(newState.guild.id);
    },

    /** @param {import('./session.js').EndReason} reason */
    async stopAll(reason) {
      await Promise.allSettled([...sessions.values()].map((session) => session.stop(reason)));
    },
  };
}
