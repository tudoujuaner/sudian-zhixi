/**
 * 界面验收（DevTools Protocol）：真实浏览器渲染后测量
 *  - 横向溢出与溢出元素
 *  - 关键元素数量（字段/卡片/候选/图鉴卡/管理入口）
 *  - 过小的点击目标
 *  - 页面错误文案与控制台错误
 *  - 桌面 1440 与手机 390 两种视口
 *
 * 用法：node tools/ui_audit.mjs --base http://127.0.0.1:8813 --token <member> --admin <key>
 */
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync, existsSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dirname, '..');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

function arg(name, def) {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 ? process.argv[i + 1] : def;
}

const BASE = arg('base', 'http://127.0.0.1:8813');
const TOKEN = arg('token', '');
const ADMIN = arg('admin', '');
const OUT = arg('out', join(ROOT, 'reports', 'logs', 'ui_audit.json'));
const SHOT_DIR = join(ROOT, 'reports', 'ui');

const ROUTES = ['', 'survey', 'dorm', 'atlas', 'admin'];
const VIEWPORTS = [
  { name: 'desktop', width: 1440, height: 900, mobile: false, dsf: 1 },
  { name: 'mobile', width: 390, height: 844, mobile: true, dsf: 2 },
];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.events = [];
    this.ready = new Promise((resolve, reject) => {
      this.ws.onopen = () => resolve();
      this.ws.onerror = (e) => reject(new Error('ws error'));
    });
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else if (msg.method) {
        this.events.push(msg);
      }
    };
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    this.ws.send(JSON.stringify(payload));
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject }));
  }
}

const MEASURE = `(() => {
  const doc = document;
  const vw = window.innerWidth;
  const overflow = doc.documentElement.scrollWidth - doc.documentElement.clientWidth;
  // 位于横向滚动容器内的元素不算页面溢出
  const inScroll = (el) => {
    for (let p = el.parentElement; p && p !== doc.body; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (/(auto|scroll)/.test(s.overflowX) && p.scrollWidth > p.clientWidth + 1) return true;
    }
    return false;
  };
  const offenders = [];
  doc.querySelectorAll('body *').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.right > vw + 1 && !inScroll(el)) {
      offenders.push((el.tagName + '.' + String(el.className || '')).slice(0, 60) + ':' + Math.round(r.right));
    }
  });
  const small = [];
  doc.querySelectorAll('button, .tab, label.opt, label.mx-opt, input[type=radio], input[type=checkbox]').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return;
    if (el.tagName === 'INPUT' && el.closest('label.opt, label.mx-opt')) return; // 实际点击目标是 label
    if (inScroll(el)) return;
    if (r.height < 32 || r.width < 32) {
      small.push((el.tagName + '.' + String(el.className || '')).slice(0, 40) + ':' + Math.round(r.width) + 'x' + Math.round(r.height));
    }
  });
  const text = doc.body.innerText || '';
  const bad = [];
  ['加载失败', '初始化失败', 'undefined', 'NaN', 'TypeError', 'Cannot read'].forEach((w) => {
    if (text.includes(w)) bad.push(w);
  });
  return {
    title: doc.title, innerWidth: vw, overflow,
    overflowOffenders: offenders.slice(0, 6), overflowCount: offenders.length,
    smallTargets: small.slice(0, 6), smallTargetCount: small.length,
    badText: bad, textLen: text.length,
    tabs: doc.querySelectorAll('.tab').length,
    fields: doc.querySelectorAll('[data-field-wrap]').length,
    cards: doc.querySelectorAll('.card').length,
    tables: doc.querySelectorAll('table').length,
    candidates: doc.querySelectorAll('.candidate').length,
    roleCard: doc.querySelectorAll('.role-card').length,
    modeCards: doc.querySelectorAll('.mode-card').length,
    adminRuns: doc.querySelectorAll('[data-action="cluster-run"]').length,
    hasContent: text.trim().length > 40,
  };
})()`;

async function main() {
  if (!existsSync(EDGE)) {
    console.error('Edge not found');
    process.exit(2);
  }
  if (!existsSync(SHOT_DIR)) mkdirSync(SHOT_DIR, { recursive: true });
  const profile = mkdtempSync(join(tmpdir(), 'sudian-ui-'));
  const port = 9300 + Math.floor(Math.random() * 500);
  const proc = spawn(EDGE, [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, 'about:blank',
  ], { stdio: 'ignore' });

  const results = [];
  let cdp = null;
  try {
    let version = null;
    for (let i = 0; i < 60; i++) {
      try {
        const r = await fetch(`http://127.0.0.1:${port}/json/version`);
        if (r.ok) { version = await r.json(); break; }
      } catch { /* retry */ }
      await sleep(250);
    }
    if (!version) throw new Error('DevTools endpoint not ready');
    cdp = new CDP(version.webSocketDebuggerUrl);
    await cdp.ready;

    for (const vp of VIEWPORTS) {
      for (const route of ROUTES) {
        const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
        const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
        cdp.events = [];
        await cdp.send('Page.enable', {}, sessionId);
        await cdp.send('Runtime.enable', {}, sessionId);
        await cdp.send('Log.enable', {}, sessionId);
        await cdp.send('Emulation.setDeviceMetricsOverride', {
          width: vp.width, height: vp.height, deviceScaleFactor: vp.dsf, mobile: vp.mobile,
        }, sessionId);
        // 在页面脚本执行前写入会话状态（仅测试库）
        const boot = `(() => {
          ${TOKEN ? `localStorage.setItem('sz.token', ${JSON.stringify(TOKEN)});` : ''}
          ${ADMIN ? `localStorage.setItem('sz.admin', ${JSON.stringify(ADMIN)});` : ''}
        })();`;
        await cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: boot }, sessionId);
        const url = `${BASE}/#/${route}`;
        await cdp.send('Page.navigate', { url }, sessionId);
        await sleep(2600);
        const evaluated = await cdp.send('Runtime.evaluate', {
          expression: MEASURE, returnByValue: true, awaitPromise: true,
        }, sessionId);
        const metrics = evaluated.result?.value || {};
        const errors = [];
        for (const ev of cdp.events) {
          if (ev.method === 'Runtime.exceptionThrown') {
            errors.push('exception: ' + (ev.params?.exceptionDetails?.text || 'unknown'));
          }
          if (ev.method === 'Runtime.consoleAPICalled' && ev.params?.type === 'error') {
            errors.push('console.error: ' + (ev.params.args || []).map((a) => a.value || a.description || '').join(' ').slice(0, 200));
          }
          if (ev.method === 'Log.entryAdded' && ev.params?.entry?.level === 'error') {
            errors.push('log: ' + String(ev.params.entry.text).slice(0, 200));
          }
        }
        results.push({ viewport: vp.name, width: vp.width, route: route || 'landing',
                       metrics, consoleErrors: errors.slice(0, 6), consoleErrorCount: errors.length });

        // 关键页面截图
        if (['', 'survey', 'atlas', 'dorm'].includes(route)) {
          const shot = await cdp.send('Page.captureScreenshot', { format: 'png' }, sessionId);
          const name = `${vp.name}-${route || 'landing'}.png`;
          writeFileSync(join(SHOT_DIR, name), Buffer.from(shot.data, 'base64'));
        }
        await cdp.send('Target.closeTarget', { targetId });
      }
    }
  } finally {
    try { cdp?.ws?.close(); } catch { /* ignore */ }
    try { proc.kill(); } catch { /* ignore */ }
    await sleep(400);
    try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ }
  }

  const problems = results.filter((r) =>
    r.metrics.overflow > 1 || (r.metrics.overflowCount || 0) > 0 || r.consoleErrorCount > 0
    || r.metrics.badText?.length > 0 || !r.metrics.hasContent);
  const report = {
    generatedAt: new Date().toISOString(),
    base: BASE,
    viewports: VIEWPORTS.map((v) => v.name),
    routes: ROUTES.map((r) => r || 'landing'),
    total: results.length,
    passed: results.length - problems.length,
    failed: problems.length,
    failedRoutes: problems.map((p) => `${p.viewport}/${p.route}`),
    results,
  };
  writeFileSync(OUT, JSON.stringify(report, null, 2), 'utf8');
  console.log(JSON.stringify({
    total: report.total, passed: report.passed, failed: report.failed,
    failedRoutes: report.failedRoutes,
  }));
  process.exit(problems.length ? 1 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(2);
});
