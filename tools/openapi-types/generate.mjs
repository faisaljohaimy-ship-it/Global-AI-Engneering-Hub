import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const VERSION = '7.13.0';
const MAX_BYTES = 128 * 1024;

class NonLocalReferenceError extends Error {}

function isLocalReference(value) {
    return typeof value === 'string' && value.startsWith('#/');
}

function scopedFile(root, name) {
    const file = fs.realpathSync(path.resolve(root, name));
    const relative = path.relative(root, file);
    if (!relative || relative === '..' || relative.startsWith('..' + path.sep) || path.isAbsolute(relative)) {
        throw new Error('file leaves the authorized directory');
    }
    return file;
}

function loadSpec(workspace, name) {
    const file = scopedFile(workspace, name);
    const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
    try {
        const info = fs.fstatSync(fd);
        if (!info.isFile() || info.size > MAX_BYTES) throw new Error('expected a local JSON file up to 128 KiB');
        const buffer = Buffer.alloc(MAX_BYTES + 1);
        let size = 0;
        while (size < buffer.length) {
            const amount = fs.readSync(fd, buffer, size, buffer.length - size, null);
            if (!amount) break;
            size += amount;
        }
        if (size > MAX_BYTES) throw new Error('file grew beyond the size limit');
        return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(buffer.subarray(0, size)), (key, value) => {
            if ((key === '$ref' && !isLocalReference(value)) ||
                (key === 'externalValue' && typeof value === 'string')) {
                throw new NonLocalReferenceError();
            }
            // Redocly also resolves discriminator mapping values as references.
            const mapping = key === 'discriminator' && value?.mapping;
            if (mapping && Object.values(mapping).some(reference => !isLocalReference(reference))) {
                throw new NonLocalReferenceError();
            }
            return value;
        });
    } finally {
        fs.closeSync(fd);
    }
}

try {
    const [runtimePath, workspacePath, specPath] = process.argv.slice(2);
    if (process.argv.length !== 5) throw new Error('usage: node generate.mjs RUNTIME_DIR WORKSPACE SPEC_JSON');
    const workspace = fs.realpathSync(workspacePath);
    const spec = loadSpec(workspace, specPath);
    const runtime = fs.realpathSync(runtimePath);
    const packagePath = scopedFile(runtime, 'node_modules/openapi-typescript');
    const metadata = JSON.parse(fs.readFileSync(scopedFile(packagePath, 'package.json'), 'utf8'));
    if (metadata.version !== VERSION) throw new Error('expected openapi-typescript 7.13.0');
    const entrypoint = pathToFileURL(scopedFile(packagePath, 'dist/index.mjs'));
    const { default: openapiTS, astToString } = await import(entrypoint);
    process.stdout.write(astToString(await openapiTS(spec)));
} catch (error) {
    const message = error instanceof NonLocalReferenceError
        ? 'Only document-local JSON pointers are permitted in references and discriminator mappings.'
        : 'Expected the reviewed generator and a bounded standalone OpenAPI JSON document.';
    process.stderr.write(message + '\n');
    process.exitCode = 2;
}
