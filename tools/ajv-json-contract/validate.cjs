'use strict';

const fs = require('node:fs');
const { createRequire } = require('node:module');
const path = require('node:path');

const MAX_BYTES = 64 * 1024;
const VERSION = '8.20.0';

function isInside(root, filename) {
    const relative = path.relative(root, filename);
    return Boolean(relative) && relative !== '..' &&
        !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative);
}

function loadJson(workspace, filename) {
    const file = fs.realpathSync(path.resolve(workspace, filename));
    if (!isInside(workspace, file)) {
        throw new Error('input outside the authorized workspace');
    }
    const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
    try {
        const stat = fs.fstatSync(fd);
        if (!stat.isFile() || stat.size > MAX_BYTES) {
            throw new Error('expected a regular JSON file up to 64 KiB');
        }
        const bytes = Buffer.alloc(MAX_BYTES + 1);
        let read = 0;
        while (read < bytes.length) {
            const length = fs.readSync(fd, bytes, read, bytes.length - read, null);
            if (!length) break;
            read += length;
        }
        if (read > MAX_BYTES) throw new Error('JSON file grew past 64 KiB');
        return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes.subarray(0, read)));
    } finally {
        fs.closeSync(fd);
    }
}

function validate(args) {
    if (args.length !== 4) {
        throw new Error('usage: node validate.cjs RUNTIME_DIR WORKSPACE SCHEMA_JSON PAYLOAD_JSON');
    }
    const [runtimeDirectory, workspaceDirectory, schemaFile, payloadFile] = args;
    const runtime = fs.realpathSync(runtimeDirectory);
    const workspace = fs.realpathSync(workspaceDirectory);
    const schema = loadJson(workspace, schemaFile);
    const payload = loadJson(workspace, payloadFile);
    const local = createRequire(path.join(runtime, 'package.json'));
    const packageRoot = fs.realpathSync(path.join(runtime, 'node_modules', 'ajv'));
    const metadata = fs.realpathSync(local.resolve('ajv/package.json'));
    const entrypoint = fs.realpathSync(local.resolve('ajv'));
    if (!isInside(runtime, packageRoot) || !isInside(packageRoot, metadata) ||
        !isInside(packageRoot, entrypoint) || local(metadata).version !== VERSION) {
        throw new Error('the separately reviewed Ajv 8.20.0 installation is required');
    }
    const Ajv = local(entrypoint);
    // Compile locally without a schema loader. Keep the caller's input unchanged.
    const ajv = new Ajv({ strict: true, allErrors: false });
    const check = ajv.compile(schema);
    if (check.$async) throw new Error('asynchronous schemas are unsupported');
    if (check(payload)) return { status: 'valid', version: VERSION };

    const { keyword, instancePath } = check.errors[0];
    return { status: 'invalid', version: VERSION, keyword, instancePath };
}

try {
    const result = validate(process.argv.slice(2));
    process.stdout.write(JSON.stringify(result) + '\n');
    if (result.status === 'invalid') process.exitCode = 1;
} catch {
    process.stderr.write('Expected a reviewed Ajv 8.20.0 runtime and valid bounded local JSON inputs.\n');
    process.exitCode = 2;
}
