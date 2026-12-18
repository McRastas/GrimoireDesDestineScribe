/**
 * Une session d'écoute : le Scribe est dans un salon vocal et écrit
 * un fichier Ogg/Opus par prise de parole et par personne.
 *
 * Discord envoie un flux séparé par utilisateur : savoir qui parle est donc
 * gratuit et fiable, sans aucune analyse de la voix.
 */

import { createWriteStream } from 'node:fs';
import { pipeline } from 'node:stream/promises';

import {
  EndBehaviorType,
  VoiceConnectionStatus,
  entersState,
  joinVoiceChannel,
} from '@discordjs/voice';

import { OggOpusWriter } from './ogg-opus-writer.js';
import { OwnerWatch } from './ownership.js';
import { forwardWithPauses } from './pauses.js';
import {
  buildSessionId,
  prepareSegmentPath,
  removeSessionDir,
  sessionDir,
  writeSessionFile,
} from './storage.js';

const READY_TIMEOUT_MS = 20_000;
const RECONNECT_TIMEOUT_MS = 5_000;
const INACTIVITY_CHECK_MS = 60_000;

/** @typedef {'command' | 'inactivity' | 'disconnected' | 'owner-left' | 'shutdown'} EndReason */

/**
 * @typedef {object} SessionSummary
 * @property {EndReason} reason
 * @property {number} durationMs
 * @property {string[]} participantNames
 * @property {number} segmentCount
 * @property {boolean} saved  true si session.json a été écrit (prêt à transcrire)
 */

/**
 * @typedef {object} RecordingSessionOptions
 * @property {import('discord.js').VoiceBasedChannel} channel
 * @property {string} textChannelId  salon où la commande a été lancée
 * @property {string} startedBy  joueur qui a lancé l'écoute : lui seul peut l'arrêter
 * @property {string} startedByName  son pseudo sur le serveur, pour les messages
 * @property {boolean} [keepAudio]  conserver l'audio après la transcription (enregistrements/)
 * @property {import('./config.js').Config} config
 * @property {(session: RecordingSession, summary: SessionSummary) => Promise<void> | void} onEnd
 */

export class RecordingSession {
  /** @type {import('@discordjs/voice').VoiceConnection | null} */
  #connection = null;
  /** @type {Set<Promise<void>>} écritures de fichiers en cours */
  #pendingWrites = new Set();
  /** @type {Map<string, string>} identifiant -> pseudo sur le serveur */
  #participants = new Map();
  #segmentCount = 0;
  #lastActivityAt = Date.now();
  /** @type {NodeJS.Timeout | undefined} */
  #inactivityTimer;
  /** @type {Promise<SessionSummary> | null} */
  #stopPromise = null;
  #ownerWatch;

  /** @param {RecordingSessionOptions} options */
  constructor({ channel, textChannelId, startedBy, startedByName, keepAudio = false, config, onEnd }) {
    this.channel = channel;
    this.textChannelId = textChannelId;
    this.startedBy = startedBy;
    this.startedByName = startedByName;
    this.keepAudio = keepAudio;
    this.config = config;
    this.#ownerWatch = new OwnerWatch({
      graceMs: config.ownerGraceMs,
      onGone: () => void this.stop('owner-left'),
    });
    this.onEnd = onEnd;
    this.startedAt = new Date();
    this.id = buildSessionId(this.startedAt, channel.id);
    this.dir = sessionDir(config.dataDir, this.id);
  }

  get participantCount() {
    return this.#participants.size;
  }

  get segmentCount() {
    return this.#segmentCount;
  }

  get isStopping() {
    return this.#stopPromise !== null;
  }

  /** Salon où se trouve le bot : celui de départ, ou un autre si un modérateur l'a déplacé. */
  get currentChannelId() {
    return this.#connection?.joinConfig.channelId ?? this.channel.id;
  }

  /**
   * À appeler à chaque changement d'état vocal du joueur qui a lancé l'écoute.
   * @param {string | null} ownerChannelId  salon où il se trouve désormais (null : parti)
   */
  ownerMoved(ownerChannelId) {
    if (this.isStopping) return;
    const present = ownerChannelId === this.currentChannelId;
    if (present && this.#ownerWatch.isAway) {
      this.#ownerWatch.returned();
      console.log(`[${this.id}] ${this.startedByName} est revenu : l'écoute continue`);
    } else if (!present && !this.#ownerWatch.isAway) {
      this.#ownerWatch.left();
      console.log(
        `[${this.id}] ${this.startedByName} a quitté le salon : arrêt dans ${this.config.ownerGraceMs / 1000} s s'il ne revient pas`,
      );
    }
  }

  async start() {
    const connection = joinVoiceChannel({
      channelId: this.channel.id,
      guildId: this.channel.guild.id,
      adapterCreator: this.channel.guild.voiceAdapterCreator,
      selfDeaf: false, // indispensable : un bot « sourd » ne reçoit aucun audio
      selfMute: true,
    });
    this.#connection = connection;

    try {
      await entersState(connection, VoiceConnectionStatus.Ready, READY_TIMEOUT_MS);
    } catch (error) {
      connection.destroy();
      throw new Error(`Impossible de rejoindre le salon vocal en ${READY_TIMEOUT_MS / 1000} secondes.`, {
        cause: error,
      });
    }

    connection.on(VoiceConnectionStatus.Disconnected, () => {
      void this.#handleDisconnect();
    });
    // La bibliothèque peut abandonner d'elle-même après plusieurs tentatives de reconnexion
    connection.on(VoiceConnectionStatus.Destroyed, () => {
      void this.stop('disconnected');
    });
    connection.receiver.speaking.on('start', (userId) => this.#recordSegment(userId));
    this.#inactivityTimer = setInterval(() => this.#checkInactivity(), INACTIVITY_CHECK_MS);

    console.log(`[${this.id}] Écoute démarrée dans #${this.channel.name}`);
  }

  /**
   * Idempotent : plusieurs appels renvoient la même promesse.
   * @param {EndReason} reason
   * @returns {Promise<SessionSummary>}
   */
  stop(reason) {
    // #doStop est différé d'un tour : la promesse est mémorisée AVANT que destroy()
    // ne déclenche ses événements (synchrones), qui rappellent stop().
    this.#stopPromise ??= Promise.resolve().then(() => this.#doStop(reason));
    return this.#stopPromise;
  }

  /** @param {EndReason} reason */
  async #doStop(reason) {
    clearInterval(this.#inactivityTimer);
    this.#ownerWatch.dispose();

    // Détruire la connexion ferme tous les flux de réception ; chaque fichier
    // Ogg se termine alors proprement (voir #recordSegment).
    const connection = this.#connection;
    if (connection && connection.state.status !== VoiceConnectionStatus.Destroyed) {
      connection.destroy();
    }
    await Promise.allSettled(this.#pendingWrites);

    const endedAt = new Date();
    /** @type {SessionSummary} */
    const summary = {
      reason,
      durationMs: endedAt.getTime() - this.startedAt.getTime(),
      participantNames: [...this.#participants.values()],
      segmentCount: this.#segmentCount,
      saved: false,
    };

    try {
      if (this.#segmentCount === 0) {
        await removeSessionDir(this.dir);
      } else {
        await writeSessionFile(this.dir, {
          session_id: this.id,
          guild_id: this.channel.guild.id,
          channel_id: this.channel.id,
          channel_name: this.channel.name,
          text_channel_id: this.textChannelId,
          started_by: this.startedBy,
          started_at: this.startedAt.toISOString(),
          ended_at: endedAt.toISOString(),
          end_reason: reason,
          participants: Object.fromEntries(this.#participants),
          keep_audio: this.keepAudio,
        });
        summary.saved = true;
      }
    } catch (error) {
      console.error(`[${this.id}] Impossible d'écrire la session :`, error);
    }

    console.log(`[${this.id}] Écoute terminée (${reason}), ${this.#segmentCount} prises de parole`);

    try {
      await this.onEnd(this, summary);
    } catch (error) {
      console.error(`[${this.id}] Erreur dans le rappel de fin :`, error);
    }
    return summary;
  }

  async #handleDisconnect() {
    const connection = this.#connection;
    if (!connection || this.isStopping) return;
    try {
      // Déplacement vers un autre salon ou micro-coupure : la bibliothèque se reconnecte seule
      await Promise.race([
        entersState(connection, VoiceConnectionStatus.Signalling, RECONNECT_TIMEOUT_MS),
        entersState(connection, VoiceConnectionStatus.Connecting, RECONNECT_TIMEOUT_MS),
      ]);
    } catch {
      await this.stop('disconnected');
    }
  }

  /**
   * Volontairement synchrone : on s'abonne au flux immédiatement pour ne perdre
   * aucun paquet, et on attache les écouteurs avant toute attente.
   * @param {string} userId
   */
  #recordSegment(userId) {
    const receiver = this.#connection?.receiver;
    if (!receiver || this.isStopping || receiver.subscriptions.has(userId)) return;

    const cachedMember = this.channel.guild.members.cache.get(userId);
    if (cachedMember?.user.bot) return; // bots de musique, etc.

    const startedAtMs = Date.now();
    this.#touch();

    const opusStream = receiver.subscribe(userId, {
      end: { behavior: EndBehaviorType.AfterSilence, duration: this.config.segmentSilenceMs },
    });
    // On recopie les paquets Opus tels quels dans un conteneur Ogg : pas de décodage,
    // donc pas de bibliothèque Opus native à installer. Les pauses entre les phrases,
    // que Discord n'envoie pas, sont réinsérées (voir pauses.js).
    const oggStream = new OggOpusWriter({ channelCount: 2 });
    forwardWithPauses(opusStream, oggStream, { maxPauseMs: this.config.segmentSilenceMs });

    const write = this.#persistSegment(userId, oggStream, startedAtMs);
    this.#pendingWrites.add(write);
    void write.finally(() => this.#pendingWrites.delete(write));

    void this.#rememberParticipant(userId, cachedMember);
  }

  /**
   * @param {string} userId
   * @param {import('node:stream').Transform} oggStream
   * @param {number} startedAtMs
   */
  async #persistSegment(userId, oggStream, startedAtMs) {
    try {
      const filePath = await prepareSegmentPath(this.dir, userId, startedAtMs);
      await pipeline(oggStream, createWriteStream(filePath));
      this.#segmentCount += 1;
    } catch (error) {
      console.error(`[${this.id}] Prise de parole perdue pour ${userId} :`, error);
    } finally {
      this.#touch();
    }
  }

  /**
   * @param {string} userId
   * @param {import('discord.js').GuildMember | undefined} cachedMember
   */
  async #rememberParticipant(userId, cachedMember) {
    if (this.#participants.has(userId)) return;
    this.#participants.set(userId, cachedMember?.displayName ?? userId);
    if (cachedMember) return;
    try {
      const member = await this.channel.guild.members.fetch(userId);
      this.#participants.set(userId, member.displayName);
    } catch {
      // On garde l'identifiant : le transcripteur l'affichera tel quel.
    }
  }

  #touch() {
    this.#lastActivityAt = Date.now();
  }

  #checkInactivity() {
    // Quelqu'un parle en ce moment : on n'est pas inactif, même si sa prise de parole dure
    if (this.#connection?.receiver.subscriptions.size) {
      this.#touch();
      return;
    }
    if (Date.now() - this.#lastActivityAt >= this.config.inactivityMs) {
      void this.stop('inactivity');
    }
  }
}
