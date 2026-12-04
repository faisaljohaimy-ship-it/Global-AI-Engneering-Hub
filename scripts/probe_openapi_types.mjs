import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const [runtime] = process.argv.slice(2);
assert.ok(runtime, 'usage: node scripts/probe_openapi_types.mjs RUNTIME_DIR');
const locations = fs.realpathSync(runtime);
const compiler = path.join(locations, 'node_modules', 'typescript', 'lib', 'tsc.js');
const metadata = JSON.parse(fs.readFileSync(path.join(locations, 'node_modules', 'typescript', 'package.json')));
assert.equal(metadata.version, '5.9.3');
const tool = fileURLToPath(new URL('../tools/openapi-types/generate.mjs', import.meta.url));
const workspace = fs.mkdtempSync(path.join(tmpdir(), 'gaie-types-probe-'));
function run(script, args) {
    const result = spawnSync(process.execPath, [script, ...args], {
        encoding: 'utf8',
        cwd: workspace,
        env: { HOME: workspace, LANG: 'C.UTF-8' },
        timeout: 5000,
    });
    assert.ifError(result.error);
    return result;
}

try {
    const spec = {
        openapi: '3.0.3',
        info: { title: 'Synthetic inventory', version: '1.0.0' },
        paths: {},
        components: { schemas: { Item: {
            type: 'object',
            properties: { count: { type: 'integer' } },
            required: ['count'],
        } } },
    };
    fs.writeFileSync(path.join(workspace, 'spec.json'), JSON.stringify(spec));
    const generated = run(tool, [locations, workspace, 'spec.json']);
    assert.equal(generated.status, 0, generated.stderr);
    assert.match(generated.stdout, /count:\s*number/);
    fs.writeFileSync(path.join(workspace, 'contract.d.ts'), generated.stdout);

    const header = 'import type { components } from "./contract"; type Item = components["schemas"]["Item"];\n';
    fs.writeFileSync(path.join(workspace, 'matched.ts'), header + 'const example: Item = {count: 4};\n');
    fs.writeFileSync(path.join(workspace, 'mismatched.ts'), header + 'const example: Item = {count: "4"};\n');
    const compile = file => run(compiler, ['--noEmit', '--strict', '--pretty', 'false', file]);
    const positive = compile('matched.ts');
    const negative = compile('mismatched.ts');

    spec.components.schemas.Ref = { $ref: 'http://127.0.0.1:1/schema.json' };
    fs.writeFileSync(path.join(workspace, 'remote.json'), JSON.stringify(spec));
    const external = run(tool, [locations, workspace, 'remote.json']);
    assert.equal(positive.status, 0, positive.stdout);
    assert.equal(negative.status, 2, negative.stdout);
    assert.match(negative.stdout, /TS2322/);
    assert.equal(external.status, 2);
    assert.equal(external.stdout, '');

    console.log(JSON.stringify({
        status: 'passed',
        generatorVersion: '7.13.0',
        compilerVersion: metadata.version,
        cases: {
            generated: { exit: generated.status, field: 'count', type: 'number' },
            matched: { exit: positive.status },
            mismatched: { exit: negative.status, diagnostic: 'TS2322' },
            externalReference: { exit: external.status },
        },
    }, null, 2));
} finally {
    fs.rmSync(workspace, { recursive: true, force: true });
}
