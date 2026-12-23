import assert from 'node:assert/strict';
import { buffer } from 'node:stream/consumers';
import { test } from 'node:test';

import { OggOpusWriter, oggCrc32, opusPacketSamples } from '../src/recording/ogg-opus-writer.js';

// Trame de silence envoyée par Discord : CELT, 20 ms, une trame
const SILENCE_FRAME = Buffer.from([0xf8, 0xff, 0xfe]);

/** Découpe un fichier Ogg en pages et vérifie chaque somme de contrôle. */
function parsePages(file) {
  const pages = [];
  let offset = 0;
  while (offset < file.length) {
    assert.equal(file.toString('ascii', offset, offset + 4), 'OggS');
    const segmentCount = file.readUInt8(offset + 26);
    const lacing = [...file.subarray(offset + 27, offset + 27 + segmentCount)];
    const bodyLength = lacing.reduce((sum, value) => sum + value, 0);
    const length = 27 + segmentCount + bodyLength;
    const page = Buffer.from(file.subarray(offset, offset + length));
    const crc = page.readUInt32LE(22);
    page.writeUInt32LE(0, 22);
    assert.equal(oggCrc32(page), crc, 'somme de contrôle invalide');
    pages.push({
      headerType: page.readUInt8(5),
      granule: page.readBigInt64LE(6),
      sequence: page.readUInt32LE(18),
      body: page.subarray(27 + segmentCount),
    });
    offset += length;
  }
  return pages;
}

async function writeAll(packets, options) {
  const writer = new OggOpusWriter(options);
  const output = buffer(writer);
  for (const packet of packets) writer.write(packet);
  writer.end();
  return output;
}

test('durée des paquets Opus', () => {
  assert.equal(opusPacketSamples(SILENCE_FRAME), 960); // 20 ms à 48 kHz
  assert.equal(opusPacketSamples(Buffer.from([0x00])), 480); // configuration 0 : SILK 10 ms
  assert.equal(opusPacketSamples(Buffer.from([0x08])), 960); // configuration 1 : SILK 20 ms
  assert.equal(opusPacketSamples(Buffer.from([0xfc | 0x01])), 1920); // CELT 20 ms, 2 trames
  assert.equal(opusPacketSamples(Buffer.from([0xfb, 0x03])), 2880); // CELT 20 ms, 3 trames
  assert.equal(opusPacketSamples(Buffer.alloc(0)), 0);
});

test('en-têtes, pages et position temporelle', async () => {
  const file = await writeAll(new Array(25).fill(SILENCE_FRAME), { maxPacketsPerPage: 10 });
  const pages = parsePages(file);

  assert.equal(pages[0].headerType, 0x02, 'la première page doit être marquée début de flux');
  assert.equal(pages[0].body.toString('ascii', 0, 8), 'OpusHead');
  assert.equal(pages[1].body.toString('ascii', 0, 8), 'OpusTags');

  // 25 paquets, 10 par page : 3 pages de données
  const data = pages.slice(2);
  assert.deepEqual(
    data.map((page) => page.granule),
    [9600n, 19200n, 24000n],
  );
  assert.equal(data.at(-1).headerType, 0x04, 'la dernière page doit être marquée fin de flux');
  assert.deepEqual(
    pages.map((page) => page.sequence),
    [0, 1, 2, 3, 4],
  );
});

test('paquets de 255 octets ou plus (laçage)', async () => {
  const big = Buffer.alloc(510, 0x01);
  big[0] = 0xfc; // CELT 20 ms
  const pages = parsePages(await writeAll([big]));
  assert.equal(pages[2].body.length, 510);
});
