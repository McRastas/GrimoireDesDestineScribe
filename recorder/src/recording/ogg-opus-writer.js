/**
 * Écrit des paquets Opus bruts dans un conteneur Ogg (RFC 3533 et RFC 7845).
 *
 * Discord envoie déjà de l'Opus : on se contente de l'emballer, sans décoder
 * ni réencoder. Le fichier obtenu se lit avec ffmpeg, PyAV et donc faster-whisper.
 *
 * Usage : flux en entrée = un Buffer par paquet Opus, flux en sortie = octets du fichier.
 */

import { randomBytes } from 'node:crypto';
import { Transform } from 'node:stream';

const SAMPLE_RATE = 48_000;
const MAX_SEGMENTS_PER_PAGE = 255;

const HEADER_TYPE_CONTINUED = 0x00;
const HEADER_TYPE_BEGIN = 0x02;
const HEADER_TYPE_END = 0x04;

/** Table du CRC 32 propre à Ogg (polynôme 0x04c11db7, sans réflexion). */
const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i += 1) {
    let r = i << 24;
    for (let j = 0; j < 8; j += 1) {
      r = r & 0x80000000 ? (r << 1) ^ 0x04c11db7 : r << 1;
    }
    table[i] = r >>> 0;
  }
  return table;
})();

/** @param {Buffer} buffer */
export function oggCrc32(buffer) {
  let crc = 0;
  for (const byte of buffer) {
    crc = ((crc << 8) ^ CRC_TABLE[((crc >>> 24) ^ byte) & 0xff]) >>> 0;
  }
  return crc;
}

/** Durée d'une trame selon la configuration de l'octet d'en-tête (RFC 6716, section 3.1), en échantillons à 48 kHz. */
function frameSamples(config) {
  if (config < 12) return [480, 960, 1920, 2880][config % 4]; // SILK : 10, 20, 40, 60 ms
  if (config < 16) return [480, 960][config % 2]; // hybride : 10, 20 ms
  return [120, 240, 480, 960][config % 4]; // CELT : 2,5 ; 5 ; 10 ; 20 ms
}

/**
 * Nombre d'échantillons (à 48 kHz) contenus dans un paquet Opus.
 * Sert à calculer la position temporelle (« granule ») de chaque page.
 * @param {Buffer} packet
 */
export function opusPacketSamples(packet) {
  if (packet.length === 0) return 0;
  const toc = packet[0];
  const code = toc & 0x03;
  let frames;
  if (code === 0) frames = 1;
  else if (code === 3) frames = packet.length > 1 ? packet[1] & 0x3f : 0;
  else frames = 2;
  return frames * frameSamples(toc >> 3);
}

/** @param {number} channelCount */
function buildOpusHead(channelCount) {
  const head = Buffer.alloc(19);
  head.write('OpusHead', 0, 'ascii');
  head.writeUInt8(1, 8); // version
  head.writeUInt8(channelCount, 9);
  head.writeUInt16LE(0, 10); // pré-saut : le flux Discord est déjà en cours
  head.writeUInt32LE(SAMPLE_RATE, 12);
  head.writeInt16LE(0, 16); // gain de sortie
  head.writeUInt8(0, 18); // famille de répartition des canaux : mono ou stéréo
  return head;
}

function buildOpusTags() {
  const vendor = Buffer.from('Le Scribe', 'utf8');
  const tags = Buffer.alloc(8 + 4 + vendor.length + 4);
  tags.write('OpusTags', 0, 'ascii');
  tags.writeUInt32LE(vendor.length, 8);
  vendor.copy(tags, 12);
  tags.writeUInt32LE(0, 12 + vendor.length); // aucun commentaire
  return tags;
}

/** @param {number} length */
function lacingValues(length) {
  const values = new Array(Math.floor(length / 255)).fill(255);
  values.push(length % 255);
  return values;
}

export class OggOpusWriter extends Transform {
  #serial = randomBytes(4).readUInt32LE(0);
  #sequence = 0;
  #granule = 0n;
  /** @type {Buffer[]} */
  #packets = [];
  /** @type {number[]} */
  #lacing = [];
  #maxPacketsPerPage;

  /**
   * @param {object} [options]
   * @param {number} [options.channelCount] 2 pour Discord
   * @param {number} [options.maxPacketsPerPage] 10 paquets de 20 ms = une page toutes les 200 ms
   */
  constructor({ channelCount = 2, maxPacketsPerPage = 10 } = {}) {
    super({ writableObjectMode: true });
    this.#maxPacketsPerPage = maxPacketsPerPage;
    // Les deux pages d'en-tête obligatoires, chacune avec un seul paquet
    this.push(this.#buildPage([buildOpusHead(channelCount)], lacingValues(19), HEADER_TYPE_BEGIN, 0n));
    const tags = buildOpusTags();
    this.push(this.#buildPage([tags], lacingValues(tags.length), HEADER_TYPE_CONTINUED, 0n));
  }

  /**
   * @param {Buffer} packet
   * @param {BufferEncoding} _encoding
   * @param {import('node:stream').TransformCallback} callback
   */
  _transform(packet, _encoding, callback) {
    const lacing = lacingValues(packet.length);
    const pageIsFull =
      this.#packets.length >= this.#maxPacketsPerPage ||
      this.#lacing.length + lacing.length > MAX_SEGMENTS_PER_PAGE;
    if (this.#packets.length > 0 && pageIsFull) {
      this.#flushPage(HEADER_TYPE_CONTINUED);
    }
    this.#packets.push(packet);
    this.#lacing.push(...lacing);
    this.#granule += BigInt(opusPacketSamples(packet));
    callback();
  }

  /** @param {import('node:stream').TransformCallback} callback */
  _flush(callback) {
    this.#flushPage(HEADER_TYPE_END);
    callback();
  }

  /** @param {number} headerType */
  #flushPage(headerType) {
    this.push(this.#buildPage(this.#packets, this.#lacing, headerType, this.#granule));
    this.#packets = [];
    this.#lacing = [];
  }

  /**
   * @param {Buffer[]} packets
   * @param {number[]} lacing
   * @param {number} headerType
   * @param {bigint} granule position à la fin du dernier paquet de la page
   */
  #buildPage(packets, lacing, headerType, granule) {
    const header = Buffer.alloc(27 + lacing.length);
    header.write('OggS', 0, 'ascii');
    header.writeUInt8(0, 4); // version du format
    header.writeUInt8(headerType, 5);
    header.writeBigInt64LE(granule, 6);
    header.writeUInt32LE(this.#serial, 14);
    header.writeUInt32LE(this.#sequence, 18);
    header.writeUInt32LE(0, 22); // somme de contrôle, calculée plus bas
    header.writeUInt8(lacing.length, 26);
    Buffer.from(lacing).copy(header, 27);
    this.#sequence += 1;

    const page = Buffer.concat([header, ...packets]);
    page.writeUInt32LE(oggCrc32(page), 22);
    return page;
  }
}
