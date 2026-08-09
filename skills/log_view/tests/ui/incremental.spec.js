const fs = require('fs/promises');
const path = require('path');
const { execFileSync } = require('child_process');
const { test, expect } = require('@playwright/test');
const { SKILL_ROOT, createWorkspace, writeFile, fetchJson, waitFor, startRegistry, stopRegistry } = require('./helpers');

test('DeepSeek-generated experiment files appear through refresh and revision delta', async ({ page }, testInfo) => {
  const workspace = await createWorkspace('incremental');
  let service;
  try {
    await writeFile(workspace, '.worklog/seed/trials/before/seed-before.csv', 'metric,value\nseed,1\n');
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total === 1);
    const before = (await fetchJson(`${service.baseUrl}/api/meta`)).revision;

    await page.goto(service.baseUrl);
    await expect(page.locator('#tbody')).toContainText('seed-before.csv');

    const generator = path.join(SKILL_ROOT, 'tests/e2e/generate_opencode_fixture.sh');
    const output = execFileSync('bash', [generator, workspace], {
      cwd: SKILL_ROOT,
      encoding: 'utf8',
      timeout: 180_000,
      env: { ...process.env },
    });
    const generatedLine = output.split('\n').find(line => line.startsWith('generated_csv='));
    expect(generatedLine).toBeTruthy();
    const generatedCsv = path.basename(generatedLine.slice('generated_csv='.length));
    const transcript = await fs.readFile(path.join(workspace, 'event_layer/opencode_deepseek_fixture.log'), 'utf8');
    expect(transcript).toContain('model=Internal-DS/deepseek/deepseek-v4-flash');
    expect(transcript).toMatch(/generated_files=1[2-9][0-9]/);

    const manifestName = 'deepseek_generation_manifest.json';
    await waitFor(async () => {
      const meta = await fetchJson(`${service.baseUrl}/api/meta`);
      return meta.revision > before && meta.total >= 121;
    }, 30_000, 150);
    const delta = await waitFor(async () => {
      const sync = await fetchJson(`${service.baseUrl}/api/sync?since=${before}`);
      return sync.upserts.some(entry => entry.path.endsWith(manifestName)) ? sync : null;
    }, 30_000, 150);
    expect(delta.upserts.some(entry => entry.path.endsWith(manifestName))).toBeTruthy();

    // A literal browser reload must hydrate its cache and then ask only for
    // the revision delta. Search proves the exact generated manifest made it
    // into the browser cache without assuming it belongs on page one.
    await page.reload();
    await page.locator('#search').fill(manifestName);
    await expect(page.locator('#tbody')).toContainText(manifestName);
    await page.locator('#search').fill(generatedCsv);
    await expect(page.locator('#tbody')).toContainText(generatedCsv);
    await expect(page.locator('a[data-action="download"]')).toHaveCount(await page.locator('tbody tr').count());

    // The visible refresh control remains useful after the reload as well.
    await writeFile(workspace, '.worklog/opencode-increment/trials/deepseek-run/manual_after_refresh.json', '{"status":"late"}\n');
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).revision > before + 120, 15_000, 100);
    await page.locator('#search').fill('manual_after_refresh.json');
    await page.locator('#refresh-btn').click();
    await expect(page.locator('#tbody')).toContainText('manual_after_refresh.json');
    await expect(page.locator('#revision-label')).toContainText('revision');
    await page.screenshot({ path: testInfo.outputPath('incremental-after-refresh.png'), fullPage: true });
  } finally {
    await stopRegistry(service);
  }
});
