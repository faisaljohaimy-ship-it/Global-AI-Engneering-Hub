// Inspect one local HTML document with the pinned parse5 tokenizer and parser.
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { closeSync, constants, fstatSync, openSync, readFileSync, readSync, realpathSync } from 'node:fs';
import { isAbsolute, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const MAX_INPUT = 256 * 1024;
const LOCK_SHA256 = 'b3df78cb316983ce3cea2cec06ec903ffcfb1145a851aa3d2906ac50dc30ea77';
const VERSION = '8.1.1';

function readSource(workspace, name) {
    if (isAbsolute(name)) throw new Error('HTML source must be relative to the workspace.');
    const file = realpathSync(resolve(workspace, name));
    if (!file.startsWith(workspace + sep) || !file.endsWith('.html')) {
        throw new Error('Expected a .html file inside the authorized workspace.');
    }
    const fd = openSync(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
        if (!fstatSync(fd).isFile()) throw new Error('Expected regular HTML source.');
        const data = Buffer.alloc(MAX_INPUT + 1);
        let size = 0;
        while (size < data.length) {
            const count = readSync(fd, data, size, data.length - size, null);
            if (count === 0) break;
            size += count;
        }
        if (size > MAX_INPUT) throw new Error('HTML source exceeds 256 KiB.');
        const source = data.subarray(0, size);
        new TextDecoder('utf-8', { fatal: true }).decode(source);
        return source;
    } finally {
        closeSync(fd);
    }
}

async function parseInput() {
    const manifest = JSON.parse(readFileSync('/runtime/node_modules/parse5/package.json', 'utf8'));
    if (manifest.version !== VERSION) throw new Error('Unexpected parse5 version.');
    const { parse } = await import('/runtime/node_modules/parse5/dist/index.js');
    let count = 0;
    const errors = [];
    parse(readFileSync(0, 'utf8'), {
        scriptingEnabled: false,
        onParseError({ code, startLine, startCol }) {
            count += 1;
            if (errors.length < 12) errors.push({ code, line: startLine, column: startCol });
        },
    });
    console.log(JSON.stringify({
        status: count ? 'html-parse-errors' : 'passed', version: VERSION, count, errors,
    }));
    process.exitCode = count ? 1 : 0;
}

async function main() {
    const [toolRoot, workspaceRoot, name] = process.argv.slice(2);
    if (process.argv.length !== 5) {
        throw new Error('Usage: node check.mjs TOOL_INSTALL_ROOT WORKSPACE RELATIVE_FILE.html');
    }
    const install = realpathSync(toolRoot);
    const data = readSource(realpathSync(workspaceRoot), name);
    const lock = readFileSync(resolve(install, 'package-lock.json'));
    if (createHash('sha256').update(lock).digest('hex') !== LOCK_SHA256) {
        throw new Error('The package lock does not match the reviewed parse5 installation.');
    }
    const program = fileURLToPath(import.meta.url);
    const result = spawnSync('bwrap', [
        '--unshare-all', '--die-with-parent', '--new-session', '--clearenv',
        '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
        '--ro-bind', '/usr', '/usr', '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
        '--ro-bind', realpathSync(process.execPath), '/node', '--ro-bind', program, '/check.mjs',
        '--ro-bind', install, '/runtime', '--chdir', '/tmp', '--setenv', 'HOME', '/tmp',
        '/node', '/check.mjs', '--parse-input',
    ], { input: data, encoding: 'utf8', timeout: 15_000, maxBuffer: 64 * 1024 });
    if (result.error) throw result.error;
    if (result.status !== 0 && result.status !== 1) throw new Error('Isolated parse5 command failed.');
    console.log(JSON.stringify(JSON.parse(result.stdout)));
    process.exitCode = result.status;
}

const internal = fileURLToPath(import.meta.url) === '/check.mjs' && process.argv[2] === '--parse-input';
const run = internal ? parseInput : main;
run().catch(error => {
    console.log(JSON.stringify({ status: 'unavailable', reason: error.message }));
    process.exitCode = 2;
});
