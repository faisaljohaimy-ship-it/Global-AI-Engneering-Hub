import { execFile } from 'node:child_process';
import { access, mkdtemp, realpath, rm, stat, writeFile } from 'node:fs/promises';
import { constants } from 'node:fs';
import { tmpdir } from 'node:os';
import { delimiter, dirname, isAbsolute, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

export const pinnedVersion = '0.172.0';
export const cliPath = fileURLToPath(new URL('../node_modules/@openai/codex/bin/codex.js', import.meta.url));

const profile = `approval_policy = "never"
sandbox_mode = "read-only"
web_search = "disabled"
[analytics]
enabled = false
[feedback]
enabled = false
[shell_environment_policy]
inherit = "none"
[features]
apps = false
multi_agent = false
`;

const offlineProvider = `[model_providers.gaie_offline_probe]
name = "GAIE offline probe"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
`;

export async function runtimeVersion(env, cwd) {
  try {
    const { stdout } = await promisify(execFile)(process.execPath, [cliPath, '--version'], {
      cwd, env, maxBuffer: 64 * 1024, timeout: 5000,
    });
    if (stdout.trim() === `codex-cli ${pinnedVersion}`) return pinnedVersion;
  } catch {
    throw new Error('The pinned Codex executable could not be verified. Run npm ci --ignore-scripts.');
  }
  throw new Error('The installed Codex executable does not match the pinned version.');
}

export async function isolatedProfile(operation, { workingDirectory, apiKey } = {}) {
  const home = await realpath(await mkdtemp(join(tmpdir(), 'gaie-codex-')));
  try {
    const configuration = apiKey
      ? 'model_provider = "openai"\nopenai_base_url = "https://api.openai.com/v1"\n'
      : 'model_provider = "gaie_offline_probe"\n';
    const provider = apiKey ? '' : offlineProvider;
    await writeFile(join(home, 'config.toml'), configuration + profile + provider, { mode: 0o600 });
    const env = {
      HOME: home,
      CODEX_HOME: home,
      CODEX_NO_UPDATE: '1',
      XDG_CONFIG_HOME: home,
      XDG_DATA_HOME: home,
      XDG_CACHE_HOME: home,
      XDG_STATE_HOME: home,
      TMPDIR: home,
      PATH: [dirname(process.execPath), '/usr/bin', '/bin'].join(delimiter),
      ...(apiKey && { OPENAI_API_KEY: apiKey, CODEX_API_KEY: apiKey }),
    };
    return await operation({ env, home, cwd: workingDirectory ?? home });
  } finally {
    await rm(home, { recursive: true, force: true });
  }
}

async function rejectLocalConfiguration(directory) {
  for (let cursor = directory; ; cursor = dirname(cursor)) {
    for (const entry of ['.codex', '.mcp.json']) {
      try {
        await access(join(cursor, entry), constants.F_OK);
      } catch (error) {
        if (error.code === 'ENOENT') continue;
        throw new Error('The approved directory configuration could not be verified.');
      }
      throw new Error('Stage the approved input outside directories containing project Codex or MCP configuration.');
    }
    if (dirname(cursor) === cursor) return;
  }
}

export async function authorizeRun({ authorization, prompt, workingDirectory, model, timeoutMs = 60000, signal } = {}) {
  if (process.env.GAIE_CODEX_LIVE !== '1' || authorization?.approved !== true
      || typeof authorization.reference !== 'string' || !authorization.reference.trim()) {
    throw new Error('Live Codex turns require deployment opt-in and an explicit approval reference.');
  }
  if (typeof model !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(model)
      || authorization.model !== model) {
    throw new Error('The selected model must match the approved model.');
  }
  if (typeof prompt !== 'string' || !prompt.trim() || Buffer.byteLength(prompt) > 64 * 1024) {
    throw new Error('The approved turn requires a nonempty text prompt of at most 64 KiB.');
  }
  if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 1000 || timeoutMs > 120000) {
    throw new Error('The turn timeout must be between 1000 and 120000 milliseconds.');
  }
  if (typeof workingDirectory !== 'string' || !isAbsolute(workingDirectory)
      || workingDirectory !== authorization.workingDirectory) {
    throw new Error('The working directory must exactly match the approved absolute path.');
  }
  const cwd = await realpath(workingDirectory);
  if (cwd !== workingDirectory || dirname(cwd) === cwd || !(await stat(cwd)).isDirectory()) {
    throw new Error('The approved working directory must be a canonical directory below the filesystem root.');
  }
  await rejectLocalConfiguration(cwd);
  const apiKey = process.env.GAIE_CODEX_OPENAI_API_KEY;
  if (!apiKey || /\s/.test(apiKey)) {
    throw new Error('The approved deployment must supply its dedicated OpenAI API credential.');
  }
  const deadline = AbortSignal.timeout(timeoutMs);
  const boundedSignal = signal ? AbortSignal.any([signal, deadline]) : deadline;
  boundedSignal.throwIfAborted();
  return { cwd, apiKey, prompt, model, signal: boundedSignal };
}
