'use strict';

const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { mkdtempSync, mkdirSync, rmSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');

const [runtime] = process.argv.slice(2);
assert.ok(runtime, 'usage: node scripts/probe_json_contract_review.cjs RUNTIME_DIR');
const tool = path.resolve(__dirname, '..', 'tools', 'ajv-json-contract', 'validate.cjs');
const temp = mkdtempSync(path.join(tmpdir(), 'gaie-ajv-probe-'));
const workspace = path.join(temp, 'workspace');
mkdirSync(workspace);

const schema = {
    $schema: 'http://json-schema.org/draft-07/schema#',
    type: 'object',
    properties: { count: { type: 'integer', minimum: 1 } },
    required: ['count'],
    additionalProperties: false,
};
function write(filename, value) {
    writeFileSync(path.resolve(workspace, filename), JSON.stringify(value));
}

function run(schemaFile, payloadFile) {
    const result = spawnSync(process.execPath, [tool, runtime, workspace, schemaFile, payloadFile], {
        encoding: 'utf-8',
        env: { HOME: tmpdir(), LANG: 'C.UTF-8' },
        timeout: 5000,
    });
    assert.ifError(result.error);
    return { exit: result.status, result: result.stdout ? JSON.parse(result.stdout) : null };
}

try {
    write('schema.json', schema);
    write('async.json', { ...schema, $async: true });
    write('unrecognized-keyword.json', { ...schema, onlyInteger: true });
    write('required.json', { count: 3 });
    write('wrong-type.json', { count: '3' });
    write('../outside.json', { count: 3 });

    const cases = {
        valid: run('schema.json', 'required.json'),
        wrongType: run('schema.json', 'wrong-type.json'),
        asyncSchema: run('async.json', 'wrong-type.json'),
        invalidSchema: run('unrecognized-keyword.json', 'required.json'),
        outsideWorkspace: run('schema.json', '../outside.json'),
    };
    assert.deepEqual(cases, {
        valid: { exit: 0, result: { status: 'valid', version: '8.20.0' } },
        wrongType: { exit: 1, result: { status: 'invalid', version: '8.20.0', keyword: 'type', instancePath: '/count' } },
        asyncSchema: { exit: 2, result: null },
        invalidSchema: { exit: 2, result: null },
        outsideWorkspace: { exit: 2, result: null },
    });
    console.log(JSON.stringify({ status: 'passed', version: '8.20.0', cases }, null, 2));
} finally {
    rmSync(temp, { recursive: true, force: true });
}
