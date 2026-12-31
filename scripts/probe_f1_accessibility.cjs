// Drive pinned Playwright and axe against a synthetic Arabic RTL page.
const assert = require('node:assert/strict');
const { createRequire } = require('node:module');
const { resolve } = require('node:path');

async function main() {
    const [, , toolDirectory, executablePath] = process.argv;
    const local = createRequire(resolve(toolDirectory, 'package.json'));
    const { chromium } = local('playwright');
    const axe = local('axe-core');
    const browser = await chromium.launch({ executablePath, headless: true });
    try {
        const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
        await page.route('**/*', route => route.abort());
        await page.setContent('<html lang="ar" dir="rtl"><head><title>اختبار</title></head>' +
            '<body><main><h1>لوحة الاختبار</h1><button id="refresh"></button></main></body></html>');
        await page.addScriptTag({ content: axe.source });
        const scan = () => page.evaluate(async () => {
            const result = await axe.run();
            return result.violations.map(item => ({ id: item.id, targets: item.nodes.map(node => node.target) }));
        });
        const before = await scan();
        assert.deepEqual(before, [{ id: 'button-name', targets: [['#refresh']] }]);
        await page.locator('#refresh').evaluate(button => { button.textContent = 'تحديث'; });
        const after = await scan();
        assert.deepEqual(after, []);
        const document = await page.locator('html').evaluate(root => ({ language: root.lang, direction: root.dir }));
        assert.deepEqual(document, { language: 'ar', direction: 'rtl' });
        console.log(JSON.stringify({
            status: 'passed', browser: browser.version(), axe: axe.version,
            document, viewport: page.viewportSize(), before, after,
        }, null, 2));
    } finally {
        await browser.close();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
