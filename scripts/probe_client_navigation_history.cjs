// Confirm browser history and visible route state stay aligned in a local SPA.
const assert = require('node:assert/strict');
const { once } = require('node:events');
const { createServer } = require('node:http');
const { createRequire } = require('node:module');
const { resolve } = require('node:path');

function fixture(broken) {
    return `<!doctype html><html lang="en">
      <head><meta charset="utf-8"><title>Local history fixture</title></head>
      <body><main><h1></h1><a href="/details">Open details</a></main></body>
      <script>
        const render = () => {
          document.querySelector('h1').textContent =
            location.pathname === '/details' ? 'Details' : 'List';
        };
        document.querySelector('a').addEventListener('click', event => {
          event.preventDefault();
          history.pushState({}, '', '/details');
          render();
        });
        ${broken ? '' : "window.addEventListener('popstate', render);"}
        render();
      </script></html>`;
}

async function exercise(browser, broken) {
    const server = createServer((request, response) => {
        if (request.method === 'GET' && ['/list', '/details'].includes(request.url)) {
            response.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' });
            response.end(fixture(broken));
        } else {
            response.writeHead(404).end();
        }
    });
    const listening = once(server, 'listening');
    server.listen(0, '127.0.0.1');
    await listening;
    const origin = `http://127.0.0.1:${server.address().port}`;
    let context;
    try {
        context = await browser.newContext();
        const page = await context.newPage();
        page.setDefaultTimeout(5_000);
        await page.route('**/*', route => {
            const url = new URL(route.request().url());
            return url.origin === origin ? route.continue() : route.abort();
        });
        const result = {};
        const observe = async (action, path) => {
            await page.waitForURL(origin + path);
            result[action] = { path: new URL(page.url()).pathname, heading: await page.locator('h1').innerText() };
        };
        const list = await page.goto(origin + '/list');
        assert.equal(list.status(), 200);
        await observe('initial', '/list');
        await page.getByRole('link', { name: 'Open details' }).click();
        await observe('link', '/details');
        await page.goBack();
        await observe('back', '/list');
        await page.goForward();
        await observe('forward', '/details');
        const reload = await page.reload();
        assert.equal(reload.status(), 200);
        await observe('reload', '/details');
        const direct = await page.goto(origin + '/details');
        assert.equal(direct.status(), 200);
        await observe('direct', '/details');
        return result;
    } finally {
        if (context) await context.close();
        await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
    }
}

async function main() {
    const [, , installRoot, executablePath] = process.argv;
    const local = createRequire(resolve(installRoot, 'package.json'));
    const { version } = local('playwright/package.json');
    assert.equal(version, '1.65.1');
    const { chromium } = local('playwright');
    const browser = await chromium.launch({ executablePath, headless: true, timeout: 15_000 });
    try {
        const accepted = await exercise(browser, false);
        const detail = { path: '/details', heading: 'Details' };
        const list = { path: '/list', heading: 'List' };
        assert.deepEqual(accepted, { initial: list, link: detail, back: list, forward: detail, reload: detail, direct: detail });
        const regression = await exercise(browser, true);
        assert.deepEqual(regression.back, { path: '/list', heading: 'Details' });
        assert.deepEqual(regression.forward, detail);
        console.log(JSON.stringify({
            status: 'passed', browser: browser.version(), playwright: version, network: 'isolated loopback only',
            accepted, regression,
        }, null, 2));
    } finally {
        await browser.close();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
