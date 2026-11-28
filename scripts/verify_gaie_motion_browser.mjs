// Reproduce one Motion Studio CPU budget check with a reviewed Playwright runtime.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { serve } from '../motion-library/verify/serve.mjs';

const [recipe, ...extra] = process.argv.slice(2);
if (extra.length || !recipe || !/^[a-z0-9][a-z0-9-]*$/.test(recipe)) {
  console.error('Usage: [MOTION_BROWSER=firefox|chromium|webkit] node scripts/verify_gaie_motion_browser.mjs <motion-recipe-id>');
  process.exit(2);
}

const root = resolve(fileURLToPath(new URL('..', import.meta.url)));
const verifierDirectory = resolve(root, 'motion-library/verify');
const pinned = JSON.parse(readFileSync(resolve(verifierDirectory, 'package.json'), 'utf8')).devDependencies.playwright;
const packageDirectory = process.env.MOTION_PLAYWRIGHT_PACKAGE ?? verifierDirectory;
const require = createRequire(resolve(packageDirectory, 'package.json'));
const playwrightVersion = require('playwright/package.json').version;
assert.equal(playwrightVersion, pinned, 'Use the reviewed Playwright version');
const playwright = require('playwright');
const browserName = process.env.MOTION_BROWSER ?? 'firefox';
assert(['firefox', 'chromium', 'webkit'].includes(browserName), 'Select a reviewed Playwright browser');

const profiles = [
  { viewport: { width: 390, height: 844 }, language: 'ar', direction: 'rtl', quality: 'mobile' },
  { viewport: { width: 1280, height: 900 }, language: 'en', direction: 'ltr', quality: 'balanced' },
];
const samples = 12;
const budgetMs = 1000 / 60;
const results = [];
const browser = await playwright[browserName].launch();
try {
  const server = await serve(root);
  try {
    for (const profile of profiles) {
      const page = await browser.newPage({ viewport: profile.viewport, reducedMotion: 'no-preference' });
      const errors = [];
      try {
        page.on('pageerror', (error) => errors.push(String(error)));
        await page.route('**/*', (route) => {
          const url = new URL(route.request().url());
          if (url.origin === server.origin || ['data:', 'blob:'].includes(url.protocol)) return route.continue();
          errors.push(`External request: ${url.origin}`);
          return route.abort();
        });
        await page.goto(`${server.origin}/motion-studio/index.html`);
        await page.waitForFunction(() => document.documentElement.dataset.studioReady === 'true');
        await page.locator('#reduced').selectOption('full');
        await page.locator('#language').selectOption(profile.language);
        await page.locator('#direction').selectOption(profile.direction);
        await page.locator('#profile').selectOption(profile.quality);
        await page.locator('#intensity').fill('75');
        await page.locator('#intensity').dispatchEvent('input');

        const benchmark = await page.evaluate(({ recipe, samples }) => {
          const studio = window.__motionStudio;
          studio.select(recipe);
          for (const progress of [.17, .5, .83]) {
            studio.preview(progress);
            const canvas = document.querySelector('#stage canvas');
            canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height);
          }
          return studio.benchmark(samples);
        }, { recipe, samples });
        const passed = errors.length === 0 && benchmark.frames === samples &&
          benchmark.kind === 'synchronous-sampling-and-draw' && benchmark.budget_ms === budgetMs &&
          benchmark.production_fps_verified === false &&
          benchmark.within_cpu_budget === true && Number.isFinite(benchmark.p95_ms) && benchmark.p95_ms <= budgetMs;
        results.push({ ...profile, benchmark, passed, errors });
      } finally {
        await page.close();
      }
    }
  } finally {
    server.close();
  }

  const passed = results.length === profiles.length && results.every((result) => result.passed);
  console.log(JSON.stringify({
    recipe, passed, scope: 'single-recipe diagnostic', browser: browserName, browserVersion: browser.version(),
    playwright: playwrightVersion, node: process.version, results,
  }, null, 2));
  if (!passed) process.exitCode = 1;
} finally {
  await browser.close();
}
