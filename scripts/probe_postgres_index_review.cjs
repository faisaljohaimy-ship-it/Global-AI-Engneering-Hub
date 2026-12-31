// Compare two PostgreSQL plans on a disposable synthetic PGlite database.
const assert = require('node:assert/strict');
const { createRequire } = require('node:module');
const { readFileSync, realpathSync } = require('node:fs');
const { resolve, sep } = require('node:path');

function scans(node) {
    return [node['Node Type'], ...(node.Plans || []).flatMap(scans)];
}

async function main() {
    const root = realpathSync(process.argv[2]);
    const local = createRequire(resolve(root, 'package.json'));
    const packageRoot = realpathSync(resolve(root, 'node_modules/@electric-sql/pglite'));
    const entrypoint = realpathSync(local.resolve('@electric-sql/pglite'));
    assert.ok(packageRoot.startsWith(root + sep) && entrypoint.startsWith(packageRoot + sep));
    const { version } = JSON.parse(readFileSync(resolve(packageRoot, 'package.json'), 'utf8'));
    assert.equal(version, '0.6.1');
    const { PGlite } = local(entrypoint);
    const db = new PGlite();
    try {
        await db.exec('CREATE TABLE orders (id int PRIMARY KEY, customer_id int NOT NULL);' +
            'INSERT INTO orders SELECT g, g % 5000 FROM generate_series(1, 50000) AS g; ANALYZE orders');
        const query = 'SELECT id FROM orders WHERE customer_id = 420 ORDER BY id';
        const plan = async () => scans((await db.query('EXPLAIN (FORMAT JSON) ' + query)).rows[0]['QUERY PLAN'][0].Plan);
        const before = await plan();
        const original = (await db.query(query)).rows;
        await db.exec('CREATE INDEX orders_customer_id_idx ON orders(customer_id); ANALYZE orders');
        const after = await plan();
        const indexed = (await db.query(query)).rows;
        assert.ok(before.includes('Seq Scan'));
        assert.ok(after.some(type => /Index.*Scan/.test(type)));
        assert.equal(original.length, 10);
        assert.deepEqual(indexed, original);
        console.log(JSON.stringify({status: 'passed', version, before, after, rows: indexed.length}, null, 2));
    } finally {
        await db.close();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
