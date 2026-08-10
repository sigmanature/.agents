const fs = require('fs/promises');
const path = require('path');
const { test, expect } = require('@playwright/test');
const { createWorkspace, writeFile, fetchJson, waitFor, startRegistry, stopRegistry } = require('./helpers');

const RESULTS_DIR = path.resolve(__dirname, '../../../experiment-standard/tests/results/D6_impl');
const PROGRESS_JSON = '.worklog/t/rounds/baseline/progress.json';
const DRIVER_LOG = '.worklog/t/rounds/baseline/logs/driver.log';
const LAUNCH_LOG = '.worklog/t/rounds/baseline/logs/launch.log';
const LOG_PATHS = '.worklog/t/rounds/baseline/log_paths.json';

async function ensureResultsDir() {
  await fs.mkdir(RESULTS_DIR, { recursive: true });
}

function progressPayload(percent, phase = 'workload') {
  return JSON.stringify({
    round: 'baseline',
    phase,
    percent,
    eta: '12:30:00',
    updated_at: '2026-08-09T10:00:00',
    active_logs: [DRIVER_LOG],
  });
}

function logPathsPayload() {
  return JSON.stringify({
    run_dir: '.worklog/t/rounds/baseline',
    logs: { driver: DRIVER_LOG, launch: LAUNCH_LOG },
  });
}

async function writeBaseExperiment(workspace) {
  await writeFile(workspace, '.worklog/t/rounds/baseline/results.csv', 'metric,value\nlatency,7\n');
  await writeFile(workspace, DRIVER_LOG, 'line1 boot complete\nline2 probe\n');
  await writeFile(workspace, LAUNCH_LOG, 'launch start ok\n');
  await writeFile(workspace, LOG_PATHS, logPathsPayload());
}

async function postEditorConfig(baseUrl, command) {
  const response = await fetch(`${baseUrl}/api/editor-config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ editor_command: command }),
  });
  return { status: response.status, data: await response.json() };
}

// ---------- C12 running 视图 ----------

test('U12-1: running view renders progress card with bar width', async ({ page }, testInfo) => {
  const workspace = await createWorkspace('u12-1');
  let service;
  try {
    await writeFile(workspace, PROGRESS_JSON, progressPayload(63));
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#view-mode').selectOption('running');
    const card = page.locator('[data-testid="running-card"][data-round="baseline"]');
    await expect(card).toBeVisible();
    await expect(card.locator('[data-testid="running-round"]')).toHaveText('baseline');
    await expect(card.locator('[data-testid="running-phase"]')).toHaveText('workload');
    await expect(card.locator('[data-testid="running-eta"]')).toHaveText('12:30:00');
    await expect(card.locator('.running-bar div')).toHaveAttribute('style', /width:63%/);
    await expect(card.locator('[data-testid="running-updated"]')).not.toBeEmpty();
    await ensureResultsDir();
    await page.screenshot({ path: path.join(RESULTS_DIR, 'running-progress-card.png'), fullPage: true });
  } finally {
    await stopRegistry(service);
  }
});

test('U12-2: running view live-updates percent to 80', async ({ page }) => {
  const workspace = await createWorkspace('u12-2');
  let service;
  try {
    await writeFile(workspace, PROGRESS_JSON, progressPayload(63));
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#view-mode').selectOption('running');
    await expect(page.locator('[data-testid="running-card"] .running-bar div')).toHaveAttribute('style', /width:63%/);
    await writeFile(workspace, PROGRESS_JSON, progressPayload(80));
    await expect(page.locator('[data-testid="running-card"] .running-bar div')).toHaveAttribute('style', /width:80%/, { timeout: 10_000 });
  } finally {
    await stopRegistry(service);
  }
});

test('U12-3: stale progress card gets greyed class', async ({ page }) => {
  const workspace = await createWorkspace('u12-3');
  let service;
  try {
    const progressPath = await writeFile(workspace, PROGRESS_JSON, progressPayload(40));
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#view-mode').selectOption('running');
    const card = page.locator('[data-testid="running-card"][data-round="baseline"]');
    await expect(card).toBeVisible();
    const old = new Date(Date.now() - 3600e3);
    await fs.utimes(progressPath, old, old);
    await expect(card).toHaveClass(/stale/, { timeout: 10_000 });
  } finally {
    await stopRegistry(service);
  }
});

test('U12-4: clicking running-log opens panel with source selected', async ({ page }) => {
  const workspace = await createWorkspace('u12-4');
  let service;
  try {
    await writeFile(workspace, PROGRESS_JSON, progressPayload(55));
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#view-mode').selectOption('running');
    await expect(page.locator('[data-testid="running-log"]')).toBeVisible();
    await page.locator('[data-testid="running-log"]').click();
    await expect(page.locator('#log-panel')).toBeVisible();
    await expect(page.locator('#log-source')).toHaveValue(DRIVER_LOG);
    await expect(page.locator('.log-window[data-log-path="' + DRIVER_LOG + '"]')).toBeVisible();
  } finally {
    await stopRegistry(service);
  }
});

test('U12-5: running view shows no-active message without progress.json', async ({ page }) => {
  const workspace = await createWorkspace('u12-5');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#view-mode').selectOption('running');
    await expect(page.locator('#tbody')).toContainText('没有活跃实验');
    await expect(page.locator('[data-testid="running-card"]')).toHaveCount(0);
  } finally {
    await stopRegistry(service);
  }
});

// ---------- C13 日志面板 ----------

test('U13-1: log panel auto-selects first source and shows lines', async ({ page }, testInfo) => {
  const workspace = await createWorkspace('u13-1');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#log-panel-btn').click();
    await expect(page.locator('#log-panel')).toBeVisible();
    await expect(page.locator('#log-source')).toHaveValue(DRIVER_LOG);
    const firstLine = page.locator('.log-window[data-log-path="' + DRIVER_LOG + '"] .log-line').first();
    await expect(firstLine).toHaveText('line1 boot complete');
    await ensureResultsDir();
    await page.screenshot({ path: path.join(RESULTS_DIR, 'log-panel-single.png') });
  } finally {
    await stopRegistry(service);
  }
});

test('U13-2: appended line appears via incremental tail', async ({ page }) => {
  const workspace = await createWorkspace('u13-2');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#log-panel-btn').click();
    const window = page.locator('.log-window[data-log-path="' + DRIVER_LOG + '"]');
    await expect(window.locator('.log-line').first()).toHaveText('line1 boot complete');
    await writeFile(workspace, DRIVER_LOG, 'line1 boot complete\nline2 probe\nline3 late arrival\n');
    await expect(window.locator('.log-line', { hasText: 'line3 late arrival' })).toBeVisible({ timeout: 10_000 });
  } finally {
    await stopRegistry(service);
  }
});

test('U13-3: multiple log windows switch and close independently', async ({ page }, testInfo) => {
  const workspace = await createWorkspace('u13-3');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#log-panel-btn').click();
    await expect(page.locator('.log-tab')).toHaveCount(1);
    await page.selectOption('#log-source', LAUNCH_LOG);
    await expect(page.locator('.log-tab')).toHaveCount(2);
    const driverWin = page.locator('.log-window[data-log-path="' + DRIVER_LOG + '"]');
    const launchWin = page.locator('.log-window[data-log-path="' + LAUNCH_LOG + '"]');
    await expect(launchWin).toBeVisible();
    await expect(driverWin).toBeHidden();
    await expect(launchWin.locator('.log-line').first()).toHaveText('launch start ok');
    await ensureResultsDir();
    await page.screenshot({ path: path.join(RESULTS_DIR, 'log-panel-windows.png') });
    await page.locator('.log-tab', { hasText: 'driver.log' }).click();
    await expect(driverWin).toBeVisible();
    await expect(launchWin).toBeHidden();
    await page.locator('.log-tab', { hasText: 'launch.log' }).click();
    await expect(launchWin).toBeVisible();
    await launchWin.locator('.log-window-close').click();
    await expect(page.locator('.log-tab')).toHaveCount(1);
    await expect(driverWin).toBeVisible();
  } finally {
    await stopRegistry(service);
  }
});

test('U13-4: oversized log is blocked with size-big prompt', async ({ page }, testInfo) => {
  const workspace = await createWorkspace('u13-4');
  let service;
  try {
    await writeBaseExperiment(workspace);
    const huge = path.join(workspace, '.worklog/t/rounds/baseline/logs/huge.log');
    await fs.mkdir(path.dirname(huge), { recursive: true });
    await fs.writeFile(huge, 'x');
    await fs.truncate(huge, 51 * 1024 * 1024);
    await writeFile(workspace, LOG_PATHS, JSON.stringify({
      run_dir: '.worklog/t/rounds/baseline',
      logs: { driver: DRIVER_LOG, huge: '.worklog/t/rounds/baseline/logs/huge.log' },
    }));
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#log-panel-btn').click();
    await page.selectOption('#log-source', '.worklog/t/rounds/baseline/logs/huge.log');
    const prompt = page.locator('[data-testid="tail-too-large"]');
    await expect(prompt).toBeVisible();
    await expect(prompt.locator('.size-big')).toContainText('超过 50MB');
    await expect(page.locator('.log-window')).toHaveCount(0);
    await ensureResultsDir();
    await page.screenshot({ path: path.join(RESULTS_DIR, 'log-panel-too-large.png') });
    await page.locator('[data-testid="tail-dismiss"]').click();
    await expect(prompt).toHaveCount(0);
  } finally {
    await stopRegistry(service);
  }
});

// ---------- C14 路径操作 + server-exec ----------

test('U14-1: path-open hooks exist and ctrl-active highlight applies', async ({ page }, testInfo) => {
  const workspace = await createWorkspace('u14-1');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await expect(page.locator('tbody a[data-action="open"][data-path="' + DRIVER_LOG + '"]')).toHaveCount(1);
    const openLink = page.locator('a[data-testid="path-open"]').first();
    const colorDefault = await openLink.evaluate(el => getComputedStyle(el).color);
    await page.keyboard.down('Control');
    await expect(page.locator('body')).toHaveClass(/ctrl-active/);
    await expect(openLink).toBeVisible();
    const colorCtrl = await openLink.evaluate(el => getComputedStyle(el).color);
    expect(colorCtrl).toBe('rgb(88, 166, 255)');
    await page.keyboard.up('Control');
    await expect(page.locator('body')).not.toHaveClass(/ctrl-active/);
    await ensureResultsDir();
    await page.screenshot({ path: path.join(RESULTS_DIR, 'path-open-ctrl-active.png') });
  } finally {
    await stopRegistry(service);
  }
});

test('U14-2: ctrl+click opens file via configured editor', async ({ page }) => {
  const workspace = await createWorkspace('u14-2');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    const saved = await postEditorConfig(service.baseUrl, ['/bin/true', '{file}']);
    expect(saved.status).toBe(200);
    await page.goto(service.baseUrl);
    await page.keyboard.down('Control');
    await expect(page.locator('a[data-testid="path-open"]').first()).toBeVisible({ timeout: 15_000 });
    await page.locator('a[data-testid="path-open"]').first().click();
    await page.keyboard.up('Control');
    await expect(page.locator('[data-testid="open-ok"]')).toContainText('已在 server 打开');
  } finally {
    await stopRegistry(service);
  }
});

test('U14-3: no editor config shows error toast without navigation', async ({ page }) => {
  const workspace = await createWorkspace('u14-3');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.keyboard.down('Control');
    await expect(page.locator('a[data-testid="path-open"]').first()).toBeVisible({ timeout: 15_000 });
    const urlBefore = page.url();
    await page.locator('a[data-testid="path-open"]').first().click();
    await page.keyboard.up('Control');
    await expect(page.locator('[data-testid="open-error"]')).toContainText('未配置编辑器');
    expect(page.url()).toBe(urlBefore);
  } finally {
    await stopRegistry(service);
  }
});

test('U14-4: missing editor binary shows unavailable error', async ({ page }) => {
  const workspace = await createWorkspace('u14-4');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await postEditorConfig(service.baseUrl, ['/nonexistent-editor-xyz', '{file}']);
    await page.goto(service.baseUrl);
    await page.keyboard.down('Control');
    await expect(page.locator('a[data-testid="path-open"]').first()).toBeVisible({ timeout: 15_000 });
    await page.locator('a[data-testid="path-open"]').first().click();
    await page.keyboard.up('Control');
    await expect(page.locator('[data-testid="open-error"]')).toContainText('编辑器不可用');
  } finally {
    await stopRegistry(service);
  }
});

// ---------- C15 设置面板 ----------

test('U15-1/2: settings panel saves editor config', async ({ page }, testInfo) => {
  const workspace = await createWorkspace('u15-1');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await page.goto(service.baseUrl);
    await page.locator('#settings-btn').click();
    const panel = page.locator('#settings-panel');
    await expect(panel).toBeVisible();
    await expect(page.locator('#editor-cmd')).toHaveValue('');
    await page.locator('#editor-cmd').fill('code -r {file}');
    await ensureResultsDir();
    await page.screenshot({ path: path.join(RESULTS_DIR, 'settings-panel.png') });
    await page.locator('[data-testid="editor-save"]').click();
    await expect(page.locator('#toast')).toContainText('已保存');
    const config = await fetchJson(`${service.baseUrl}/api/editor-config`);
    expect(config.editor_command).toEqual(['code', '-r', '{file}']);
  } finally {
    await stopRegistry(service);
  }
});

test('U15-3: invalid config is rejected without overwrite', async ({ page }) => {
  const workspace = await createWorkspace('u15-3');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await postEditorConfig(service.baseUrl, ['code', '-r', '{file}']);
    await page.goto(service.baseUrl);
    await page.locator('#settings-btn').click();
    await page.locator('#editor-cmd').fill('code -r');
    await page.locator('[data-testid="editor-save"]').click();
    await expect(page.locator('[data-testid="open-error"]')).toContainText('保存失败');
    const config = await fetchJson(`${service.baseUrl}/api/editor-config`);
    expect(config.editor_command).toEqual(['code', '-r', '{file}']);
  } finally {
    await stopRegistry(service);
  }
});

test('U15-4: closing and reopening settings shows saved config', async ({ page }) => {
  const workspace = await createWorkspace('u15-4');
  let service;
  try {
    await writeBaseExperiment(workspace);
    service = await startRegistry(workspace);
    await postEditorConfig(service.baseUrl, ['code', '-r', '{file}']);
    await page.goto(service.baseUrl);
    await page.locator('#settings-btn').click();
    await expect(page.locator('#editor-cmd')).toHaveValue('code -r {file}');
    await page.locator('#settings-close').click();
    await expect(page.locator('#settings-panel')).toBeHidden();
    await page.locator('#settings-btn').click();
    await expect(page.locator('#editor-cmd')).toHaveValue('code -r {file}');
  } finally {
    await stopRegistry(service);
  }
});
