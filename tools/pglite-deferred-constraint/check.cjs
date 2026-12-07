'use strict';

const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const VERSION = '0.6.1';
const PACKAGE_COUNT = 332;
const PACKAGE_BYTES = 26952625;
const PACKAGE_SHA256 = '63c2b8c6de53abeb88fb82dea2a4a65243560f0aaed900cc1df8a3d780d00b27';
const MAX_INPUT = 8192;

function inside(root, name) {
    const target = fs.realpathSync(path.resolve(root, name));
    const relative = path.relative(root, target);
    if (!relative || relative === '..' || relative.startsWith('..' + path.sep) || path.isAbsolute(relative)) {
        throw new Error('path leaves the authorized directory');
    }
    return target;
}

function loadPackage(runtime) {
    const packageRoot = inside(fs.realpathSync(runtime), 'node_modules/@electric-sql/pglite');
    const digest = createHash('sha256');
    let count = 0;
    let total = 0;
    function walk(directory) {
        for (const name of fs.readdirSync(directory).sort()) {
            const item = path.join(directory, name);
            const info = fs.lstatSync(item);
            if (info.isDirectory()) {
                walk(item);
            } else {
                if (!info.isFile() || ++count > PACKAGE_COUNT || (total += info.size) > PACKAGE_BYTES) {
                    throw new Error('unexpected PGlite package member');
                }
                const hash = createHash('sha256').update(fs.readFileSync(item)).digest('hex');
                digest.update(path.relative(packageRoot, item) + '\0' + hash + '\n');
            }
        }
    }
    walk(packageRoot);
    if (count !== PACKAGE_COUNT || total !== PACKAGE_BYTES || digest.digest('hex') !== PACKAGE_SHA256) {
        throw new Error('expected the reviewed PGlite 0.6.1 package bytes');
    }
    return require(path.join(packageRoot, 'dist/index.cjs')).PGlite;
}

function readFixture(workspace, name) {
    const file = inside(fs.realpathSync(workspace), name);
    const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
    let fixture;
    try {
        const info = fs.fstatSync(fd);
        if (!info.isFile() || info.size > MAX_INPUT) throw new Error('expected a JSON fixture up to 8 KiB');
        const content = Buffer.alloc(MAX_INPUT + 1);
        let offset = 0;
        while (offset < content.length) {
            const read = fs.readSync(fd, content, offset, content.length - offset, null);
            if (!read) break;
            offset += read;
        }
        if (offset > MAX_INPUT) throw new Error('fixture grew beyond 8 KiB');
        const text = new TextDecoder('utf-8', { fatal: true }).decode(content.subarray(0, offset));
        fixture = JSON.parse(text, (key, value, context) => {
            if (typeof value === 'number' && !/^(?:[1-9][0-9]{0,5}|1000000)$/.test(context?.source ?? '')) {
                throw new Error('expected a canonical positive integer token');
            }
            return value;
        });
    } finally {
        fs.closeSync(fd);
    }
    if (!Array.isArray(fixture) || fixture.length !== 3) throw new Error('malformed transaction fixture');
    const [expected, parents, children] = fixture;
    const validKey = value => Number.isInteger(value) && value > 0 && value <= 1000000;
    if (!['commit', 'rollback'].includes(expected) || !Array.isArray(parents) || parents.length > 32 ||
        !parents.every(validKey) || new Set(parents).size !== parents.length ||
        !Array.isArray(children) || children.length < 1 || children.length > 32 ||
        !children.every(pair => Array.isArray(pair) && pair.length === 2 && pair.every(validKey)) ||
        new Set(children.map(pair => pair[0])).size !== children.length) {
        throw new Error('invalid synthetic transaction identifiers or expectation');
    }
    return { expected, parents, children };
}

async function evaluate(PGlite, fixture) {
    const db = new PGlite();
    try {
        await db.exec(
            'CREATE TABLE parents (id INT PRIMARY KEY);' +
            'CREATE TABLE children (' +
            'id INT PRIMARY KEY, parent_id INT NOT NULL REFERENCES parents(id) DEFERRABLE INITIALLY DEFERRED);' +
            'INSERT INTO parents VALUES (0); INSERT INTO children VALUES (0, 0);',
        );
        const postgres = (await db.query("SELECT current_setting('server_version') AS version")).rows[0].version;
        let actual = 'commit';
        let sqlstate = null;
        let phase = 'statement';
        try {
            await db.exec('BEGIN');
            for (const [id, parent] of fixture.children) {
                await db.query('INSERT INTO children VALUES ($1, $2)', [id, parent]);
            }
            for (const id of fixture.parents) {
                await db.query('INSERT INTO parents VALUES ($1)', [id]);
            }
            phase = 'commit';
            await db.exec('COMMIT');
        } catch (error) {
            if (phase !== 'commit' || error.code !== '23503') throw error;
            sqlstate = error.code;
            actual = 'rollback';
        }
        const rows = (await db.query(
            'SELECT (SELECT COUNT(*)::INT FROM parents) AS parents, (SELECT COUNT(*)::INT FROM children) AS children',
        )).rows[0];
        if (rows.parents !== (actual === 'commit' ? fixture.parents.length + 1 : 1) ||
            rows.children !== (actual === 'commit' ? fixture.children.length + 1 : 1)) {
            throw new Error('unexpected final PostgreSQL rows');
        }
        return { version: VERSION, postgres, expected: fixture.expected, actual, sqlstate, rows };
    } finally {
        await db.close();
    }
}

async function main() {
    const [runtime, workspace, name] = process.argv.slice(2);
    if (process.argv.length !== 5) throw new Error('expected runtime, workspace and fixture');
    const fixture = readFixture(workspace, name);
    const verdict = await evaluate(loadPackage(runtime), fixture);
    process.stdout.write(JSON.stringify(verdict) + '\n');
    if (verdict.actual !== verdict.expected) process.exitCode = 1;
}

main().catch(() => {
    process.stderr.write('Expected the reviewed PGlite package and a bounded local fixture.\n');
    process.exitCode = 2;
});
