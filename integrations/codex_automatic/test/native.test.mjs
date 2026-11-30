import assert from 'node:assert/strict';
import { test } from 'node:test';
import { probeAppServer, runWithAppServer } from '../src/app-server.mjs';
import { inspectSdk, runWithSdk } from '../src/sdk.mjs';

test('pinned Codex App Server initializes an ephemeral read-only thread offline', async () => {
  assert.deepEqual(await probeAppServer(), {
    version: '0.172.0', initialized: true, threadStarted: true,
    ephemeral: true, sandbox: 'read-only', modelTurns: 0,
  });
});

test('pinned Codex SDK constructs a thread and verifies its official runtime without running a model', async () => {
  assert.deepEqual(await inspectSdk(), {
    version: '0.172.0', runtime: '0.172.0', threadConstructed: true, modelTurns: 0,
  });
});

test('both live entry points require deployment opt-in and an explicit approval reference', async () => {
  const original = process.env.GAIE_CODEX_LIVE;
  const blocked = { approved: true, reference: 'synthetic-test' };
  const requiresApproval = /deployment opt-in and an explicit approval reference/;
  try {
    delete process.env.GAIE_CODEX_LIVE;
    for (const run of [runWithAppServer, runWithSdk]) {
      await assert.rejects(run({ authorization: blocked }), requiresApproval);
    }
    process.env.GAIE_CODEX_LIVE = '1';
    for (const run of [runWithAppServer, runWithSdk]) {
      await assert.rejects(run({ authorization: { approved: true, reference: '' } }), requiresApproval);
    }
  } finally {
    if (original === undefined) delete process.env.GAIE_CODEX_LIVE;
    else process.env.GAIE_CODEX_LIVE = original;
  }
});

test('live entry points reject model and path mismatches before spawning a native process', async () => {
  const original = process.env.GAIE_CODEX_LIVE;
  try {
    process.env.GAIE_CODEX_LIVE = '1';
    const authorization = { approved: true, reference: 'synthetic-test', model: 'approved-model', workingDirectory: '/sandbox/approved' };
    for (const run of [runWithAppServer, runWithSdk]) {
      await assert.rejects(run({ authorization, model: 'other', prompt: 'Synthetic test' }), /approved model/);
      await assert.rejects(run({ authorization, model: 'approved-model', workingDirectory: '/sandbox/other', prompt: 'Synthetic test' }), /approved absolute path/);
    }
  } finally {
    if (original === undefined) delete process.env.GAIE_CODEX_LIVE;
    else process.env.GAIE_CODEX_LIVE = original;
  }
});
