// Compare static valid HTML with the same fixture containing a duplicate attribute.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const [install] = process.argv.slice(2);
const tool = fileURLToPath(new URL('../tools/parse5-html-syntax/check.mjs', import.meta.url));
const directory = mkdtempSync(join(tmpdir(), 'f1-parse5-'));
const frame = attribute => '<!doctype html><html lang="ar" dir="rtl"><head><title>مثال</title></head>' +
    '<body><section id="item"' + attribute + '>فقرة</section>' +
    '<script>throw new Error("source only")</script></body></html>';

function inspect(html, expected) {
    writeFileSync(join(directory, 'fixture.html'), html, 'utf8');
    const result = spawnSync(process.execPath, [tool, install, directory, 'fixture.html'], {
        encoding: 'utf8', timeout: 20_000,
    });
    if (result.error) throw result.error;
    const report = JSON.parse(result.stdout);
    assert.equal(result.status, expected, JSON.stringify(report));
    return { exit: result.status, ...report };
}

try {
    const accepted = inspect(frame(''), 0);
    assert.equal(accepted.count, 0);
    const rejected = inspect(frame(' id="other"'), 1);
    assert.deepEqual(rejected.errors.map(item => item.code), ['duplicate-attribute']);
    console.log(JSON.stringify({ status: 'passed', accepted, rejected, script_executed: false }, null, 2));
} finally {
    rmSync(directory, { recursive: true, force: true });
}
