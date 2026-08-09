const fs = require('fs/promises');
const net = require('net');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const SKILL_ROOT = path.resolve(__dirname, '../..');
const CLI = path.join(SKILL_ROOT, 'log_registry.py');

async function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(error => error ? reject(error) : resolve(port));
    });
  });
}

async function createWorkspace(label) {
  const base = process.env.LR_ACCEPTANCE_ROOT || path.join(SKILL_ROOT, '.worklog', 'acceptance', 'workspaces');
  await fs.mkdir(base, { recursive: true });
  const workspace = await fs.mkdtemp(path.join(base, `${label}-`));
  await fs.mkdir(path.join(workspace, 'event_layer'), { recursive: true });
  return workspace;
}

async function writeFile(workspace, relative, content) {
  const target = path.join(workspace, relative);
  await fs.mkdir(path.dirname(target), { recursive: true });
  await fs.writeFile(target, content, 'utf8');
  return target;
}

async function fetchJson(url) {
  const response = await fetch(url, { cache: 'no-store' });
  if (!response.ok) throw new Error(`HTTP ${response.status} ${url}`);
  return response.json();
}

async function waitFor(predicate, timeout = 20_000, step = 100) {
  const end = Date.now() + timeout;
  let last;
  while (Date.now() < end) {
    try {
      last = await predicate();
      if (last) return last;
    } catch (_) {
      // Server startup races are expected during the bounded wait.
    }
    await new Promise(resolve => setTimeout(resolve, step));
  }
  throw new Error(`timed out waiting for condition; last=${String(last)}`);
}

async function startRegistry(workspace, interval = '0.20') {
  const port = await freePort();
  const child = spawn('python3', [CLI, '--workspace', workspace, '--foreground', '--host', '127.0.0.1', '--port', String(port), '--no-open', '--watch-interval', interval], {
    cwd: SKILL_ROOT,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let output = '';
  child.stdout.on('data', data => { output += data.toString(); });
  child.stderr.on('data', data => { output += data.toString(); });
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitFor(async () => (await fetchJson(`${baseUrl}/health`)).status === 'ok');
  return { child, baseUrl, port, output: () => output };
}

async function stopRegistry(service) {
  if (!service || service.child.exitCode !== null) return;
  service.child.kill('SIGTERM');
  await Promise.race([
    new Promise(resolve => service.child.once('exit', resolve)),
    new Promise(resolve => setTimeout(resolve, 5_000)),
  ]);
  if (service.child.exitCode === null) service.child.kill('SIGKILL');
}

module.exports = { SKILL_ROOT, createWorkspace, writeFile, fetchJson, waitFor, startRegistry, stopRegistry };
