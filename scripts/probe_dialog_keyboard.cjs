// Exercise a real browser keyboard against an Arabic RTL modal dialog.
const assert = require('node:assert/strict');
const { readFileSync, realpathSync } = require('node:fs');
const { createRequire } = require('node:module');
const { resolve } = require('node:path');

const fixture = `<html lang="ar" dir="rtl">
  <head><title>اختبار لوحة المفاتيح</title></head>
  <body>
    <button id="open">فتح خيارات العرض</button>
    <button id="outside">تحديث</button>
    <dialog id="modal" aria-labelledby="heading">
      <h1 id="heading">خيارات العرض</h1>
      <button id="first" autofocus>العرض الافتراضي</button>
      <button id="close">إغلاق</button>
    </dialog>
  </body></html>`;

async function exercise(page, broken) {
    await page.setContent(fixture);
    await page.evaluate(({ broken }) => {
        const opener = document.querySelector('#open');
        const modal = document.querySelector('#modal');
        const first = document.querySelector('#first');
        const close = document.querySelector('#close');
        opener.onclick = () => modal.showModal();
        close.onclick = () => modal.close();
        modal.onclose = () => {
            (broken ? document.querySelector('#outside') : opener).focus();
            modal.dataset.closed = 'true';
        };
        modal.onkeydown = event => {
            if (event.key !== 'Tab') return;
            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                close.focus();
            } else if (!event.shiftKey && document.activeElement === close) {
                event.preventDefault();
                first.focus();
            }
        };
        opener.focus();
    }, { broken });

    const focused = () => page.evaluate(() => document.activeElement.id);
    const step = async (key, expected, seen) => {
        await page.keyboard.press(key);
        const target = await focused();
        seen.push({ key, target });
        assert.equal(target, expected, 'Unexpected focus after ' + key);
    };

    const focusOrder = [];
    await step('Enter', 'first', focusOrder);
    await page.getByRole('dialog', { name: 'خيارات العرض' }).waitFor();
    await step('Tab', 'close', focusOrder);
    await step('Tab', 'first', focusOrder);
    await step('Shift+Tab', 'close', focusOrder);
    await step('Shift+Tab', 'first', focusOrder);
    await page.keyboard.press('Escape');
    await page.locator('#modal[data-closed="true"]').waitFor({ state: 'attached' });
    assert.equal(await page.getByRole('dialog').count(), 0);

    return { focusOrder, restored: await focused() };
}

async function main() {
    const [, , installRoot, executablePath] = process.argv;
    const root = realpathSync(installRoot);
    const local = createRequire(resolve(root, 'package.json'));
    const manifest = JSON.parse(readFileSync(local.resolve('playwright/package.json'), 'utf8'));
    assert.equal(manifest.version, '1.65.1');
    const { chromium } = local('playwright');
    const browser = await chromium.launch({ executablePath, headless: true, timeout: 15_000 });
    try {
        const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
        page.setDefaultTimeout(5_000);
        await page.route('**/*', route => route.abort());
        const accepted = await exercise(page, false);
        assert.equal(accepted.restored, 'open');
        const rejected = await exercise(page, true);
        assert.notEqual(rejected.restored, 'open');
        assert.equal(rejected.restored, 'outside');
        console.log(JSON.stringify({
            status: 'passed',
            browser: browser.version(),
            playwright: manifest.version,
            viewport: page.viewportSize(),
            document: await page.locator('html').evaluate(root => ({ language: root.lang, direction: root.dir })),
            accepted,
            rejected: { ...rejected, regression: 'Focus left the opener after Escape.' },
        }, null, 2));
    } finally {
        await browser.close();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
