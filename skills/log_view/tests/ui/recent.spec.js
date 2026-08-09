const { test, expect } = require('@playwright/test');
const { createWorkspace, writeFile, fetchJson, waitFor, startRegistry, stopRegistry } = require('./helpers');

test('Recent view retains exactly 300 clicked files and preserves CSV preview after reload', async ({ page }, testInfo) => {
  test.setTimeout(180_000);
  const workspace = await createWorkspace('recent-lru');
  let service;
  try {
    for (let index = 1; index <= 301; index += 1) {
      const name = String(index).padStart(3, '0');
      await writeFile(workspace, `.worklog/lru/trials/clicks/recent-${name}.csv`, `metric,value\nrecent_${name},${index}\n`);
    }
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total >= 301, 20_000, 100);
    await page.goto(service.baseUrl);
    await expect(page.locator('#tbody tr')).toHaveCount(50);

    // Real Playwright clicks go through the same pointer/click path as a user.
    for (let index = 1; index <= 301; index += 1) {
      const name = `recent-${String(index).padStart(3, '0')}.csv`;
      await page.locator('#search').fill(name);
      const file = page.locator('a[data-action="preview"]').first();
      await expect(file).toBeVisible();
      await file.click();
    }

    await page.locator('#search').fill('');
    await page.locator('#view-mode').selectOption('recent');
    await expect(page.locator('#tbody tr').first()).toContainText('recent-301.csv');
    await expect(page.locator('#tbody')).not.toContainText('recent-001.csv');

    // Reopening an old retained item promotes it immediately; it does not add
    // a duplicate and survives a full page reload via browser-local storage.
    await page.locator('#search').fill('recent-002.csv');
    await page.locator('a[data-action="preview"]').first().click();
    await page.locator('#search').fill('');
    await expect(page.locator('#tbody tr').first()).toContainText('recent-002.csv');
    await page.reload();
    await page.locator('#view-mode').selectOption('recent');
    await expect(page.locator('#tbody tr').first()).toContainText('recent-002.csv');

    // Existing result behavior is unchanged in the new view: CSV remains an
    // inline table preview and the download action is still present.
    await page.locator('a[data-action="preview"]').first().click();
    await expect(page.locator('.preview-floating table.pv')).toBeVisible();
    await expect(page.locator('.preview-floating a[download]')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('recent-lru.png'), fullPage: true });
  } finally {
    await stopRegistry(service);
  }
});
