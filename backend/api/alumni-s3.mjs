import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { get } from 'node:http';
import { buffer } from 'node:stream/consumers';

function checkWebp(body, sprite) {
  assert(body.length === sprite.bytes && createHash('sha256').update(body).digest('hex') === sprite.sha256);
  // The publisher decodes the sprite. Accept only its single lossy VP8 frame.
  assert(body.length >= 30 && body.toString('latin1', 0, 4) === 'RIFF' &&
    body.readUInt32LE(4) === body.length - 8 && body.toString('latin1', 8, 16) === 'WEBPVP8 ');
  const size = body.readUInt32LE(16);
  assert(size + (size % 2) === body.length - 20 && size > 10 &&
    (body[20] & 1) === 0 && body.readUIntBE(23, 3) === 0x9d012a &&
    body.readUInt16LE(26) === sprite.width && body.readUInt16LE(28) === sprite.height);
}

export async function readSprite(sprite) {
  const socketPath = process.env.UNIRANK_ALUMNI_SOCKET || '/run/unirank-alumni/s3.sock';
  const options = { socketPath, path: '/' + sprite.key, agent: false, signal: AbortSignal.timeout(5000) };
  const response = await new Promise((resolve, reject) => get(options, resolve).on('error', reject));
  try {
    if (response.statusCode === 404) return;
    assert(response.statusCode === 200 && response.headers['content-type'] === 'image/webp' &&
      !response.headers['content-encoding'] && response.headers['content-length'] === String(sprite.bytes));
    const body = await buffer(response);
    checkWebp(body, sprite);
    return body;
  } finally {
    response.destroy();
  }
}
