import { readFile } from 'node:fs/promises';
import { authorizeRun, isolatedProfile, pinnedVersion, runtimeVersion } from './runtime.mjs';

const sdkPackage = new URL('../node_modules/@openai/codex-sdk/package.json', import.meta.url);
const outputLimit = 1024 * 1024;

async function loadSdk() {
  const { name, version } = JSON.parse(await readFile(sdkPackage, 'utf8'));
  if (name !== '@openai/codex-sdk' || version !== pinnedVersion) {
    throw new Error('The installed Codex SDK does not match the pinned package.');
  }
  return import('@openai/codex-sdk');
}

function threadOptions(cwd, model) {
  return {
    workingDirectory: cwd, skipGitRepoCheck: true, sandboxMode: 'read-only',
    approvalPolicy: 'never', networkAccessEnabled: false, webSearchMode: 'disabled', ...(model && { model }),
  };
}

export async function inspectSdk() {
  return isolatedProfile(async ({ env, cwd }) => {
    const runtime = await runtimeVersion(env, cwd);
    const { Codex } = await loadSdk();
    const sdk = new Codex({ env });
    const thread = sdk.startThread(threadOptions(cwd));
    if (thread.id !== null || typeof thread.run !== 'function' || typeof thread.runStreamed !== 'function'
        || typeof sdk.resumeThread !== 'function') {
      throw new Error('The pinned Codex SDK thread API did not match the expected contract.');
    }
    return { version: pinnedVersion, runtime, threadConstructed: true, modelTurns: 0 };
  });
}

export async function runWithSdk(options) {
  const { cwd, apiKey, prompt, model, signal } = await authorizeRun(options);
  return isolatedProfile(async ({ env }) => {
    await runtimeVersion(env, cwd);
    const { Codex } = await loadSdk();
    const sdk = new Codex({ env, baseUrl: 'https://api.openai.com/v1' });
    const thread = sdk.startThread(threadOptions(cwd, model));
    let finalResponse = '';
    let completed = false;
    try {
      signal.throwIfAborted();
      const { events } = await thread.runStreamed(prompt, { signal });
      for await (const event of events) {
        if (event.type === 'turn.failed') throw new Error();
        if (event.type === 'turn.completed') completed = true;
        if (event.type === 'item.completed' && event.item.type === 'agent_message') {
          finalResponse = event.item.text;
          if (Buffer.byteLength(finalResponse) > outputLimit) throw new Error();
        }
      }
    } catch {
      throw new Error('The Codex SDK turn failed, was interrupted, or exceeded its execution limits.');
    }
    if (!completed || typeof thread.id !== 'string' || !thread.id) {
      throw new Error('The Codex SDK did not confirm a completed turn.');
    }
    return { threadId: thread.id, finalResponse, status: 'completed' };
  }, { workingDirectory: cwd, apiKey });
}
