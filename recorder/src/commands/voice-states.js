/**
 * Ce qui se passe dans les salons vocaux pendant une écoute : arrivées, départs,
 * déplacements. Discord prévient le bot à chaque changement (événement VoiceStateUpdate).
 *
 * - le départ de celui qui a lancé l'écoute l'arrête, après un délai de grâce ;
 * - une personne qui arrive sans avoir jamais répondu est mentionnée, une fois ;
 * - l'annonce publique est mise à jour (nombre d'enregistrés et de non-enregistrés).
 */

/**
 * @param {import('discord.js').VoiceState} oldState  avant le changement
 * @param {import('discord.js').VoiceState} newState  après le changement
 * @param {import('./index.js').CommandContext} context
 */
export function onVoiceStateUpdate(oldState, newState, { consents, listening }) {
  const session = listening.get(newState.guild.id);
  if (!session || session.isStopping) return;

  if (newState.id === session.startedBy) {
    session.ownerMoved(newState.channelId);
  }

  if (newState.id === newState.client.user.id && newState.channel) {
    // Un modérateur a déplacé le Scribe : les présents du nouveau salon comptent aussi
    for (const present of newState.channel.members.values()) {
      if (!present.user.bot) session.noteMember(present.id);
    }
    listening.refreshAnnouncement(newState.guild.id);
    return;
  }

  const listened = session.currentChannelId;
  const joined = newState.channelId === listened && oldState.channelId !== listened;
  const left = oldState.channelId === listened && newState.channelId !== listened;
  const member = newState.member;
  // Se couper le micro ou passer d'un autre salon à un autre : rien à faire ici
  if ((!joined && !left) || !member || member.user.bot) return;

  if (joined) {
    session.noteMember(member.id);
    if (!consents.get(member.id)) {
      // Sans attendre : Discord n'attend pas de réponse à cet événement
      void (async () => {
        const channel = await newState.client.channels.fetch(session.textChannelId);
        if (channel?.isSendable()) await listening.askForConsent(session, [member], (payload) => channel.send(payload));
      })().catch((error) => console.error("Impossible de demander l'accord d'un nouvel arrivant :", error));
    }
  }
  listening.refreshAnnouncement(newState.guild.id);
}
