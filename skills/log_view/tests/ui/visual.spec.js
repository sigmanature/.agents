const fs = require('fs/promises');
const { test, expect } = require('@playwright/test');
const { createWorkspace, writeFile, fetchJson, waitFor, startRegistry, stopRegistry } = require('./helpers');

test('existing dashboard interactions remain visually compact and type-focused', async ({ page }, testInfo) => {
  const workspace = await createWorkspace('visual');
  let service;
  try {
    await writeFile(workspace, '.worklog/demo/trials/r1/results.csv', 'metric,value\nlatency,7\n');
    await writeFile(workspace, '.worklog/demo/trials/r1/summary.md', '# Demo summary\nEverything passed.\n');
    await writeFile(workspace, '.worklog/demo/trials/r1/run_manifest.json', '{"status":"passed","trial":"r1"}\n');
    await writeFile(workspace, '.worklog/demo/trials/r1/console.log', 'boot complete\n');
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total === 4);
    const baseline = (await fetchJson(`${service.baseUrl}/api/meta`)).revision;

    await page.goto(service.baseUrl);
    await expect(page.locator('#tbody')).toContainText('results.csv');
    await expect(page.locator('#filters')).toContainText('Experiment (4)');
    await expect(page.locator('#type-filter option')).toHaveCount(5); // 全部 + exactly four focused types
    await expect(page.locator('#type-filter')).not.toContainText('制品');
    await expect(page.locator('#type-filter')).toContainText('配置');
    await expect(page.locator('tbody tr')).toHaveCount(4);
    await expect(page.locator('tbody tr a[data-action="download"]')).toHaveCount(4);

    await page.locator('#view-mode').selectOption('grouped');
    await expect(page.locator('.date-group')).toBeVisible();
    await page.locator('#view-mode').selectOption('experiment');
    await expect(page.locator('.tree-root')).toContainText('demo');
    const experiment = page.locator('.tree-node').first();
    await experiment.locator('.tree-toggle').first().click();
    await expect(experiment).toHaveClass(/open/);
    await writeFile(workspace, '.worklog/demo/trials/r1/after_tree_expand.json', '{"status":"late"}\n');
    await waitFor(async () => {
      const delta = await fetchJson(`${service.baseUrl}/api/sync?since=${baseline}`);
      return delta.upserts.some(entry => entry.path.endsWith('after_tree_expand.json')) ? delta : null;
    });
    await expect(page.locator('#tbody')).toContainText('after_tree_expand.json');
    await expect(page.locator('.tree-node').first()).toHaveClass(/open/);

    await page.locator('#view-mode').selectOption('flat');
    await page.locator('a[data-action="preview"]').first().click();
    await expect(page.locator('.preview-floating table.pv')).toBeVisible();

    const screenshot = testInfo.outputPath('dashboard-visual.png');
    await page.screenshot({ path: screenshot, fullPage: true });
    expect((await fs.stat(screenshot)).size).toBeGreaterThan(10_000);
  } finally {
    await stopRegistry(service);
  }
});
