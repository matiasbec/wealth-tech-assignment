import assert from "node:assert/strict";
import test from "node:test";
import {readSummary} from "../../src/wealth_api/api/demo/stream.mjs";

const delta = 'event: delta\ndata: {"text":"José £12\\n\\nevent: done"}\n\n';
const done = "event: done\ndata: {}\n\n";

test("deltas are visible before completion across byte and frame boundaries", async () => {
  const stream = new TransformStream();
  const writer = stream.writable.getWriter();
  const received = [];
  const reading = readSummary(stream.readable, text => received.push(text));
  const encoder = new TextEncoder();
  const frame = ": ping\r\n\r\n" + delta.replaceAll("\n", "\r\n");
  for (const byte of encoder.encode(frame)) await writer.write(Uint8Array.of(byte));
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(received, ["José £12\n\nevent: done"]);
  await writer.write(encoder.encode(delta + done));
  await reading;
  assert.equal(received.length, 2);
});

test("a failed, incomplete, malformed or empty stream cannot succeed", async () => {
  for (const text of [
    delta, delta + "event: error\ndata: {}\n\n" + done,
    delta + "event: delta\ndata: invalid\n\n" + done,
    delta + done.trimEnd(), done, 'event: delta\ndata: {"text":" "}\n\n' + done,
  ]) {
    await assert.rejects(readSummary(new Response(text).body, () => {}));
  }
});
