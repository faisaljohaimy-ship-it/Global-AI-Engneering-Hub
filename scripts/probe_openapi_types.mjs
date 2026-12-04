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
        components: { schemas: {
            Item: {
                type: 'object',
                properties: { count: { type: 'integer' } },
                required: ['count'],
            },
            ItemRef: { $ref: '#/components/schemas/Item' },
            Inventory: {
                oneOf: [{ $ref: '#/components/schemas/Item' }],
                discriminator: { propertyName: 'kind', mapping: { item: '#/components/schemas/Item' } },
            },
        } },
    };
    spec.components.schemas.Item.example = { externalValue: 'literal fixture value' };
    spec.components.examples = { Literal: { value: { externalValue: 'literal example value' } } };
    fs.writeFileSync(path.join(workspace, 'spec.json'), JSON.stringify(spec));
    const generated = run(tool, [locations, workspace, 'spec.json']);
    assert.equal(generated.status, 0, generated.stderr);
    assert.match(generated.stdout, /count:\s*number/);
    assert.match(generated.stdout, /literal fixture value/);
    fs.writeFileSync(path.join(workspace, 'contract.d.ts'), generated.stdout);

    const header = 'import type { components } from "./contract"; type Item = components["schemas"]["ItemRef"];\n';
    fs.writeFileSync(path.join(workspace, 'matched.ts'), header + 'const example: Item = {count: 4, kind: "item"};\n');
    fs.writeFileSync(path.join(workspace, 'mismatched.ts'), header + 'const example: Item = {count: "4", kind: "item"};\n');
    const compile = file => run(compiler, ['--noEmit', '--strict', '--pretty', 'false', file]);
    const positive = compile('matched.ts');
    const negative = compile('mismatched.ts');

    const rejected = {};
    const url = 'https://schema.invalid/example.json';
    const externalInputs = {
        externalReference: { ...spec, components: { schemas: { Ref: { $ref: url } } } },
        externalExample: { ...spec, components: { examples: { Item: { externalValue: url } } } },
        externalDiscriminator: { ...spec, components: { schemas: { Item: {
            type: 'object',
            discriminator: { propertyName: 'kind', mapping: { item: url } },
        } } } },
    };
    for (const [caseName, input] of Object.entries(externalInputs)) {
        const filename = caseName + '.json';
        fs.writeFileSync(path.join(workspace, filename), JSON.stringify(input));
        const result = run(tool, [locations, workspace, filename]);
        assert.equal(result.status, 2, result.stderr);
        assert.equal(result.stdout, '');
        assert.equal(result.stderr,
            'Only document-local OpenAPI references are permitted.\n');
        rejected[caseName] = { exit: result.status };
    }
    assert.equal(positive.status, 0, positive.stdout);
    assert.equal(negative.status, 2, negative.stdout);
    assert.match(negative.stdout, /TS2322/);

    console.log(JSON.stringify({
        status: 'passed',
        generatorVersion: '7.13.0',
        compilerVersion: metadata.version,
        cases: {
            generated: { exit: generated.status, field: 'count', type: 'number', literalExamples: true },
            matched: { exit: positive.status },
            mismatched: { exit: negative.status, diagnostic: 'TS2322' },
            ...rejected,
        },
    }, null, 2));
} finally {
    fs.rmSync(workspace, { recursive: true, force: true });
}
