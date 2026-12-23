/**
 * Les écoutes en cours : une au plus par serveur, avec leur annonce publique.
 *
 * Toutes les commandes partagent ce registre (voir commands/index.js) : /ecoute-debut y
 * inscrit la session, /ecoute-fin et /ecoute-statut l'y retrouvent, les boutons et les
 * arrivées dans le salon mettent l'annonce à jour.
 */

import { escapeMarkdown, userMention } from 'discord.js';

import { consentButtons } from './buttons.js';
import { formatAnnouncement } from './messages.js';

/**
 * Les modifications rapprochées de l'annonce sont regroupées en une seule :
 * Discord limite le nombre de modifications d'un message par seconde.
 */
const ANNOUNCEMENT_REFRESH_MS = 1500;

/** @typedef {import('../recording/session.js').RecordingSession} RecordingSession */

export class ListeningRegistry {
  #config;
  #consents;
  /** @type {Map<string, RecordingSession>} identifiant du serveur -> session */
  #sessions = new Map();
  /** @type {Map<string, import('discord.js').Message>} identifiant du serveur -> annonce publique */
  #announcements = new Map();
  /** @type {Map<string, NodeJS.Timeout>} mises à jour d'annonce en attente */
  #refreshTimers = new Map();
  /**
   * Personnes déjà mentionnées pendant une session, pour ne le faire qu'une fois.
   * WeakMap : quand la session est oubliée, son ensemble disparaît avec elle.
   * @type {WeakMap<RecordingSession, Set<string>>}
   */
  #prompted = new WeakMap();

  /**
   * @param {import('../config.js').Config} config
   * @param {import('../consent/registry.js').ConsentRegistry} consents
   */
  constructor(config, consents) {
    this.#config = config;
    this.#consents = consents;
  }

  /** @param {string} guildId */
  get(guildId) {
    return this.#sessions.get(guildId);
  }

  /** Toutes les écoutes en cours, sur tous les serveurs. */
  all() {
    return [...this.#sessions.values()];
  }

  /**
   * À appeler avant toute attente : deux /ecoute-debut simultanés ne lanceront pas deux sessions.
   * @param {RecordingSession} session
   */
  add(session) {
    this.#sessions.set(session.channel.guild.id, session);
  }

  /**
   * Oublie la session et son annonce. Sans effet si une autre session l'a déjà remplacée.
   * @param {RecordingSession} session
   */
  remove(session) {
    const guildId = session.channel.guild.id;
    if (this.#sessions.get(guildId) !== session) return;
    this.#sessions.delete(guildId);
    this.#announcements.delete(guildId);
    clearTimeout(this.#refreshTimers.get(guildId));
    this.#refreshTimers.delete(guildId);
  }

  /**
   * @param {string} guildId
   * @param {import('discord.js').Message} message  annonce à tenir à jour
   */
  setAnnouncement(guildId, message) {
    this.#announcements.set(guildId, message);
  }

  /**
   * Personnes (hors bots) présentes dans le salon écouté, selon leur accord.
   * @param {RecordingSession} session
   */
  presence(session) {
    const channel = session.channel.guild.channels.cache.get(session.currentChannelId);
    const humans = channel?.isVoiceBased() ? [...channel.members.values()].filter((member) => !member.user.bot) : [];
    const recorded = humans.filter((member) => this.#consents.allowsRecording(member.id));
    return {
      recordedNames: recorded.map((member) => member.displayName),
      notRecordedCount: humans.length - recorded.length,
      undecided: humans.filter((member) => !this.#consents.get(member.id)),
    };
  }

  /**
   * Une ligne pour /ecoute-statut : qui est enregistré dans le salon en ce moment.
   * @param {RecordingSession} session
   */
  presenceLine(session) {
    const { recordedNames, notRecordedCount } = this.presence(session);
    const names = recordedNames.length ? recordedNames.map((name) => escapeMarkdown(name)).join(', ') : 'personne';
    return `Dans le salon : ${names} enregistré(s)` + (notRecordedCount ? `, ${notRecordedCount} non enregistré(s).` : '.');
  }

  /**
   * Texte de l'annonce publique, d'après les présents et leurs accords.
   * @param {RecordingSession} session
   */
  announcementContent(session) {
    const { recordedNames, notRecordedCount } = this.presence(session);
    return formatAnnouncement({
      channelId: session.currentChannelId,
      launcherName: session.startedByName,
      keepAudio: session.keepAudio,
      recordedNames,
      notRecordedCount,
      inactivityMinutes: this.#config.inactivityMs / 60_000,
    });
  }

  /**
   * Met l'annonce à jour un peu plus tard : les changements rapprochés sont regroupés.
   * @param {string} guildId
   */
  refreshAnnouncement(guildId) {
    if (this.#refreshTimers.has(guildId)) return; // une mise à jour est déjà prévue
    const timer = setTimeout(() => {
      this.#refreshTimers.delete(guildId);
      const session = this.#sessions.get(guildId);
      const message = this.#announcements.get(guildId);
      if (!session || !message) return;
      message
        .edit({ content: this.announcementContent(session), allowedMentions: { parse: [] } })
        .catch((error) => console.error("Impossible de mettre l'annonce à jour :", error));
    }, ANNOUNCEMENT_REFRESH_MS);
    this.#refreshTimers.set(guildId, timer);
  }

  /**
   * Mentionne une seule fois par session les personnes présentes qui n'ont jamais répondu.
   * @param {RecordingSession} session
   * @param {import('discord.js').GuildMember[]} members
   * @param {(payload: import('discord.js').MessageCreateOptions) => Promise<unknown>} send  où publier
   */
  async askForConsent(session, members, send) {
    const asked = this.#prompted.get(session) ?? new Set();
    this.#prompted.set(session, asked);
    const newcomers = members.filter((member) => !asked.has(member.id));
    if (newcomers.length === 0) return;
    for (const member of newcomers) asked.add(member.id);
    await send({
      content:
        `${newcomers.map((member) => userMention(member.id)).join(' ')} : le Scribe écoute ce salon pour la chronique, ` +
        "mais n'enregistre que les joueurs qui ont donné leur accord. Sans réponse, tu n'es pas enregistré.",
      components: [consentButtons()],
      // Seules les personnes concernées reçoivent une notification
      allowedMentions: { users: newcomers.map((member) => member.id) },
    });
  }

  /**
   * Arrête toutes les écoutes (arrêt du conteneur) : chacune sauvegarde sa session.
   * @param {import('../recording/session.js').EndReason} reason
   */
  async stopAll(reason) {
    await Promise.allSettled(this.all().map((session) => session.stop(reason)));
  }
}
