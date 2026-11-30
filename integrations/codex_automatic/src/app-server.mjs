import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import { authorizeRun, cliPath, isolatedProfile, runtimeVersion } from './runtime.mjs';

const maximumFrameBytes = 1024 * 1024;
const maximumEventBytes = 4 * 1024 * 1024;
const shutdownDelayMs = 1000;

class AppServerClient {
  constructor({ cwd, env, signal }) {
    this.nextId = 1;
    this.pending = new Map();
    this.events = [];
    this.eventBytes = 0;
    this.line = '';
    this.child = spawn(process.execPath, [cliPath, 'app-server', '--listen', 'stdio://'], {
      cwd, env, stdio: ['pipe', 'pipe', 'ignore'], detached: process.platform !== 'win32',
    });
    this.closed = once(this.child, 'close').catch(() => undefined);
    this.child.once('error', () => this.fail('The pinned Codex App Server could not start.'));
    this.child.once('close', () => this.fail('The Codex App Server closed before completing the request.'));
    this.child.stdin.on('error', () => this.fail('The Codex App Server input stream closed.'));
    this.child.stdout.on('error', () => this.fail('The Codex App Server output stream closed.'));
    this.child.stdout.setEncoding('utf8').on('data', (chunk) => this.receive(chunk));
    this.signal = signal;
    this.abort = () => this.fail('The Codex App Server operation was cancelled or timed out.');
    if (signal.aborted) this.abort();
    else signal.addEventListener('abort', this.abort, { once: true });
  }

  fail(message) {
    if (this.error) return;
    this.error = new Error(message);
    for (const { reject } of this.pending.values()) reject(this.error);
    this.pending.clear();
    this.waiter?.reject(this.error);
  }

  receive(chunk) {
    this.line += chunk;
    for (let boundary = this.line.indexOf('\n'); boundary >= 0; boundary = this.line.indexOf('\n')) {
      const line = this.line.slice(0, boundary);
      this.line = this.line.slice(boundary + 1);
      if (Buffer.byteLength(line) > maximumFrameBytes) {
        this.fail('The Codex App Server sent an oversized frame.');
        return;
      }
      let frame;
      try {
        frame = JSON.parse(line);
      } catch {
        this.fail('The Codex App Server sent an invalid frame.');
        return;
      }
      if (this.error) return;
      this.handleFrame(frame, Buffer.byteLength(line));
    }
    if (Buffer.byteLength(this.line) > maximumFrameBytes) this.fail('The Codex App Server sent an oversized frame.');
  }

  handleFrame(frame, bytes) {
    if (!frame || typeof frame !== 'object' || Array.isArray(frame)) {
      this.fail('The Codex App Server sent an invalid frame.');
    } else if (Object.hasOwn(frame, 'id') && typeof frame.method === 'string') {
      this.fail('The Codex App Server made an unapproved client request.');
    } else if (Object.hasOwn(frame, 'id')) {
      const pending = this.pending.get(frame.id);
      if (!pending || Object.hasOwn(frame, 'error') === Object.hasOwn(frame, 'result')) {
        this.fail('The Codex App Server sent a mismatched response.');
        return;
      }
      this.pending.delete(frame.id);
      if (Object.hasOwn(frame, 'error')) pending.reject(new Error(`The Codex App Server rejected ${pending.method}.`));
      else pending.resolve(frame.result);
    } else if (frame.method === 'item/completed' || frame.method === 'turn/completed') {
      if (frame.method === 'item/completed' && frame.params?.item?.type !== 'agentMessage') return;
      this.eventBytes += bytes;
      if (this.eventBytes > maximumEventBytes) {
        this.fail('The Codex App Server exceeded the turn output limit.');
        return;
      }
      this.events.push(frame);
      this.checkTurn();
    }
  }

  call(method, params) {
    if (this.error) return Promise.reject(this.error);
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { method, resolve, reject });
      this.send({ method, id, params });
    });
  }

  send(frame) {
    if (this.error) throw this.error;
    this.child.stdin.write(`${JSON.stringify(frame)}\n`);
  }

  checkTurn() {
    if (!this.waiter) return;
    const { threadId, turnId, resolve, reject } = this.waiter;
    const matching = this.events.filter(({ params }) => params?.threadId === threadId);
    const completed = matching.find(({ method, params }) => method === 'turn/completed' && params.turn?.id === turnId);
    if (!completed) return;
    this.waiter = undefined;
    const { turn } = completed.params;
    if (turn.status !== 'completed') {
      reject(new Error('The Codex App Server turn failed or was interrupted.'));
      return;
    }
    const finalItem = (turn.items ?? []).findLast((item) => item.type === 'agentMessage')
      ?? matching.findLast(({ method, params }) => method === 'item/completed' && params.turnId === turnId)?.params.item;
    resolve({ threadId, turnId, finalResponse: finalItem?.text ?? '', status: 'completed' });
  }

  waitForTurn(threadId, turnId) {
    if (this.error) return Promise.reject(this.error);
    return new Promise((resolve, reject) => {
      this.waiter = { threadId, turnId, resolve, reject };
      this.checkTurn();
    });
  }

  async close() {
    this.signal.removeEventListener('abort', this.abort);
    this.child.stdin.end();
    if (await Promise.race([this.closed.then(() => true), delay(shutdownDelayMs, false, { ref: false })])) return;
    try {
      if (process.platform === 'win32') this.child.kill();
      else process.kill(-this.child.pid, 'SIGKILL');
    } catch (error) {
      if (error.code !== 'ESRCH') throw error;
    }
    await this.closed;
  }
}

async function openThread(client, { home, cwd, model }) {
  const initialized = await client.call('initialize', {
    clientInfo: { name: 'gaie_codex_automatic', title: 'GAIE Codex Adapter', version: '0.1.0' },
  });
  if (initialized?.codexHome !== home || typeof initialized.userAgent !== 'string') {
    throw new Error('The Codex App Server did not confirm its isolated profile.');
  }
  client.send({ method: 'initialized' });
  const started = await client.call('thread/start', {
    cwd, sandbox: 'read-only', approvalPolicy: 'never', ephemeral: true, ...(model && { model }),
  });
  if (typeof started?.thread?.id !== 'string' || !started.thread.id || started.thread.ephemeral !== true
      || started.cwd !== cwd || started.sandbox?.type !== 'readOnly' || started.sandbox.networkAccess !== false
      || started.approvalPolicy !== 'never' || (model && started.model !== model)) {
    throw new Error('The Codex App Server did not confirm the requested thread restrictions.');
  }
  return started;
}

export async function probeAppServer() {
  return isolatedProfile(async ({ env, home, cwd }) => {
    const version = await runtimeVersion(env, cwd);
    const client = new AppServerClient({ cwd, env, signal: AbortSignal.timeout(15000) });
    try {
      const started = await openThread(client, { home, cwd });
      if (started.modelProvider !== 'gaie_offline_probe') {
        throw new Error('The Codex App Server did not confirm its loopback probe provider.');
      }
      return { version, initialized: true, threadStarted: true, ephemeral: true, sandbox: 'read-only', modelTurns: 0 };
    } finally {
      await client.close();
    }
  });
}

export async function runWithAppServer(options) {
  const { cwd, apiKey, prompt, model, signal } = await authorizeRun(options);
  return isolatedProfile(async ({ env, home }) => {
    await runtimeVersion(env, cwd);
    signal.throwIfAborted();
    const client = new AppServerClient({ cwd, env, signal });
    try {
      const started = await openThread(client, { home, cwd, model });
      if (started.modelProvider !== 'openai') throw new Error('The approved OpenAI provider was not selected.');
      const threadId = started.thread.id;
      const { turn } = await client.call('turn/start', {
        threadId, input: [{ type: 'text', text: prompt }],
      });
      if (typeof turn?.id !== 'string' || !turn.id) throw new Error('The Codex App Server did not confirm the turn ID.');
      return await client.waitForTurn(threadId, turn.id);
    } finally {
      await client.close();
    }
  }, { workingDirectory: cwd, apiKey });
}
