// Generated local fixtures only. No live profiles, model calls or installs.
import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';

const args = Object.fromEntries(process.argv.slice(2).reduce((pairs, value, i, all) => {
  if (value.startsWith('--')) pairs.push([value.slice(2), all[i + 1]]);
  return pairs;
}, []));
for (const key of ['modules', 'html-dir', 'output']) {
  if (!args[key]) throw Error(`--${key} is required`);
}
const req = createRequire(path.join(path.resolve(args.modules), '_report_qa.cjs'));
const {chromium} = req('playwright');
const htmlFiles = (await fs.readdir(args['html-dir'])).filter(name => name.endsWith('.html'));
assert.ok(htmlFiles.length, 'HTML layout fixtures are required');
const fixtures = [...(args.catalog ? [{label: 'work-catalog', file: args.catalog}] : []), ...htmlFiles.map(name => ({
  label: path.basename(name, '.html'), file: path.join(args['html-dir'], name)
}))];
await fs.mkdir(args.output, {recursive: true});
const browser = await chromium.launch({channel: 'chrome', headless: true});
const results = [];
try {
  const page = await browser.newPage();
  const errors = [], external = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => { if (/^https?:/.test(request.url())) external.push(request.url()); });
  await page.emulateMedia({reducedMotion: 'reduce'});
  for (const fixture of fixtures) {
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({width, height: 1000});
      await page.goto(pathToFileURL(path.resolve(fixture.file)).href);
      await page.evaluate(() => document.fonts.ready);
      const measured = await page.evaluate(() => ({
        width: document.documentElement.clientWidth,
        scrollWidth: document.documentElement.scrollWidth,
        invalidText: document.body.innerText.includes('\uFFFD'),
        tableRegions: [...document.querySelectorAll('[role="region"][tabindex="0"]')]
          .filter(el => el.querySelector('table')).map(el => ({
            width: el.clientWidth, scrollWidth: el.scrollWidth,
            height: el.clientHeight, scrollHeight: el.scrollHeight,
            overflowX: getComputedStyle(el).overflowX,
            overflowY: getComputedStyle(el).overflowY,
            label: el.getAttribute('aria-label')
          }))
      }));
      assert.ok(measured.scrollWidth <= measured.width + 1, `${fixture.label} ${width}: page overflow`);
      assert.equal(measured.invalidText, false, `${fixture.label}: broken Unicode`);
      if (fixture.label === 'kpis') {
        const grids = await page.locator('.kpis').evaluateAll(nodes => nodes.map(el => {
          const cards = [...el.querySelectorAll('.kpi')];
          const box = el.getBoundingClientRect(), last = cards.at(-1).getBoundingClientRect();
          return {count: cards.length, columns: getComputedStyle(el).gridTemplateColumns.split(' ').length,
            lastLeft: last.left, lastRight: last.right, left: box.left, right: box.right,
            labels: cards.map(card => ({text: card.innerText.trim(), opacity: getComputedStyle(card).opacity}))};
        }));
        assert.equal(grids.length, 6, 'Exercise one through six KPI cards');
        for (const grid of grids) {
          assert.equal(grid.columns, width <= 760 ? 2 : 3, `Do not create implicit columns: ${JSON.stringify({width, ...grid})}`);
          assert.ok(Math.abs(grid.right - grid.lastRight) <= 1, `KPI ${grid.count}: right gap`);
          if ((width <= 760 ? [1, 3, 5] : [1, 3, 6]).includes(grid.count)) {
            assert.ok(Math.abs(grid.left - grid.lastLeft) <= 1, `KPI ${grid.count}: lone row must fill grid`);
          }
          assert.ok(grid.labels.every(label => label.text && Number(label.opacity) > 0), 'KPI text must be visible');
        }
      }
      if (fixture.label === 'work-catalog') {
        const reportState = await page.evaluate(() => ({
          fontLoaded: [...document.fonts].some(font => font.family.replaceAll('"', '').replaceAll("'", '') === 'Noto Sans KR' && font.status === 'loaded'),
          brokenAnchors: [...document.querySelectorAll('a[href^="#"]')].filter(a => !document.getElementById(decodeURIComponent(a.hash.slice(1)))).map(a => a.hash)
        }));
        assert.equal(reportState.fontLoaded, true, 'Offline Korean font must load');
        assert.deepEqual(reportState.brokenAnchors, [], 'Source links must reach existing session rows');
        assert.ok(measured.tableRegions.length, 'Catalog tables must be keyboard-accessible scroll regions');
        assert.ok(measured.tableRegions.some(region => region.scrollHeight > region.height), 'Long table must scroll vertically inside its region');
        for (const region of measured.tableRegions) {
          assert.ok(['auto', 'scroll'].includes(region.overflowX));
          assert.ok(region.label, 'Scroll region needs an accessible label');
        }
        const region = page.locator('[role="region"][tabindex="0"]').filter({has: page.locator('table')}).first();
        await region.focus();
        assert.equal(await region.evaluate(el => el === document.activeElement), true);
        if (width === 390) {
          const scrolling = page.locator('[role="region"][tabindex="0"]').filter({has: page.locator('table')});
          let found = false;
          for (const item of await scrolling.all()) {
            const moves = await item.evaluate(el => {
              el.scrollLeft = 150;
              return el.scrollLeft > 0;
            });
            if (moves) { found = true; break; }
          }
          assert.ok(found, 'Narrow catalog uses internal horizontal table scrolling');
        }
      }
      await page.evaluate(() => window.scrollTo(0, 0));
      if (fixture.label === 'work-catalog' || width === 1440) {
        await page.screenshot({path: path.join(args.output, `${fixture.label}-${width}.png`)});
      }
      if (fixture.label === 'work-catalog') {
        const flow = page.locator('.workflow-card').first();
        if (await flow.count()) {
          await flow.scrollIntoViewIfNeeded();
          await page.screenshot({path: path.join(args.output, `work-flow-${width}.png`)});
        }
        const table = page.locator('[role="region"][tabindex="0"]').filter({has: page.locator('table')}).first();
        await table.scrollIntoViewIfNeeded();
        await page.screenshot({path: path.join(args.output, `work-table-${width}.png`)});
      }
      results.push({fixture: fixture.label, viewport: width, ...measured});
    }
  }
  assert.deepEqual(errors, [], 'No browser errors');
  assert.deepEqual(external, [], 'Offline fixtures must not fetch external resources');
  await fs.writeFile(path.join(args.output, 'layout-results.json'), JSON.stringify({results, errors, external}, null, 2));
  console.log(JSON.stringify({passed: results.length, files: fixtures.length, errors: 0, external: 0}));
} finally {
  await browser.close();
}
