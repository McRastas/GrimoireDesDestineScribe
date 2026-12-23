/**
 * Propriété d'une écoute : le joueur qui la lance en est responsable.
 *
 * - lui seul peut l'arrêter avec /ecoute-fin ; les modérateurs qui ont la permission
 *   « Déplacer des membres » aussi, puisqu'ils peuvent de toute façon sortir le bot du salon ;
 * - s'il quitte le salon vocal, l'écoute s'arrête après un court délai de grâce,
 *   pour ne pas couper une partie sur une simple déconnexion de quelques secondes.
 */

/**
 * @param {object} who
 * @param {string} who.userId  auteur de la commande
 * @param {string} who.ownerId  joueur qui a lancé l'écoute
 * @param {boolean} who.canMoveMembers  permission « Déplacer des membres »
 */
export function canStopSession({ userId, ownerId, canMoveMembers }) {
  return userId === ownerId || canMoveMembers;
}

/**
 * Surveille la présence du propriétaire dans le salon écouté. Quand il s'absente,
 * ``onGone`` est appelé au bout de ``graceMs``, sauf s'il est revenu entre-temps.
 */
export class OwnerWatch {
  /** @type {ReturnType<typeof setTimeout> | undefined} */
  #timer;
  #graceMs;
  #onGone;

  /**
   * @param {object} options
   * @param {number} options.graceMs
   * @param {() => void} options.onGone
   */
  constructor({ graceMs, onGone }) {
    this.#graceMs = graceMs;
    this.#onGone = onGone;
  }

  get isAway() {
    return this.#timer !== undefined;
  }

  /** Le propriétaire n'est plus dans le salon écouté (parti ou déplacé ailleurs). */
  left() {
    if (this.#timer !== undefined) return; // le compte à rebours tourne déjà
    this.#timer = setTimeout(() => {
      this.#timer = undefined;
      this.#onGone();
    }, this.#graceMs);
  }

  /** Le propriétaire est de retour dans le salon écouté. */
  returned() {
    clearTimeout(this.#timer);
    this.#timer = undefined;
  }

  dispose() {
    this.returned();
  }
}
