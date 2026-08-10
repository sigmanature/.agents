const fs = require('fs/promises');
const path = require('path');
const { test, expect } = require('@playwright/test');
const { createWorkspace, writeFile, fetchJson, waitFor, startRegistry, stopRegistry } = require('./helpers');

// C9/C11 screenshots land in experiment-standard/tests/results/D5_impl/ for the
// visual verification pass (internal-vision).
const SHOT_DIR = path.join(__dirname, '../../../experiment-standard/tests/results/D5_impl');

async function shoot(page, name) {
  await fs.mkdir(SHOT_DIR, { recursive: true });
  const target = path.join(SHOT_DIR, name);
  await page.screenshot({ path: target, fullPage: true });
  return target;
}

// D5 fixture: rounds/ (new layout) + cells/ (four-level nesting) + trials/
// (legacy compatibility) + FAIL_SUMMARY.md / provenance.json (C11 badges).
async function buildTreeWorkspace(label) {
  const workspace = await createWorkspace(label);
  await writeFile(workspace, '.worklog/mthp-cow/rounds/baseline/results.csv', 'metric,value\nlatency,7\n');
  await writeFile(workspace, '.worklog/mthp-cow/rounds/baseline/console.log', 'boot complete\n');
  await writeFile(workspace, '.worklog/mthp-cow/rounds/aggressive/FAIL_SUMMARY.md', '# FAIL\nstage 3 crashed\n');
  await writeFile(workspace, '.worklog/mthp-cow/rounds/aggressive/provenance.json', '{"generator":"memstress"}\n');
  await writeFile(workspace, '.worklog/mthp-cow/rounds/aggressive/results.tsv', 'metric\tvalue\nlatency\t42\n');
  await writeFile(workspace, '.worklog/mthp-cow/rounds/aggressive/cells/A/results.csv', 'metric,value\nlatency,3\n');
  await writeFile(workspace, '.worklog/mthp-cow/rounds/aggressive/cells/A/driver.log', 'driver step A\n');
  await writeFile(workspace, '.worklog/legacy/trials/old-run/summary.md', '# Old run\n');
  return workspace;
}

const topic = (label) => `.tree-node[data-tree-key="workspace|${label}"]`;
const round = (label, roundName) => `.tree-node[data-tree-key="workspace|${label}|${roundName}"]`;
const cell = (label, roundName, cellName) => `.tree-node[data-tree-key="workspace|${label}|${roundName}|${cellName}"]`;

async function switchToExperiment(page) {
  await page.locator('#view-mode').selectOption('experiment');
  await expect(page.locator('.tree-root')).toBeVisible();
}

async function expand(page, selector) {
  await page.locator(selector).locator(':scope > .tree-toggle').click();
  await expect(page.locator(selector)).toHaveClass(/open/);
}

test('C9-1 nested tree renders topic → round → files for rounds without cells', async ({ page }) => {
  const workspace = await buildTreeWorkspace('tree-c9-1');
  let service;
  try {
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total === 8);
    await page.goto(service.baseUrl);
    await switchToExperiment(page);

    const topicNode = page.locator(topic('mthp-cow'));
    await expect(topicNode).toContainText('mthp-cow');
    await expect(topicNode.locator(':scope > .tree-label')).toContainText('workspace / mthp-cow');
    await expand(page, topic('mthp-cow'));

    const baselineNode = page.locator(round('mthp-cow', 'baseline'));
    await expect(baselineNode).toBeVisible();
    await expect(baselineNode.locator(':scope > .tree-label')).toHaveText('baseline');
    await expand(page, round('mthp-cow', 'baseline'));
    await expect(baselineNode.locator(':scope > .tree-children > .tree-file')).toHaveCount(2);
    await expect(baselineNode.locator(':scope > .tree-children')).toContainText('results.csv');
    await expect(baselineNode.locator(':scope > .tree-children')).toContainText('console.log');

    await shoot(page, 'tree-expanded-two-level.png');
  } finally {
    await stopRegistry(service);
  }
});

test('C9-2 four-level nesting topic → round → cells → files without flat leak', async ({ page }) => {
  const workspace = await buildTreeWorkspace('tree-c9-2');
  let service;
  try {
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total === 8);
    await page.goto(service.baseUrl);
    await switchToExperiment(page);

    await expand(page, topic('mthp-cow'));
    const aggressiveNode = page.locator(round('mthp-cow', 'aggressive'));
    await expect(aggressiveNode.locator(':scope > .tree-label')).toHaveText('aggressive');
    await expand(page, round('mthp-cow', 'aggressive'));

    const cellANode = page.locator(cell('mthp-cow', 'aggressive', 'A'));
    await expect(cellANode).toBeVisible();
    await expect(cellANode.locator(':scope > .tree-label')).toHaveText('A');
    await expand(page, cell('mthp-cow', 'aggressive', 'A'));
    await expect(cellANode.locator(':scope > .tree-children > .tree-file')).toHaveCount(2);
    await expect(cellANode.locator(':scope > .tree-children')).toContainText('results.csv');
    await expect(cellANode.locator(':scope > .tree-children')).toContainText('driver.log');

    // No flat leak: cell files are not direct children of the aggressive round.
    await expect(aggressiveNode.locator(':scope > .tree-children > .tree-file', { hasText: 'driver.log' })).toHaveCount(0);
    await expect(page.locator('.tree-file', { hasText: 'driver.log' })).toHaveCount(1);
    // The round's own direct files still render beside the cell node.
    await expect(aggressiveNode.locator(':scope > .tree-children')).toContainText('results.tsv');

    await shoot(page, 'tree-expanded-four-level.png');
  } finally {
    await stopRegistry(service);
  }
});

test('C9-3 expand state survives incremental refresh', async ({ page }) => {
  const workspace = await buildTreeWorkspace('tree-c9-3');
  let service;
  try {
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total === 8);
    await page.goto(service.baseUrl);
    await switchToExperiment(page);

    await expand(page, topic('mthp-cow'));
    await expand(page, round('mthp-cow', 'baseline'));

    await writeFile(workspace, '.worklog/mthp-cow/rounds/baseline/after_tree_expand.log', 'late entry\n');
    // This environment can exhaust the inotify watch quota (ENOSPC), so change
    // detection falls back to the watcher's periodic full scan (~30s). Wait
    // past that window instead of relying on inotify events.
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total >= 9, 45_000, 250);

    await expect(page.locator(round('mthp-cow', 'baseline')).locator(':scope > .tree-children')).toContainText('after_tree_expand.log');
    await expect(page.locator(topic('mthp-cow'))).toHaveClass(/open/);
    await expect(page.locator(round('mthp-cow', 'baseline'))).toHaveClass(/open/);
  } finally {
    await stopRegistry(service);
  }
});

test('C9-4 legacy trials paths still render in the tree', async ({ page }) => {
  const workspace = await buildTreeWorkspace('tree-c9-4');
  let service;
  try {
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total === 8);
    await page.goto(service.baseUrl);
    await switchToExperiment(page);

    const legacyNode = page.locator(topic('legacy'));
    await expect(legacyNode).toContainText('legacy');
    await expand(page, topic('legacy'));
    const oldRunNode = page.locator(round('legacy', 'old-run'));
    await expect(oldRunNode.locator(':scope > .tree-label')).toHaveText('old-run');
    await expand(page, round('legacy', 'old-run'));
    await expect(oldRunNode.locator(':scope > .tree-children')).toContainText('summary.md');
  } finally {
    await stopRegistry(service);
  }
});

test('C11-1 round badges for FAIL_SUMMARY and provenance only on owning round', async ({ page }) => {
  const workspace = await buildTreeWorkspace('tree-c11-1');
  let service;
  try {
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total === 8);
    await page.goto(service.baseUrl);
    await switchToExperiment(page);

    const aggressiveNode = page.locator(round('mthp-cow', 'aggressive'));
    const failBadge = aggressiveNode.locator(':scope > .badge.badge-fail_receipt');
    const provBadge = aggressiveNode.locator(':scope > .badge.badge-provenance');
    await expect(failBadge).toHaveText('⚠ FAIL');
    await expect(provBadge).toContainText('📜');
    await expect(aggressiveNode.locator('.tree-label + .badge.badge-fail_receipt')).toHaveCount(1);

    const baselineNode = page.locator(round('mthp-cow', 'baseline'));
    await expect(baselineNode.locator(':scope > .badge.badge-fail_receipt')).toHaveCount(0);
    await expect(baselineNode.locator(':scope > .badge.badge-provenance')).toHaveCount(0);

    await expand(page, topic('mthp-cow'));
    await expand(page, round('mthp-cow', 'aggressive'));
    await expect(aggressiveNode.locator(':scope > .tree-children')).toContainText('FAIL_SUMMARY.md');
    await shoot(page, 'tree-badges-fail-provenance.png');
  } finally {
    await stopRegistry(service);
  }
});

test('C11-2 flat view badge regression keeps row badges and download links', async ({ page }) => {
  const workspace = await buildTreeWorkspace('tree-c11-2');
  let service;
  try {
    service = await startRegistry(workspace);
    await waitFor(async () => (await fetchJson(`${service.baseUrl}/api/meta`)).total === 8);
    await page.goto(service.baseUrl);

    await page.locator('#view-mode').selectOption('flat');
    await expect(page.locator('tbody tr')).toHaveCount(8);
    await expect(page.locator('tbody tr a[data-action="download"]')).toHaveCount(8);
    await expect(page.locator('.badge.badge-fail_receipt')).toBeVisible();
    await expect(page.locator('.badge.badge-provenance')).toBeVisible();
    await expect(page.locator('#filters')).toContainText('Fail Receipt (1)');
    await expect(page.locator('#filters')).toContainText('Provenance (1)');
  } finally {
    await stopRegistry(service);
  }
});
