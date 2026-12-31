// Measure overflow on identical Arabic RTL fixtures at three viewport widths.
const assert = require('node:assert/strict');
const { createRequire } = require('node:module');
const { resolve } = require('node:path');

function fixture(broken) {
    return `<!doctype html><html lang="ar" dir="rtl">
      <head><meta charset="utf-8"><title>مراجعة العرض</title>
      <style>
        body { margin: 0; padding: 8px; }
        main { display: grid; grid-template-columns: 1fr; }
        section { min-inline-size: 0; overflow-wrap: anywhere; }
        .broken section { min-inline-size: 410px; }
      </style></head>
      <body class="${broken ? 'broken' : ''}">
        <main><section id="card">
          <h1>بطاقة تعريف التقرير</h1>
          <p>${'معرفالتقرير'.repeat(11)}</p>
          <button>مراجعة التفاصيل</button>
        </section></main>
      </body></html>`;
}

async function measure(page, widths, broken) {
    const result = [];
    for (const width of widths) {
        await page.setViewportSize({ width, height: 720 });
        await page.setContent(fixture(broken));
        const measurement = await page.evaluate(() => {
            const root = document.documentElement;
            const card = document.querySelector('#card');
            const bounds = card.getBoundingClientRect();
            const viewport = root.clientWidth;
            return {
                viewport,
                documentWidth: root.scrollWidth,
                overflow: root.scrollWidth - viewport,
                cardOutsideViewport: bounds.left < 0 || bounds.right > viewport,
                language: root.lang,
                direction: getComputedStyle(root).direction,
            };
        });
        assert.equal(measurement.viewport, width);
        assert.equal(measurement.language, 'ar');
        assert.equal(measurement.direction, 'rtl');
        result.push(measurement);
    }
    return result;
}

async function main() {
    const [, , installRoot, executablePath] = process.argv;
    const local = createRequire(resolve(installRoot, 'package.json'));
    const { version } = local('playwright/package.json');
    assert.equal(version, '1.65.1');
    const { chromium } = local('playwright');
    const browser = await chromium.launch({ executablePath, headless: true, timeout: 15_000 });
    try {
        const page = await browser.newPage({ deviceScaleFactor: 1 });
        page.setDefaultTimeout(5_000);
        await page.route('**/*', route => route.abort());
        const widths = [320, 390, 768];
        const accepted = await measure(page, widths, false);
        const regression = await measure(page, widths, true);
        const outside = result => result.overflow > 0 && result.cardOutsideViewport;
        assert.ok(accepted.every(result => result.overflow === 0 && !result.cardOutsideViewport));
        assert.deepEqual(regression.filter(outside).map(result => result.viewport), [320, 390]);
        assert.equal(regression[2].overflow, 0);
        assert.equal(regression[2].cardOutsideViewport, false);
        console.log(JSON.stringify({
            status: 'passed', browser: browser.version(), playwright: version,
            mode: 'Chromium viewport emulation at device scale 1', accepted, regression,
        }, null, 2));
    } finally {
        await browser.close();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
