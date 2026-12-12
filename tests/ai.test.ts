import { test } from 'node:test';
import assert from 'node:assert/strict';
import { streamChat, trimHistory, type ChatTurn } from '../src/services/ai';

const turn = (role: ChatTurn['role'], content: string): ChatTurn => ({ role, content });

function sseResponse(parts: string[], status = 200): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const part of parts) controller.enqueue(encoder.encode(part));
      controller.close();
    },
  });
  return new Response(body, {
    status,
    headers: { 'content-type': 'text/event-stream' },
  });
}

test('trimHistory keeps the newest turns inside the input budget', () => {
  const history = [
    turn('user', 'a'.repeat(1500)),
    turn('assistant', 'b'.repeat(1500)),
    turn('user', 'c'.repeat(1500)),
    turn('assistant', 'd'.repeat(1500)),
    turn('user', 'latest question'),
  ];
  const kept = trimHistory(history, 3800);
  assert.equal(kept.at(-1)!.content, 'latest question');
  const total = kept.reduce((sum, item) => sum + item.content.length, 0);
  assert.ok(total <= 3800, `expected <= 3800 chars, got ${total}`);
  assert.ok(kept.length >= 1);
});

test('trimHistory never drops the current question, even if it is long', () => {
  const kept = trimHistory([turn('user', 'x'.repeat(2000))], 100);
  assert.deepEqual(kept, [turn('user', 'x'.repeat(2000))]);
});

test('trimHistory caps the number of turns and starts on a user turn', () => {
  const history: ChatTurn[] = [];
  for (let i = 0; i < 12; i++) {
    history.push(turn(i % 2 === 0 ? 'user' : 'assistant', `m${i}`));
    history.push(turn(i % 2 === 0 ? 'assistant' : 'user', `n${i}`));
  }
  const kept = trimHistory(history, 3800, 8);
  assert.equal(kept.length, 8);
  assert.equal(kept[0].role, 'user');
});

test('streamChat reassembles an event split across chunks', async () => {
  const original = globalThis.fetch;
  const payload =
    'event: delta\ndata: {"text":"Hel"}\n\n' +
    'event: delta\ndata: {"text":"lo"}\n\n' +
    'event: done\ndata: {"ok":true}\n\n';
  const parts: string[] = [];
  for (let i = 0; i < payload.length; i += 7) parts.push(payload.slice(i, i + 7));
  globalThis.fetch = async () => sseResponse(parts);

  const deltas: string[] = [];
  let done = 0;
  let error = '';
  try {
    await streamChat(
      { messages: [turn('user', 'hi')], route: '/research' },
      {
        onDelta: (text) => deltas.push(text),
        onDone: () => done++,
        onError: (_code, message) => (error = message),
      },
    );
  } finally {
    globalThis.fetch = original;
  }

  assert.deepEqual(deltas, ['Hel', 'lo']);
  assert.equal(done, 1);
  assert.equal(error, '');
});

test('streamChat reports a stream that ends without a completion event', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () =>
    sseResponse(['event: delta\ndata: {"text":"Partial"}\n\n']);

  let code = '';
  let message = '';
  try {
    await streamChat(
      { messages: [turn('user', 'hi')], route: '/research' },
      {
        onDelta: () => {},
        onError: (c, m) => {
          code = c;
          message = m;
        },
      },
    );
  } finally {
    globalThis.fetch = original;
  }

  assert.equal(code, 'ai_unavailable');
  assert.match(message, /ended before it was complete/);
});

test('streamChat surfaces the server error reason', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(
      JSON.stringify({ error: { code: 'rate_limited', message: 'The daily AI budget is exhausted.' } }),
      { status: 429, headers: { 'content-type': 'application/json' } },
    );

  let code = '';
  let message = '';
  try {
    await streamChat(
      { messages: [turn('user', 'hi')], route: '/research' },
      {
        onDelta: () => {},
        onError: (c, m) => {
          code = c;
          message = m;
        },
      },
    );
  } finally {
    globalThis.fetch = original;
  }

  assert.equal(code, 'rate_limited');
  assert.equal(message, 'The daily AI budget is exhausted.');
});
