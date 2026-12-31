// Capture a stable UI twice and reject an intentional layout regression.
const assert = require('node:assert/strict');
const { mkdtempSync, rmSync } = require('node:fs');
const { createRequire } = require('node:module');
const { tmpdir } = require('node:os');
const { join, resolve } = require('node:path');
const { spawnSync } = require('node:child_process');

async function main() {
    const [, , playwrightRoot, executablePath, pixelmatchRoot] = process.argv;
    const local = createRequire(resolve(playwrightRoot, 'package.json'));
    const { version } = local('playwright/package.json');
    assert.equal(version, '1.65.1');
    const { chromium } = local('playwright');
    const images = mkdtempSync(join(tmpdir(), 'f1-screen-drift-'));
    let browser;
    try {
        browser = await chromium.launch({ executablePath, headless: true, timeout: 15_000 });
        const viewport = { width: 320, height: 180 };
        const page = await browser.newPage({ viewport, deviceScaleFactor: 1 });
        page.setDefaultTimeout(5_000);
        await page.route('**/*', route => route.abort());
        await page.setContent('<meta charset="utf-8"><style>body{margin:0;background:white}' +
            '#panel{width:160px;height:80px;position:absolute;left:32px;top:32px;background:#15c}</style>' +
            '<div id="panel"></div>');
        const screenshot = file => page.screenshot({ path: join(images, file), animations: 'disabled' });
        await screenshot('baseline.png');
        await screenshot('same.png');
        await page.locator('#panel').evaluate(panel => { panel.style.left = '56px'; });
        await screenshot('shifted.png');

        const diff = (file, budget, expectedCode) => {
            const executable = resolve(__dirname, '../tools/pixelmatch/diff.mjs');
            const result = spawnSync(process.execPath, [executable, pixelmatchRoot, images, 'baseline.png', file, budget], {
                encoding: 'utf8',
                timeout: 10_000,
            });
            if (result.error) throw result.error;
            assert.equal(result.status, expectedCode, result.stderr);
            return result.stdout ? JSON.parse(result.stdout) : { error: result.stderr.trim() };
        };
        const stable = diff('same.png', 0, 0);
        assert.equal(stable.changedPixels, 0);
        const regression = diff('shifted.png', 1000, 1);
        assert.equal(regression.changedPixels, 3840);
        await page.setViewportSize({ width: 321, height: 180 });
        await screenshot('wrong-dimensions.png');
        const invalid = diff('wrong-dimensions.png', 0, 2);
        assert.match(invalid.error, /same dimensions/);
        const outside = diff('/etc/hosts', 0, 2);
        assert.match(outside.error, /outside the authorized/);
        console.log(JSON.stringify({
            status: 'passed', browser: browser.version(), playwright: version,
            pixelmatch: '8.0.0', pngjs: '7.0.0', viewport, stable, regression, invalid, outside,
        }, null, 2));
    } finally {
        if (browser) await browser.close();
        rmSync(images, { recursive: true, force: true });
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
