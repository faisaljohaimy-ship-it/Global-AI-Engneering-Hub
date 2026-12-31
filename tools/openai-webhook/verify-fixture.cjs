'use strict';

const assert = require('node:assert/strict');
const { createHmac, randomBytes } = require('node:crypto');
const { realpathSync } = require('node:fs');
const { createRequire } = require('node:module');
const path = require('node:path');

const VERSION = '7.69.0';

async function main() {
    const [runtimePath] = process.argv.slice(2);
    assert.equal(process.argv.length, 3, 'usage: node verify-fixture.cjs RUNTIME_DIR');
    const runtime = realpathSync(runtimePath);
    const prefix = path.join(runtime, 'node_modules', 'openai') + path.sep;
    const local = createRequire(path.join(runtime, 'package.json'));
    const metadata = realpathSync(path.join(prefix, 'package.json'));
    const entrypoint = realpathSync(local.resolve('openai'));
    assert.ok(metadata.startsWith(prefix) && entrypoint.startsWith(prefix));
    assert.equal(local(metadata).version, VERSION);
    const OpenAI = local(entrypoint);

    // Deliberately use fixture-only signing material and a fetch stub that refuses all requests.
    const fixtureBytes = randomBytes(32);
    let fetchCalls = 0;
    const client = new OpenAI({
        apiKey: async () => {
            throw new Error('API credentials are unavailable during this fixture');
        },
        webhookSecret: 'whsec_' + fixtureBytes.toString('base64'),
        fetch: async () => {
            fetchCalls++;
            throw new Error('network is forbidden during this fixture');
        },
    });

    const id = 'fixture_message';
    const timestamp = Math.floor(Date.now() / 1000).toString();
    const raw = JSON.stringify({ type: 'response.completed', data: { id: 'fixture_response' } });
    const signature = createHmac('sha256', fixtureBytes)
        .update([id, timestamp, raw].join('.'))
        .digest('base64');
    const headers = {
        'webhook-id': id,
        'webhook-timestamp': timestamp,
        'webhook-signature': 'v1,' + signature,
    };

    const event = await client.webhooks.unwrap(raw, headers);
    assert.equal(event.type, 'response.completed');
    assert.equal(event.data.id, 'fixture_response');
    await assert.rejects(
        () => client.webhooks.unwrap(raw + '\n', headers),
        OpenAI.InvalidWebhookSignatureError,
    );
    assert.equal(fetchCalls, 0);

    console.log(JSON.stringify({
        status: 'passed',
        version: VERSION,
        cases: { signedEvent: 'accepted', changedBody: 'rejected' },
        networkCalls: fetchCalls,
    }, null, 2));
}

main().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
