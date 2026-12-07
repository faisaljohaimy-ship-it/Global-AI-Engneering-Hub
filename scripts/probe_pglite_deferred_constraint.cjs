'use strict';

const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');

const runtime = fs.realpathSync(process.argv[2]);
const tool = path.resolve(__dirname, '..', 'tools', 'pglite-deferred-constraint', 'check.cjs');
const temp = fs.mkdtempSync(path.join(tmpdir(), 'gaie-pglite-probe-'));
const workspace = path.join(temp, 'workspace');
fs.mkdirSync(workspace);

try {
    const files = {
        repaired: ['repaired.json', ['commit', [42], [[7, 42]]]],
        rawInteger: ['raw-integer.json', '["commit",[42],[[7,42]]]'],
        roundedDecimal: ['rounded-decimal.json', '["commit",[1.00000000000000001],[[7,1]]]'],
        orphan: ['orphan.json', ['rollback', [], [[7, 42]]]],
        badExpectation: ['mismatch.json', ['commit', [], [[7, 42]]]],
        unsupported: ['unsupported.json', { sql: 'unsupported entry' }],
        outside: ['../outside.json', ['commit', [42], [[7, 42]]]],
    };
    const cases = {};
    for (const [key, [name, fixture]] of Object.entries(files)) {
        fs.writeFileSync(path.resolve(workspace, name), typeof fixture === 'string' ? fixture : JSON.stringify(fixture));
        const result = spawnSync(process.execPath, [tool, runtime, workspace, name], {
            timeout: 10000, encoding: 'utf-8', env: { HOME: temp, LANG: 'C.UTF-8' },
        });
        assert.ifError(result.error);
        cases[key] = { exit: result.status, report: result.stdout ? JSON.parse(result.stdout) : null };
    }
    assert.equal(cases.repaired.exit, 0);
    assert.equal(cases.repaired.report.actual, 'commit');
    assert.equal(cases.repaired.report.sqlstate, null);
    assert.deepEqual(cases.rawInteger, cases.repaired);
    assert.deepEqual(cases.roundedDecimal, { exit: 2, report: null });
    assert.deepEqual(cases.repaired.report.rows, { parents: 2, children: 2 });
    assert.equal(cases.orphan.exit, 0);
    assert.equal(cases.orphan.report.actual, 'rollback');
    assert.equal(cases.orphan.report.sqlstate, '23503');
    assert.deepEqual(cases.orphan.report.rows, { parents: 1, children: 1 });
    assert.equal(cases.badExpectation.exit, 1);
    assert.deepEqual(cases.badExpectation.report, { ...cases.orphan.report, expected: 'commit' });
    assert.deepEqual(cases.unsupported, { exit: 2, report: null });
    assert.deepEqual(cases.outside, { exit: 2, report: null });
    console.log(JSON.stringify({ status: 'passed', version: '0.6.1', cases }, null, 2));
} finally {
    fs.rmSync(temp, { recursive: true, force: true });
}
