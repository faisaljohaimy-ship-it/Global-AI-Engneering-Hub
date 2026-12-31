// Bounded offline comparison of two browser-generated PNGs.
import { closeSync, constants, fstatSync, openSync, readFileSync, readSync, realpathSync } from 'node:fs';
import { createRequire } from 'node:module';
import { resolve, sep } from 'node:path';
import { pathToFileURL } from 'node:url';

const MAX_INPUT = 8 * 1024 * 1024;
const MAX_PIXELS = 4 * 1024 * 1024;
const PNG_HEADER = Buffer.from('89504e470d0a1a0a0000000d49484452', 'hex');

function readPng(workspace, path) {
    const file = realpathSync(resolve(workspace, path));
    if (!file.startsWith(workspace + sep)) {
        throw new Error('PNG is outside the authorized image workspace.');
    }
    const descriptor = openSync(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
        const info = fstatSync(descriptor);
        if (!info.isFile() || info.size < 33 || info.size > MAX_INPUT) {
            throw new Error('Expected a regular PNG of up to 8 MiB.');
        }
        const data = Buffer.alloc(info.size);
        const remaining = Buffer.alloc(1);
        const count = readSync(descriptor, data);
        if (count !== data.length || readSync(descriptor, remaining) !== 0) {
            throw new Error('PNG changed while being read.');
        }
        const width = data.readUInt32BE(16);
        const height = data.readUInt32BE(20);
        if (!data.subarray(0, 16).equals(PNG_HEADER) || width * height < 1 ||
            width * height > MAX_PIXELS || data[28] !== 0) {
            throw new Error('Expected a non-interlaced PNG of up to 4 Mi pixels.');
        }
        return data;
    } finally {
        closeSync(descriptor);
    }
}

function pinnedPackage(install, local, name, expectedVersion) {
    const entry = realpathSync(local.resolve(name));
    const directory = resolve(install, 'node_modules', name);
    if (!entry.startsWith(directory + sep)) {
        throw new Error(name + ' is missing from the authorized tool install.');
    }
    const manifest = JSON.parse(readFileSync(resolve(directory, 'package.json'), 'utf8'));
    if (manifest.name !== name || manifest.version !== expectedVersion) {
        throw new Error('Expected ' + name + '@' + expectedVersion + '.');
    }
    return entry;
}

async function main() {
    const [installRoot, imageWorkspace, baselineFile, currentFile, budget] = process.argv.slice(2);
    if (process.argv.length !== 7 || !/^\d{1,7}$/.test(budget) || Number(budget) > MAX_PIXELS) {
        throw new Error('Usage: node diff.mjs TOOL_INSTALL_ROOT IMAGE_WORKSPACE BASELINE.png CURRENT.png MAX_CHANGED_PIXELS');
    }
    const workspace = realpathSync(imageWorkspace);
    const baselineBytes = readPng(workspace, baselineFile);
    const currentBytes = readPng(workspace, currentFile);
    const install = realpathSync(installRoot);
    const local = createRequire(resolve(install, 'package.json'));
    const { PNG } = local(pinnedPackage(install, local, 'pngjs', '7.0.0'));
    const { default: pixelmatch } = await import(pathToFileURL(pinnedPackage(install, local, 'pixelmatch', '8.0.0')));
    const baseline = PNG.sync.read(baselineBytes);
    const current = PNG.sync.read(currentBytes);
    const { width, height } = baseline;
    if (width !== current.width || height !== current.height) {
        throw new Error('Images must have the same dimensions.');
    }
    const changedPixels = pixelmatch(baseline.data, current.data, null, width, height, {
        threshold: 0.1,
        includeAA: true,
    });
    const maxChangedPixels = Number(budget);
    const passed = changedPixels <= maxChangedPixels;
    console.log(JSON.stringify({ status: passed ? 'passed' : 'failed', width, height, changedPixels, maxChangedPixels }));
    process.exitCode = passed ? 0 : 1;
}

main().catch(error => { console.error(error.message); process.exitCode = 2; });
