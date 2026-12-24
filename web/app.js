/* 宿电智析 V2.0 单页应用（无框架） */
(() => {
  'use strict';

  const LS_TOKEN = 'sz.token';
  const LS_ADMIN = 'sz.admin';
  const LS_STYLE = 'sz.narrative';

  const state = {
    survey: null,
    byId: {},
    me: null,
    answers: {},
    publicState: null,
    lastJoinCode: null,
    section: 'P',
    sectionTouched: false,
    saving: new Set(),
    saveTimers: {},
    route: '',
    adminOverview: null,
    narrative: localStorage.getItem(LS_STYLE) || 'warm',
  };

  /* ------------------------------------------------------------------ 工具 */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

  class ApiErr extends Error {
    constructor(info, status) {
      super((info && info.message) || '请求失败');
      this.info = info || {};
      this.status = status;
    }
  }

  async function api(method, path, body) {
    const headers = {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const token = localStorage.getItem(LS_TOKEN);
    if (token) headers['X-Member-Token'] = token;
    const admin = localStorage.getItem(LS_ADMIN);
    if (admin) headers['X-Admin-Key'] = admin;
    const res = await fetch(path, {
      method, headers, body: body === undefined ? undefined : JSON.stringify(body),
    });
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      const json = await res.json();
      if (!json.ok) throw new ApiErr(json.error, res.status);
      return json.data;
    }
    if (!res.ok) throw new ApiErr({ message: '请求失败' }, res.status);
    return res;
  }

  let toastTimer = null;
  function toast(msg, isErr = false) {
    const el = $('#toast');
    el.textContent = msg;
    el.className = 'toast' + (isErr ? ' err' : '');
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, isErr ? 4200 : 2400);
  }

  function openModal(title, bodyHTML, footHTML) {
    $('#modalTitle').textContent = title;
    $('#modalBody').innerHTML = bodyHTML;
    $('#modalFoot').innerHTML = footHTML || '<button data-action="close-modal">关闭</button>';
    $('#modal').hidden = false;
  }
  function closeModal() { $('#modal').hidden = true; }

  const BADGE = {
    matched: ['ok', '已匹配'],
    candidate: ['warn', '候选'],
    manual_only: ['mute', '仅手动'],
    insufficient_evidence: ['mute', '证据不足'],
    submitted: ['ok', '已提交'],
    active: ['info', '填写中'],
    dorm_active: ['info', '进行中'],
    withdrawn: ['mute', '已退出'],
    confirmed: ['ok', '已确认'],
    unverified: ['mute', '待确认'],
    conflicted: ['danger', '待核对'],
    open: ['danger', '未解决'],
    resolved_accept_proposal: ['ok', '已采纳更正'],
    resolved_keep_original: ['ok', '维持原值'],
    dismissed: ['mute', '已驳回'],
    completed: ['ok', '已完成'],
    insufficient_sample: ['warn', '样本不足'],
    failed: ['danger', '失败'],
    pending: ['mute', '排队中'],
  };
  function badge(status, extra = '') {
    const [cls, label] = BADGE[status] || ['mute', status];
    return `<span class="badge ${cls}">${esc(label)}${extra ? ' · ' + esc(extra) : ''}</span>`;
  }

  /* ------------------------------------------------------------------ 答案模型 */
  function hydrateAnswers(serverAnswers) {
    const out = {};
    for (const [fid, a] of Object.entries(serverAnswers || {})) {
      const f = state.byId[fid];
      if (!f) continue;
      const st = a.answer_status;
      if (st && st !== 'ANSWERED') {
        out[fid] = { na: st };
        continue;
      }
      const v = a.value;
      if (v == null) continue;
      if (f.kind === 'single') out[fid] = { choice: a.choice_code || (v && v.code) };
      else if (f.kind === 'integer' || f.kind === 'number') out[fid] = { value: v };
      else if (f.kind === 'text') out[fid] = { text: v };
      else if (f.kind === 'multi') out[fid] = { choices: (v.choices || []).slice(), quantities: { ...(v.quantities || {}) } };
      else if (f.kind === 'matrix') {
        const rows = {};
        for (const [rc, cell] of Object.entries((v && v.rows) || {})) rows[rc] = cell.code;
        out[fid] = { rows };
      }
    }
    return out;
  }

  function payloadAnswered(f, payload) {
    if (!payload) return false;
    if (payload.na) return true;
    if (f.kind === 'single') return !!payload.choice;
    if (f.kind === 'integer' || f.kind === 'number') return payload.value !== undefined && payload.value !== '';
    if (f.kind === 'text') return !!(payload.text && String(payload.text).trim());
    if (f.kind === 'multi') return !!(payload.choices && payload.choices.length);
    if (f.kind === 'matrix') {
      const rows = matrixRows(f);
      if (!rows.length) return true;
      return rows.every(r => payload.rows && payload.rows[r.code]);
    }
    return false;
  }

  function condOk(cond) {
    if (!cond) return true;
    if (cond.all) return cond.all.every(condOk);
    if (cond.any) return cond.any.some(condOk);
    const p = state.answers[cond.field];
    if (cond.op === 'answered') return !!p && payloadAnswered(state.byId[cond.field], p);
    const code = p && p.choice;
    if (cond.op === 'eq') return code === cond.value;
    if (cond.op === 'neq') return code !== cond.value;
    if (cond.op === 'in') return (cond.value || []).includes(code);
    return false;
  }

  function depsOf(f) {
    const deps = [];
    const walk = (c) => {
      if (!c) return;
      if (c.field) deps.push(c.field);
      (c.all || []).forEach(walk); (c.any || []).forEach(walk);
    };
    walk(f.conditions);
    if (f.rows_from) deps.push(f.rows_from);
    return deps;
  }

  const visMemo = new Map();
  function visible(f, stack = new Set()) {
    if (stack.has(f.id)) return true;
    stack.add(f.id);
    let ok = condOk(f.conditions);
    if (ok) {
      for (const dep of depsOf(f)) {
        const df = state.byId[dep];
        if (df && !visible(df, stack)) { ok = false; break; }
      }
    }
    stack.delete(f.id);
    return ok;
  }

  function matrixRows(f) {
    if (!f.rows_from) return f.rows || [];
    const dep = state.byId[f.rows_from];
    const p = state.answers[f.rows_from];
    if (!dep || !p || !p.choices) return [];
    const codes = p.choices.filter(c => !(f.rows_exclude || []).includes(c));
    return codes.map(c => {
      const opt = (dep.options || []).find(o => o.code === c);
      return { code: c, label: opt ? opt.label : c };
    });
  }

  function visibleFields(module) {
    return (state.survey.fields || []).filter(f => f.module === module && visible(f));
  }

  function progressFor(module) {
    const fields = visibleFields(module).filter(f => f.required && f.kind !== 'system');
    const done = fields.filter(f => payloadAnswered(f, state.answers[f.id]));
    return { done: done.length, total: fields.length, missing: fields.filter(f => !payloadAnswered(f, state.answers[f.id])).map(f => f.id) };
  }

  /* ------------------------------------------------------------------ 保存 */
  function queueSave(fid, payload, scope = 'member') {
    state.answers[fid] = payload;
    clearTimeout(state.saveTimers[fid]);
    state.saveTimers[fid] = setTimeout(() => saveField(fid, scope), 420);
  }

  async function saveField(fid, scope) {
    const payload = state.answers[fid];
    if (payload === undefined) return;
    state.saving.add(fid);
    try {
      if (scope === 'public') {
        await api('PUT', '/api/dorm/public', { answers: { [fid]: payload } });
        await loadPublicState();
      } else {
        const res = await api('PUT', '/api/me/answers', { answers: { [fid]: payload } });
        state.me = res;
        if (res.pruned && res.pruned.removed_fields && res.pruned.removed_fields.length) {
          res.pruned.removed_fields.forEach(f => { delete state.answers[f]; });
          render();
        }
      }
      const el = $(`[data-field-wrap="${fid}"]`);
      if (el) el.classList.remove('invalid');
    } catch (err) {
      const info = err.info || {};
      const el = $(`[data-field-wrap="${fid}"]`);
      if (el) el.classList.add('invalid');
      toast(info.message || '保存失败', true);
      if (info.fields) {
        info.fields.forEach(f => {
          const node = $(`[data-field-wrap="${f.field_id}"]`);
          if (node) node.classList.add('invalid');
        });
      }
    } finally {
      state.saving.delete(fid);
      updateProgress();
    }
  }

  /* ------------------------------------------------------------------ 字段渲染 */
  function fieldHTML(f, scope) {
    const val = state.answers[f.id];
    const invalid = '';
    const head = `<div class="q-head"><span class="q-id">${esc(f.id)}</span>
      <div><div class="q-title">${esc(f.prompt)}${f.required ? '<span class="req">*</span>' : ''}</div>
      ${f.hint ? `<div class="q-hint">${esc(f.hint)}</div>` : ''}
      ${f.privacy_note ? `<div class="q-privacy">🔒 ${esc(f.privacy_note)}</div>` : ''}</div></div>`;
    let body = '';
    if (f.kind === 'single') body = singleHTML(f, val, scope);
    else if (f.kind === 'multi') body = multiHTML(f, val, scope);
    else if (f.kind === 'integer' || f.kind === 'number') body = numberHTML(f, val, scope);
    else if (f.kind === 'text') body = textHTML(f, val, scope);
    else if (f.kind === 'matrix') body = matrixHTML(f, val, scope);
    else if (f.kind === 'system') body = `<div class="q-hint">由系统自动生成。</div>`;
    return `<div class="field${invalid}" data-field-wrap="${f.id}">${head}${body}</div>`;
  }

  function singleHTML(f, val, scope) {
    const cur = (val && (val.choice || val.na)) || '';
    return `<div class="options">${f.options.map(o => `
      <label class="opt${cur === o.code ? ' checked' : ''}">
        <input type="radio" name="q_${f.id}" value="${o.code}"
          ${cur === o.code ? 'checked' : ''}
          data-single="${f.id}" data-scope="${scope}">
        ${esc(o.label)}
      </label>`).join('')}</div>`;
  }

  function multiHTML(f, val, scope) {
    const picked = (val && val.choices) || [];
    const qty = (val && val.quantities) || {};
    return `<div class="options">${f.options.map(o => `
      <label class="opt${picked.includes(o.code) ? ' checked' : ''}">
        <input type="checkbox" value="${o.code}" ${picked.includes(o.code) ? 'checked' : ''}
          data-multi="${f.id}" data-scope="${scope || 'member'}">
        ${esc(o.label)}
        ${f.quantity && picked.includes(o.code) ? `<input class="qty" type="number" min="0" max="99"
          placeholder="数量" value="${qty[o.code] && qty[o.code] !== 'unknown' ? esc(qty[o.code]) : ''}"
          data-qty="${f.id}" data-code="${o.code}" data-scope="${scope || 'member'}" aria-label="${esc(o.label)}数量">` : ''}
      </label>`).join('')}</div>`;
  }

  function numberHTML(f, val, scope) {
    const isNA = val && val.na;
    const v = val && val.value !== undefined ? val.value : '';
    const range = [f.min_value != null ? `≥${f.min_value}` : '', f.max_value != null ? `≤${f.max_value}` : '']
      .filter(Boolean).join(' 且 ');
    return `<div class="num-row">
      <input type="number" inputmode="decimal" value="${esc(v)}" ${isNA ? 'disabled' : ''}
        min="${f.min_value != null ? f.min_value : ''}" max="${f.max_value != null ? f.max_value : ''}"
        placeholder="${f.unit ? esc(f.unit) : '数值'}" data-number="${f.id}" data-scope="${scope || 'member'}">
      ${f.unit ? `<span class="muted small">${esc(f.unit)}</span>` : ''}
      ${range ? `<span class="muted tiny">范围 ${range}</span>` : ''}
      <span id="na_${f.id}"></span>
      ${(f.options || []).map(o => `
        <button class="btn btn-sm" data-na="${f.id}" data-code="${o.code}" data-status="${o.na}" data-scope="${scope || 'member'}">
          ${esc(o.label)}</button>`).join('')}
      ${isNA ? `<span class="badge warn">已选 ${esc(naLabel(f, val.na))}</span>
        <button class="btn btn-sm" data-clear-na="${f.id}">清除</button>` : ''}
      ${f.allows_skip ? '<span class="muted tiny">可跳过</span>' : ''}
    </div>`;
  }

  function naLabel(f, code) {
    const o = (f.options || []).find(x => x.na === code);
    return o ? o.label : code;
  }

  function textHTML(f, val, scope) {
    const v = (val && val.text) || '';
    const max = f.text_max_len || 600;
    if (max > 120) {
      return `<textarea maxlength="${max}" data-text="${f.id}" data-scope="${scope || 'member'}" placeholder="选填">${esc(v)}</textarea>
        <div class="q-hint" data-count="${f.id}">${v.length}/${max}</div>`;
    }
    return `<input type="text" maxlength="${max}" value="${esc(v)}" data-text="${f.id}"
      data-scope="${scope || 'member'}" style="width:min(320px,100%)">`;
  }

  function matrixHTML(f, val, scope) {
    const rows = matrixRows(f);
    if (!rows.length) {
      return `<div class="empty">请先选择设备/项目，本表会自动生成对应行。</div>`;
    }
    const cells = (val && val.rows) || {};
    return `<div class="matrix-wrap"><table class="matrix">
      <thead><tr><th style="text-align:left">项目</th>${f.levels.map(l => `<th>${esc(l.label)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(r => `<tr>
        <td class="row-label">${esc(r.label)}</td>
        ${f.levels.map(l => `<td><label class="mx-opt" title="${esc(l.label)}">
          <input type="radio" name="mx_${f.id}_${r.code}" value="${l.code}"
            ${cells[r.code] === l.code ? 'checked' : ''}
            data-matrix="${f.id}" data-row="${r.code}" data-scope="${scope || 'member'}"><span>${esc(l.label)}</span>
        </label></td>`).join('')}
      </tr>`).join('')}</tbody></table></div>`;
  }

  /* ------------------------------------------------------------------ 模块渲染 */
  function sectionHTML(module, scope) {
    const fields = visibleFields(module);
    const p = progressFor(module);
    const title = module === 'P' ? 'P 宿舍公共信息' : 'M 成员个人信息';
    const note = module === 'P'
      ? '每间宿舍一份，由创建者填写；其他成员可以逐项确认或提出更正。'
      : '每人一份，个人答案不向室友逐条展示。';
    return `<div class="stack">
      <div class="card flat">
        <div class="spread">
          <div><h2>${title}</h2><p class="muted small" style="margin:0">${note}</p></div>
          <div class="tiny muted">${p.done} / ${p.total}</div>
        </div>
      </div>
      <div class="card">${fields.map(f => fieldHTML(f, scope)).join('') || '<div class="empty">本模块没有需要填写的内容。</div>'}</div>
    </div>`;
  }

  /* ------------------------------------------------------------------ 路由 */
  function parseRoute() {
    const h = location.hash.replace(/^#\/?/, '');
    return h.split('?')[0] || '';
  }

  function updateTabs() {
    const tab = (id, label, active) =>
      `<button class="tab${active ? ' active' : ''}" data-nav="${id}">${label}</button>`;
    const r = state.route;
    const hasSession = !!state.me;
    const tabs = [
      tab('', '首页', r === ''),
      hasSession ? tab('survey', '问卷', r === 'survey') : '',
      hasSession ? tab('dorm', '宿舍', r === 'dorm') : '',
      hasSession ? tab('atlas', '图鉴', r === 'atlas') : '',
      tab('admin', '管理', r === 'admin'),
    ].filter(Boolean);
    $('#tabs').innerHTML = tabs.join('');
    const m = state.me;
    $('#session').innerHTML = m
      ? `<span class="chip ${m.dorm.mode === 'multi' ? 'multi' : ''}"><span class="dot"></span>
          ${esc(m.member.anon_code)} · ${esc(m.dorm.dorm_alias)}</span>`
      : '';
  }

  async function render() {
    state.route = parseRoute();
    updateTabs();
    const app = $('#app');
    try {
      if (state.route === '' ) await renderLanding(app);
      else if (state.route === 'survey') await renderSurvey(app);
      else if (state.route === 'dorm') await renderDorm(app);
      else if (state.route === 'atlas') await renderAtlas(app);
      else if (state.route === 'admin') await renderAdmin(app);
      else { app.innerHTML = `<div class="empty">页面不存在。<button data-nav="">回到首页</button></div>`; }
    } catch (err) {
      if (err.status === 401) {
        localStorage.removeItem(LS_TOKEN);
        state.me = null;
        updateTabs();
        app.innerHTML = `<div class="card"><h2>需要重新进入</h2>
          <p class="muted">填写令牌已失效（可能是成员已退出或浏览器数据被清除）。</p>
          <button class="btn btn-primary" data-nav="">回到首页</button></div>`;
        return;
      }
      app.innerHTML = `<div class="card"><h2>加载失败</h2>
        <p class="muted">${esc(err.message || '未知错误')}</p>
        <button class="btn" data-action="reload">重试</button></div>`;
    }
  }

  /* ------------------------------------------------------------------ 首页 */
  async function renderLanding(app) {
    if (state.me) {
      app.innerHTML = `<div class="stack">
        <section class="card hero">
          <div class="kicker">Session</div>
          <h1>${esc(state.me.dorm.dorm_alias)}</h1>
          <p class="lead">你是 ${esc(state.me.member.anon_code)}${state.me.member.is_creator ? '（创建者）' : ''}，
          当前状态：${badge(state.me.member.status)}。</p>
          <div class="row">
            <button class="btn btn-primary" data-nav="survey">继续填写</button>
            <button class="btn" data-nav="dorm">查看宿舍汇总</button>
            <button class="btn" data-nav="atlas">打开图鉴</button>
            <button class="btn btn-ghost" data-action="leave-session">切换会话</button>
          </div>
        </section>
        ${state.me.dorm.mode === 'multi' ? `<div class="card">
          <h2>邀请室友</h2>
          <p class="muted small">填写码只在创建或轮换时显示一次；需要时请创建者到「宿舍」页轮换。</p>
        </div>` : ''}
      </div>`;
      return;
    }

    app.innerHTML = `<div class="stack">
      <section class="card hero">
        <div class="kicker">宿舍用电行为 · 课程研究</div>
        <h1>一间宿舍，一份用电画像。</h1>
        <p class="lead">用 3–5 分钟回答宿舍公共信息与个人习惯。所有记录匿名生成，
        不收集姓名、学号、手机号和门牌号；电量完全自愿填写，不填也不影响其他部分。</p>
        <div class="notice info">个人答案不会向室友逐条展示；室友只能看到宿舍汇总。
        少于 3 名成员时会隐藏成员比例细节。</div>
      </section>

      <section class="card">
        <h2>1. 选择填写方式</h2>
        <div class="mode-grid" id="modeGrid">
          <button type="button" class="mode-card selected" data-mode="single">
            <h3>单人填写</h3>
            <p>由一个人代表宿舍填写公共信息，并填写自己的个人模块。生成单人视角报告。</p>
          </button>
          <button type="button" class="mode-card" data-mode="multi">
            <h3>多人协同</h3>
            <p>创建者填写公共信息并生成 6–8 位填写码；室友加入后各填个人模块，并可核对公共信息。</p>
          </button>
        </div>
        <div class="field" style="border-bottom:0">
          <label class="opt" style="border-radius:10px">
            <input type="checkbox" id="consent">
            我已阅读说明，同意以匿名方式参与
          </label>
        </div>
        <div class="row">
          <input type="text" id="aliasInput" maxlength="24" placeholder="宿舍匿名名称（可留空，系统随机生成）" style="width:min(340px,100%)">
          <button class="btn btn-primary" data-action="start-dorm">开始填写</button>
        </div>
      </section>

      <section class="card">
        <h2>2. 已拿到填写码？</h2>
        <p class="muted small">室友加入同一间宿舍时使用。填写码 6–8 位数字，72 小时内有效。</p>
        <div class="row">
          <input type="text" id="joinCode" inputmode="numeric" maxlength="8" placeholder="例如 48291357"
                 class="mono" style="width:200px;letter-spacing:.18em">
          <label class="opt" style="border-radius:10px"><input type="checkbox" id="joinConsent">同意匿名参与</label>
          <button class="btn btn-accent" data-action="join-dorm">加入宿舍</button>
        </div>
        <p class="tiny muted" style="margin-top:10px">管理员入口在右上角「管理」。</p>
      </section>
    </div>`;

    const grid = $('#modeGrid');
    grid.addEventListener('click', (e) => {
      const card = e.target.closest('[data-mode]');
      if (!card) return;
      $$('.mode-card', grid).forEach(c => c.classList.remove('selected'));
      card.classList.add('selected');
      grid.dataset.mode = card.dataset.mode;
    });
    grid.dataset.mode = 'single';
  }

  /* ------------------------------------------------------------------ 问卷 */
  async function renderSurvey(app) {
    if (!state.me) { location.hash = '#/'; return; }
    if (!state.survey) state.survey = await api('GET', '/api/survey');
    if (!state.me) state.me = await api('GET', '/api/me');
    const pub = await api('GET', '/api/dorm/public');
    state.publicState = pub;
    // 公共答案与个人答案分开存放，这里合并成一份渲染用答案
    state.answers = {
      ...hydrateAnswers(state.me.answers),
      ...hydrateAnswers(pub.public_answers),
    };

    const isCreator = state.me.member.is_creator;
    const canEditPublic = isCreator || state.me.dorm.mode === 'single';
    if (!state.sectionTouched) {
      const pp = progressFor('P');
      state.section = (canEditPublic && pp.done < pp.total) ? 'P' : 'M';
    }
    if (state.section === 'P' && !canEditPublic) state.section = 'M';

    const pp = progressFor('P');
    const mp = progressFor('M');
    const switchHTML = canEditPublic ? `<div class="row" style="margin-bottom:12px">
        <button class="tab${state.section === 'P' ? ' active' : ''}" data-section="P">宿舍公共信息 ${pp.done}/${pp.total}</button>
        <button class="tab${state.section === 'M' ? ' active' : ''}" data-section="M">我的部分 ${mp.done}/${mp.total}</button>
      </div>` : '';

    app.innerHTML = `<div class="progress">
        <div class="meta"><span>${state.section === 'P' ? '宿舍公共信息' : '个人模块'}进度</span>
          <span id="progText">${progressFor(state.section).done} / ${progressFor(state.section).total}</span></div>
        <div class="bar"><i id="progBar"></i></div>
      </div>
      ${switchHTML}
      <div id="sectionHost"></div>
      <div class="card flat" style="margin-top:16px">
        <div class="spread">
          <div class="small muted">提交后仍可修改；修改会自动重算宿舍汇总与图鉴。</div>
          <div class="row">
            <button class="btn" data-nav="dorm">先看看宿舍</button>
            <button class="btn btn-primary" data-action="submit-form">提交我的问卷</button>
          </div>
        </div>
      </div>`;

    renderSection();
    updateProgress();
  }

  function renderSection() {
    const host = $('#sectionHost');
    if (!host) return;
    const scope = state.section === 'P' ? 'public' : 'member';
    host.innerHTML = sectionHTML(state.section, scope);
  }

  function updateProgress() {
    const sec = state.section || 'M';
    const p = progressFor(sec === 'P' || sec === 'M' ? sec : 'M');
    const bar = $('#progBar'), text = $('#progText');
    if (bar) bar.style.width = p.total ? `${Math.round(100 * p.done / p.total)}%` : '100%';
    if (text) text.textContent = `${p.done} / ${p.total}`;
  }

  /* ------------------------------------------------------------------ 宿舍页 */
  async function loadPublicState() {
    state.publicState = await api('GET', '/api/dorm/public');
    return state.publicState;
  }

  async function renderDorm(app) {
    if (!state.me) { location.hash = '#/'; return; }
    const [me, summary, pub] = await Promise.all([
      api('GET', '/api/me'), api('GET', '/api/dorm/summary'), api('GET', '/api/dorm/public'),
    ]);
    state.me = me;
    state.publicState = pub;
    const d = summary.dorm;
    const comp = summary.completion;
    const isCreator = me.member.is_creator;

    const conflictCount = Object.values(pub.conflicts || {}).flat().filter(c => c.status === 'open').length;

    app.innerHTML = `<div class="stack">
      <section class="card">
        <div class="spread">
          <div>
            <div class="kicker tiny muted">${d.mode === 'multi' ? '多人协同宿舍' : '单人视角宿舍'} · ${esc(d.survey_version)}</div>
            <h1 style="margin:4px 0 4px">${esc(d.dorm_alias)}</h1>
            <div class="row tiny muted">
              <span class="mono">${esc(d.dorm_id)}</span>
              <span>${badge(d.status === 'active' ? 'dorm_active' : d.status)}</span>
              <span>成员 ${comp.n_members} 人 · 已提交 ${comp.n_submitted} 人</span>
              ${conflictCount ? `<span>${badge('open', conflictCount + ' 处公共信息待核对')}</span>` : ''}
            </div>
          </div>
          <div class="row">
            ${isCreator && d.mode === 'multi' ? `<button class="btn" data-action="rotate-code">生成新填写码</button>` : ''}
            <button class="btn" data-action="print-dorm">打印/导出为 PDF</button>
          </div>
        </div>
        ${state.lastJoinCode && isCreator ? `<div class="notice" style="margin-top:14px">
          <div class="row spread">
            <div><strong>新的填写码（只显示这一次）</strong>
              <div class="tiny muted">请直接告诉室友；系统只保存哈希，无法再次查看。</div></div>
            <div class="code-display" style="padding:6px 14px;font-size:24px">${esc(state.lastJoinCode)}</div>
          </div></div>` : ''}
      </section>

      <section class="card">
        <div class="spread"><h2>成员与完成度</h2>
          <div class="tiny muted">单人填写只代表单人视角；多人填写改善完整度，但不消除分歧。</div></div>
        <div class="grid-2" style="margin-top:10px">
          ${comp.members.map(m => `<div class="member-pill">
            <span class="avatar ${m.is_creator ? 'creator' : ''}">${esc(m.anon_code.replace('M-', ''))}</span>
            <div style="flex:1">
              <div class="small"><strong>${esc(m.anon_code)}</strong>${m.is_creator ? ' · 创建者' : ''}
                ${m.member_id === me.member.member_id ? '（我）' : ''}</div>
              <div class="tiny muted">已答 ${m.answered_fields} 项${m.complete ? '' : ` · 缺 ${m.missing_required.length} 项必填`}</div>
            </div>
            ${badge(m.status)}
          </div>`).join('') || '<div class="empty">还没有成员</div>'}
        </div>
        ${comp.public_missing_required.length ? `<div class="notice" style="margin-top:12px">
          宿舍公共信息还有 ${comp.public_missing_required.length} 项必填未完成：
          <span class="mono tiny">${comp.public_missing_required.join('、')}</span>
          ${isCreator ? ' <button class="btn btn-sm" data-nav="survey">去填写</button>' : ' 等待创建者补全。'}</div>` : ''}
      </section>

      <section class="card">
        <div class="spread"><h2>宿舍公共信息</h2>
          <div class="row tiny">
            ${isCreator ? `<button class="btn btn-sm" data-action="edit-public">修改公共信息</button>` : ''}
            <span class="muted">${pub.coverage.answered}/${pub.coverage.total} 已填</span>
          </div></div>
        <div class="matrix-wrap" style="margin-top:8px">
        <table class="grid public-table"><thead><tr><th>字段</th><th>取值</th><th>核对状态</th><th class="narrow">操作</th></tr></thead>
        <tbody>${Object.entries(pub.public_answers).sort((a, b) => a[0].localeCompare(b[0])).map(([fid, a]) => {
          const f = state.byId[fid];
          const st = a.verified_status;
          const canCheck = !isCreator && st !== 'confirmed';
          const statusCell = state.me.dorm.mode === 'multi'
            ? badge(st)
            : '<span class="tiny muted">单人填写</span>';
          return `<tr>
            <td class="narrow"><span class="mono tiny">${esc(fid)}</span>
              <span class="qlabel" title="${esc(f ? f.prompt : '')}">${esc(f ? f.prompt : '')}</span></td>
            <td class="small">${esc(publicValueLabel(fid, a))}</td>
            <td class="narrow">${statusCell}</td>
            <td class="narrow">${canCheck ? `<div class="row" style="gap:6px">
              <button class="btn btn-sm" data-action="confirm-public" data-field="${fid}">确认</button>
              <button class="btn btn-sm" data-action="dispute-public" data-field="${fid}">有出入</button></div>`
              : '<span class="tiny muted">—</span>'}</td></tr>`;
        }).join('')}</tbody></table>
        </div>
      </section>

      ${conflictCount ? `<section class="card">
        <h2>公共信息分歧</h2>
        <p class="muted small">系统保留原值、异议值与提出者匿名编号；不会用简单多数票把它变成“客观事实”。</p>
        ${Object.entries(pub.conflicts).flatMap(([fid, list]) => list.filter(c => c.status === 'open').map(c => `
          <div class="notice danger" style="margin-top:10px">
            <strong>${esc(fid)}</strong> · ${esc(state.byId[fid] ? state.byId[fid].prompt : '')}<br>
            原值：<span class="mono">${esc(JSON.stringify(c.original_value))}</span><br>
            异议值：<span class="mono">${esc(JSON.stringify(c.proposed_value))}</span>
            · 提出者 <span class="mono">${esc(c.raised_by.slice(0, 10))}</span>
          </div>`)).join('')}
      </section>` : ''}

      <section class="card">
        <div class="spread"><h2>宿舍层汇总</h2>
          <div class="tiny muted">中位数 / 四分位距 / 有效回答人数</div></div>
        <div class="notice info" style="margin:10px 0">${esc(summary.privacy.note)}</div>
        ${summaryHTML(summary.summary)}
      </section>

      <section class="card">
        <h2>派生特征（可追溯）</h2>
        <p class="muted small">每个特征都记录公式、来源字段、方法与版本；缺失不插补。</p>
        <div class="matrix-wrap"><table class="grid"><thead><tr><th>特征</th><th>值</th><th>有效 n</th><th>来源字段</th><th>公式</th></tr></thead>
        <tbody>${summary.features.map(f => `<tr>
          <td><span class="mono tiny">${esc(f.feature_id)}</span></td>
          <td class="mono">${f.value == null ? '<span class="muted">缺失</span>' : esc(round(f.value))}</td>
          <td class="mono">${f.n_valid}</td>
          <td class="mono tiny">${esc(f.source_fields)}</td>
          <td class="tiny muted">${esc(f.formula)}</td></tr>`).join('')}</tbody></table></div>
      </section>

      <section class="card">
        <div class="spread"><h2>地点图鉴</h2>
          <button class="btn btn-sm" data-nav="atlas">查看完整证据</button></div>
        ${placeCards(summary.places.results, isCreator, false)}
      </section>
    </div>`;
  }

  function publicValueLabel(fid, a) {
    if (a.answer_status && a.answer_status !== 'ANSWERED') {
      return `（${naText(a.answer_status)}）`;
    }
    const f = state.byId[fid];
    const v = a.value;
    if (v == null) return '—';
    if (f && f.kind === 'single') {
      const o = (f.options || []).find(x => x.code === a.choice_code);
      return o ? o.label : String(a.choice_code);
    }
    if (f && f.kind === 'multi') {
      return (v.choices || []).map(c => {
        const o = (f.options || []).find(x => x.code === c);
        return o ? o.label : c;
      }).join('、');
    }
    if (f && f.kind === 'matrix') {
      return Object.entries(v.rows || {}).map(([rc, cell]) => {
        const row = matrixRowLabel(f, rc);
        return `${row}：${cell.label}${cell.na ? '（缺失）' : ''}`;
      }).join('；');
    }
    if (f && f.unit) return `${v} ${f.unit}`;
    return String(v);
  }

  function matrixRowLabel(f, code) {
    if (f.rows_from) {
      const dep = state.byId[f.rows_from];
      const o = dep && (dep.options || []).find(x => x.code === code);
      if (o) return o.label;
    }
    const r = (f.rows || []).find(x => x.code === code);
    return r ? r.label : code;
  }

  const NA_TEXT = {
    NA_NOT_APPLICABLE: '不适用', NA_DONT_KNOW: '不知道',
    NA_DECLINE: '不愿回答', NULL: '未填写',
  };
  const naText = (code) => NA_TEXT[code] || code;

  function round(v) {
    if (typeof v !== 'number') return v;
    return Math.abs(v) >= 100 ? v.toFixed(1) : (Math.round(v * 100) / 100).toString();
  }

  function summaryHTML(s) {
    if (!s) return '';
    const rows = Object.entries(s.member_aggregates || {}).map(([fid, e]) => {
      const f = state.byId[fid];
      if (!f) return '';
      let val = '';
      if (e.kind === 'multi') {
        val = e.ratios && e.ratios.masked ? '（人数不足，已隐藏）'
          : Object.entries(e.counts || {}).map(([c, n]) => {
            const o = (f.options || []).find(x => x.code === c);
            return `${o ? o.label : c} ${n}人`;
          }).join('、');
      } else if (f.kind === 'matrix') {
        const cells = Object.entries(e).filter(([k, v]) =>
          v && typeof v === 'object' && !k.startsWith('privacy'));
        val = cells.slice(0, 4).map(([rc, cell]) => {
          const label = matrixRowLabel(f, rc);
          const m = cell.median != null ? `中位 ${round(cell.median)}` : (cell.weekly_days_median != null ? `中位 ${round(cell.weekly_days_median)} 天/周` : '—');
          return `${label}：${m}`;
        }).join('<br>') + (cells.length > 4 ? '<br>…' : '');
      } else if (e.kind === 'nominal') {
        val = e.distribution && e.distribution.masked ? '（人数不足，已隐藏）'
          : Object.entries(e.distribution || {}).map(([c, n]) => {
            const o = (f.options || []).find(x => x.code === c);
            return `${o ? o.label : c} ${n}人`;
          }).join('、');
      } else {
        const med = e.median != null ? `中位 ${round(e.median)}` : '—';
        const iqr = e.iqr != null ? `，IQR ${round(e.iqr)}` : '';
        const dist = e.distribution && !e.distribution.masked
          ? `<div class="tiny muted">${Object.entries(e.distribution).map(([c, n]) => {
              const o = (f.options || []).find(x => x.code === c);
              return `${o ? o.label : c} ${n}人`;
            }).join(' · ')}</div>` : '';
        val = `${med}${iqr}${dist}`;
      }
      const missing = s.missing && s.missing[fid] ? s.missing[fid] : null;
      const missTxt = missing
        ? [missing.n_dont_know ? `不知道 ${missing.n_dont_know}` : '',
           missing.n_decline ? `拒答 ${missing.n_decline}` : '',
           missing.n_not_applicable ? `不适用 ${missing.n_not_applicable}` : '',
           missing.n_null ? `未填 ${missing.n_null}` : ''].filter(Boolean).join('，')
        : '';
      return `<tr><td><span class="mono tiny">${esc(fid)}</span><div class="small">${esc(f.prompt)}</div></td>
        <td class="small">${val}</td>
        <td class="mono tiny">${e.n_valid != null ? e.n_valid : '—'}</td>
        <td class="tiny muted">${esc(missTxt || '—')}</td></tr>`;
    }).join('');
    if (!rows) return '<div class="empty">尚无成员答案。</div>';
    return `<div class="matrix-wrap"><table class="grid"><thead><tr>
      <th>变量</th><th>宿舍层汇总</th><th>有效 n</th><th>缺失（按原因码）</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  /* ------------------------------------------------------------------ 图鉴 */
  function evidenceHTML(ev, key) {
    if (!ev || !ev.groups || !ev.groups.length) {
      return `<div class="tiny muted">${esc(ev && ev.reason ? ev.reason : '无自动证据')}</div>`;
    }
    return `<details class="evidence"><summary>证据链（${ev.groups.length} 组 · 得分 ${ev.score}）</summary>
      <div class="ev-body">
        <div class="tiny muted">规则 <span class="mono">${esc(ev.rule_id || key)}</span> · 版本 <span class="mono">${esc(ev.rule_version || '')}</span>
          · 维度：${(ev.dimensions || []).map(d => esc(d)).join(' / ') || '—'}</div>
        ${ev.groups.map(g => `<div class="ev-group">
          <span class="ev-name">${esc(g.dimension)}</span>
          <span class="badge ${g.satisfied ? 'ok' : 'mute'}">${g.satisfied ? '满足' : '未满足'}</span>
          <span class="badge ${g.direct ? 'copper' : 'mute'}">${g.direct ? '直接证据' : '辅助证据'}</span>
          <span class="ev-fields">${(g.fields || []).join(', ')}</span>
          <div class="ev-obs">${esc(JSON.stringify(g.observed || {}))}</div>
        </div>`).join('')}
        ${ev.reason ? `<div class="tiny muted" style="margin-top:6px">判定：${esc(ev.reason)}</div>` : ''}
      </div></details>`;
  }

  function candidateCard(r, opts) {
    const { selectable, kind, selected } = opts;
    const isSelected = selected === r.candidate_id;
    return `<div class="candidate ${r.status === 'matched' ? 'matched' : ''} ${isSelected ? 'top' : ''}">
      <div class="spread">
        <div class="row" style="gap:8px">
          <strong>${esc(r.candidate_name || r.candidate_id)}</strong>
          ${badge(r.status)}
          ${r.source === 'manual' ? '<span class="badge info">手动选择</span>' : ''}
          ${r.requires_human_confirm ? '<span class="badge warn">需人工确认</span>' : ''}
          ${r.optional ? '<span class="badge mute">可选</span>' : ''}
          ${isSelected ? '<span class="badge ok">当前展示</span>' : ''}
        </div>
        <div class="row">
          <span class="tiny muted mono">score ${r.score}</span>
          ${selectable ? `<button class="btn btn-sm" data-action="pick-${kind}" data-id="${esc(r.candidate_id)}">${isSelected ? '已选择' : '选它'}</button>` : ''}
        </div>
      </div>
      ${r.explanation ? `<p class="small" style="margin:6px 0 0">${esc(r.explanation)}</p>` : ''}
      ${r.reason ? `<p class="tiny muted" style="margin:4px 0 0">${esc(r.reason)}</p>` : ''}
      ${evidenceHTML(r.evidence || r, r.candidate_id)}
    </div>`;
  }

  function placeCards(results, isCreator, selectable) {
    if (!results || !results.length) return '<div class="empty">尚无地点候选：需要先完成公共信息与个人模块。</div>';
    return `<div class="stack" style="margin-top:10px">${results.map(r =>
      candidateCard(r, { selectable: selectable && isCreator, kind: 'place', selected: null })).join('')}</div>`;
  }

  async function renderAtlas(app) {
    if (!state.me) { location.hash = '#/'; return; }
    const [me, own, dorm] = await Promise.all([
      api('GET', '/api/me'), api('GET', '/api/me/atlas'), api('GET', '/api/dorm/atlas'),
    ]);
    state.me = me;
    state.answers = hydrateAnswers(me.answers);
    const isCreator = me.member.is_creator;
    const species = own.results.filter(r => r.candidate_kind === 'species');
    const identities = own.results.filter(r => r.candidate_kind === 'identity');
    const chosenSpecies = species.find(r => r.selected);
    const chosenIdentity = identities.find(r => r.selected);
    const autoSpecies = species.find(r => r.status === 'matched' && r.source !== 'manual');
    const main = chosenSpecies || autoSpecies || species[0] || null;

    const styles = [
      ['warm', '温和叙述'], ['deadpan', '冷面吐槽'], ['epic', '史诗旁白'],
      ['documentary', '纪录片解说'], ['fairytale', '童话口吻'],
    ];

    app.innerHTML = `<div class="stack">
      <section class="role-card">
        <div class="rc-kicker">Member Card · ${esc(me.member.anon_code)}</div>
        <div class="rc-name">${esc(main ? main.candidate_name : '暂无自动角色')}</div>
        <div class="rc-sub">${esc(me.dorm.dorm_alias)} · ${main ? (main.status === 'matched' ? '规则匹配' : '候选原型') : '证据不足，可手动选择'}</div>
        <div class="rc-quote">${esc(main && main.explanation ? main.explanation : '完成个人模块后，规则引擎会根据你勾选的事实给出候选；没有足够证据时不会强行分配。')}</div>
        <div class="rc-badges">
          ${chosenIdentity ? `<span class="badge copper">身份 · ${esc(chosenIdentity.candidate_name)}</span>` : ''}
          ${main ? `<span class="badge info">${esc(main.rule_version)}</span>` : ''}
          <span class="badge mute">叙事风格 · ${esc(styles.find(s => s[0] === state.narrative)[1])}</span>
        </div>
      </section>

      <section class="card">
        <div class="spread"><h2>叙事风格</h2><div class="tiny muted">只影响文案口吻，与物种/身份/地点完全解耦。</div></div>
        <div class="options" style="margin-top:10px">
          ${styles.map(([id, label]) => `<label class="opt${state.narrative === id ? ' checked' : ''}">
            <input type="radio" name="narrative" value="${id}" ${state.narrative === id ? 'checked' : ''} data-narrative> ${label}</label>`).join('')}
        </div>
      </section>

      <section class="card">
        <div class="spread"><h2>动物 / 形象</h2><div class="tiny muted">规则 ${esc(own.rule_version)} · 每名成员单独匹配</div></div>
        <p class="muted small">至少两个独立证据维度且含一个直接证据才会自动匹配；否则只给候选。</p>
        ${species.filter(r => r.status === 'matched').length > 1
          ? `<div class="notice" style="margin-top:10px">有 ${species.filter(r => r.status === 'matched').length}
             个原型同时满足证据门槛。系统不强制唯一角色，你可以从中择一确认，其余保留为并列匹配。</div>` : ''}
        <div class="stack" style="margin-top:10px">
          ${species.length ? species.map(r => candidateCard(r, {
            selectable: true, kind: 'species', selected: chosenSpecies ? chosenSpecies.candidate_id : null,
          })).join('') : '<div class="empty">还没有可用的角色证据。</div>'}
        </div>
        <details style="margin-top:12px"><summary class="small muted">查看全部候选的完整评估（含证据不足）</summary>
          <div class="stack" style="margin-top:8px">
            ${own.evaluation.filter(r => r.candidate_kind === 'species').map(r => candidateCard(r, {
              selectable: false, kind: 'species', selected: null,
            })).join('')}
          </div>
        </details>
      </section>

      <section class="card">
        <h2>身份角色</h2>
        <p class="muted small">涉及年龄、家庭、心理的身份一律不自动匹配，只能手动选择。</p>
        <div class="stack" style="margin-top:10px">
          ${identities.length ? identities.map(r => candidateCard(r, {
            selectable: true, kind: 'identity',
            selected: chosenIdentity ? chosenIdentity.candidate_id : null,
          })).join('') : '<div class="empty">暂无身份候选。</div>'}
        </div>
        <details style="margin-top:12px"><summary class="small muted">手动指定身份</summary>
          <div class="options" style="margin-top:8px">
            ${(own.manual_options.identity || []).map(s =>
              `<button class="btn btn-sm" data-action="pick-identity" data-id="${esc(s.candidate_id)}">${esc(s.candidate_name)}</button>`).join('')}
          </div>
        </details>
      </section>

      <section class="card">
        <div class="spread"><h2>宿舍地点</h2>
          <div class="tiny muted">${isCreator ? '创建者可以指定最终地点' : '只有创建者可以指定最终地点'}</div></div>
        <p class="muted small">地点按宿舍层匹配：至少一个核心直接证据 + 一个独立辅助证据。</p>
        <div class="stack" style="margin-top:10px">
          ${dorm.dorm.results.length ? dorm.dorm.results.map(r => candidateCard(r, {
            selectable: true, kind: 'place',
            selected: (dorm.dorm.results.find(x => x.selected) || {}).candidate_id,
          })).join('') : '<div class="empty">还没有地点候选。</div>'}
        </div>
        ${isCreator ? `<details style="margin-top:12px"><summary class="small muted">手动指定地点</summary>
          <div class="options" style="margin-top:8px">
            ${(dorm.dorm.manual_options || []).map(p =>
              `<button class="btn btn-sm" data-action="pick-place" data-id="${esc(p.candidate_id)}"
                title="${esc(p.note || '')}">${esc(p.candidate_name)}${p.manual_only ? '（仅手动）' : ''}${p.requires_human_confirm ? '（需人工确认）' : ''}</button>`).join('')}
          </div></details>` : ''}
      </section>

      <div class="notice">人物与地点是创意化表达，不能解释为科学人格、心理或社会身份诊断。所有结果都可查看触发字段、证据组与规则版本。</div>
    </div>`;

    $$('[data-narrative]').forEach(el => el.addEventListener('change', () => {
      state.narrative = el.value;
      localStorage.setItem(LS_STYLE, el.value);
      render();
    }));
  }

  /* ------------------------------------------------------------------ 管理 */
  async function renderAdmin(app) {
    const key = localStorage.getItem(LS_ADMIN);
    if (!key) {
      app.innerHTML = `<section class="card" style="max-width:560px">
        <h1>管理员入口</h1>
        <p class="muted">用于导出匿名数据、处理公共信息分歧、运行聚类实验。密钥保存在服务器 <span class="mono">data/admin.key</span> 或环境变量 <span class="mono">SUDIAN_ADMIN_KEY</span>。</p>
        <div class="row"><input type="password" id="adminKey" placeholder="管理员密钥" style="width:min(320px,100%)">
        <button class="btn btn-primary" data-action="admin-login">进入</button></div>
      </section>`;
      return;
    }
    let overview, dorms, runs, preview;
    try {
      [overview, dorms, runs, preview] = await Promise.all([
        api('GET', '/api/admin/overview'),
        api('GET', '/api/admin/dorms'),
        api('GET', '/api/admin/cluster/runs'),
        api('GET', '/api/admin/cluster/preview'),
      ]);
    } catch (err) {
      if (err.status === 401) {
        localStorage.removeItem(LS_ADMIN);
        toast('管理员密钥无效', true);
        return renderAdmin(app);
      }
      throw err;
    }
    state.adminOverview = overview;

    const latest = overview.clusters || {};
    app.innerHTML = `<div class="stack">
      <section class="card">
        <div class="spread">
          <div><h1 style="margin-bottom:4px">管理台</h1>
            <div class="tiny muted">问卷 ${esc(overview.survey_version)} · 规则 ${esc(overview.rule_version)} · 数据库 ${overview.integrity}</div></div>
          <div class="row">
            <button class="btn btn-sm" data-action="recompute-all">重算全部</button>
            <button class="btn btn-sm btn-ghost" data-action="admin-logout">退出</button>
          </div>
        </div>
        <div class="grid-3" style="margin-top:14px">
          ${stat('宿舍数', overview.n_dorms)}
          ${stat('成员数', overview.n_members)}
          ${stat('已提交', overview.n_submitted)}
          ${stat('未解决分歧', overview.open_conflicts)}
        </div>
      </section>

      <section class="card">
        <h2>导出（匿名）</h2>
        <p class="muted small">所有文件只含匿名 ID，不含令牌、填写码或可识别个人的信息。
          自由文本 M40 不进入原始答案与完整数据包；确需文本请用「自由文本（已脱敏）」。</p>
        <div class="row" style="margin-top:8px">
          ${['answers|原始答案', 'public_answers|公共答案', 'derived|派生特征', 'matches|匹配结果', 'clusters|实验日志', 'text_notes|自由文本（已脱敏）', 'bundle|完整数据包']
            .map(s => { const [k, label] = s.split('|');
              return `<button class="btn btn-sm" data-action="export" data-kind="${k}">${label}</button>`; }).join('')}
        </div>
      </section>

      <section class="card">
        <div class="spread"><h2>聚类实验</h2>
          <div class="tiny muted">宿舍为样本单位 · Dataset A（有可核实电量）/ B（行为特征）分开报告</div></div>
        ${overview.numpy && overview.numpy.available === false ? `<div class="notice danger" style="margin-top:10px">
          <strong>聚类依赖未安装：</strong>${esc(overview.numpy.error || 'numpy 不可用')}<br>
          ${esc(overview.numpy.hint || '')}。问卷、宿舍汇总、图鉴与导出仍可正常使用。
        </div>` : ''}
        <div class="grid-2" style="margin-top:12px">
          ${['A', 'B'].map(name => {
            const p = preview.previews[name] || {};
            const run = latest[name];
            return `<div class="card flat">
              <div class="spread"><h3>Dataset ${name}</h3>
                <span class="badge ${p.runnable ? 'ok' : 'warn'}">${p.runnable ? '可运行' : '样本不足'}</span></div>
              <div class="kv small" style="margin-top:8px">
                <dt>有效宿舍</dt><dd class="mono">${p.n_samples != null ? p.n_samples : '—'}</dd>
                <dt>特征数</dt><dd class="mono">${p.n_features != null ? p.n_features : '—'}</dd>
                <dt>剔除</dt><dd class="mono">${(p.exclusions || []).length}</dd>
                <dt>最低样本</dt><dd class="mono">${p.min_required != null ? p.min_required : '—'}</dd>
              </div>
              ${run ? `<div class="notice ${run.status === 'completed' ? 'info' : ''}" style="margin-top:10px">
                ${badge(run.status)} ${run.status === 'completed'
                  ? `K=${run.k} · 轮廓系数 ${run.metrics.silhouette} · 稳定性 ${run.metrics.stable ? '较好' : '不足'}`
                  : esc((run.metrics && run.metrics.reason) || run.notes || '')}</div>` : '<div class="tiny muted" style="margin-top:10px">尚未运行。</div>'}
              <div class="row" style="margin-top:10px">
                <button class="btn btn-sm" data-action="cluster-run" data-dataset="${name}">运行</button>
                <button class="btn btn-sm btn-ghost" data-action="cluster-force" data-dataset="${name}">强制重跑</button>
              </div>
            </div>`;
          }).join('')}
        </div>
        ${runs.runs.length ? `<details style="margin-top:14px"><summary class="small muted">实验记录（${runs.runs.length}）</summary>
          <div class="matrix-wrap" style="margin-top:8px"><table class="grid"><thead><tr>
            <th>时间</th><th>数据集</th><th>状态</th><th>K</th><th>样本</th><th>轮廓系数</th><th>结论</th></tr></thead>
          <tbody>${runs.runs.map(r => `<tr>
            <td class="mono tiny">${esc((r.created_at || '').replace('T', ' ').slice(0, 19))}</td>
            <td class="mono">${esc(r.dataset)}</td><td>${badge(r.status)}</td>
            <td class="mono">${r.k || '—'}</td><td class="mono">${r.n_samples}</td>
            <td class="mono">${r.metrics && r.metrics.silhouette != null ? r.metrics.silhouette : '—'}</td>
            <td class="tiny">${r.metrics ? esc(r.metrics.conclusion || '') : ''}</td></tr>`).join('')}</tbody></table></div>
        </details>` : '<div class="tiny muted" style="margin-top:10px">尚无实验记录。</div>'}
      </section>

      <section class="card">
        <h2>宿舍列表</h2>
        <div class="matrix-wrap"><table class="grid"><thead><tr>
          <th>宿舍</th><th>模式</th><th>状态</th><th>成员</th><th>分歧</th><th>创建时间</th><th></th></tr></thead>
        <tbody>${dorms.dorms.map(d => `<tr>
          <td><strong>${esc(d.dorm_alias)}</strong><div class="mono tiny">${esc(d.dorm_id)}</div></td>
          <td class="tiny">${d.mode === 'multi' ? '多人' : '单人'}</td>
          <td>${badge(d.status === 'active' ? 'dorm_active' : d.status)}</td>
          <td class="mono">${d.n_members}</td>
          <td class="mono">${d.n_conflicts}</td>
          <td class="mono tiny">${esc((d.created_at || '').slice(0, 16).replace('T', ' '))}</td>
          <td><button class="btn btn-sm" data-action="admin-dorm" data-id="${esc(d.dorm_id)}">详情</button></td>
        </tr>`).join('') || '<tr><td colspan="7" class="empty">还没有宿舍数据。</td></tr>'}</tbody></table></div>
      </section>
    </div>`;
  }

  function stat(label, value) {
    return `<div class="card flat" style="text-align:center;padding:14px">
      <div class="tiny muted">${label}</div>
      <div class="mono" style="font-size:26px;line-height:1.2">${value}</div></div>`;
  }

  /* ------------------------------------------------------------------ 弹窗表单 */
  function modalFieldForm(fields, values, title, onSubmit, scope) {
    const html = fields.map(f => fieldHTML(f, scope)).join('');
    openModal(title, html,
      `<button data-action="close-modal">取消</button>
       <button class="btn btn-primary" id="modalSubmit">保存</button>`);
    const body = $('#modalBody');
    const backup = state.answers;
    const temp = {};
    fields.forEach(f => { temp[f.id] = values[f.id]; });
    state.answers = Object.assign({}, backup, temp);

    body.addEventListener('change', (e) => {
      const t = e.target;
      if (t.dataset.single) {
        state.answers[t.dataset.single] = { choice: t.value };
        body.innerHTML = fields.map(f => fieldHTML(f, scope)).join('');
      } else if (t.dataset.multi) {
        const fid = t.dataset.multi;
        const cur = state.answers[fid] || { choices: [], quantities: {} };
        const set = new Set(cur.choices || []);
        t.checked ? set.add(t.value) : set.delete(t.value);
        const noneOpt = (state.byId[fid].options || []).find(o => o.code === 'none');
        if (noneOpt) {
          if (t.checked && t.value === 'none') { set.clear(); set.add('none'); }
          else if (t.checked && set.has('none')) set.delete('none');
        }
        state.answers[fid] = { choices: Array.from(set), quantities: cur.quantities || {} };
        body.innerHTML = fields.map(f => fieldHTML(f, scope)).join('');
      } else if (t.dataset.matrix) {
        const fid = t.dataset.matrix;
        const cur = state.answers[fid] || { rows: {} };
        cur.rows = cur.rows || {};
        cur.rows[t.dataset.row] = t.value;
        state.answers[fid] = cur;
      } else if (t.dataset.number !== undefined) {
        const v = t.value === '' ? undefined : Number(t.value);
        state.answers[t.dataset.number] = { value: v };
      } else if (t.dataset.text !== undefined) {
        state.answers[t.dataset.text] = { text: t.value };
      }
    });

    $('#modalSubmit').addEventListener('click', async () => {
      const payload = {};
      for (const f of fields) {
        const p = state.answers[f.id];
        if (p !== undefined) payload[f.id] = p;
      }
      state.answers = backup;
      closeModal();
      await onSubmit(payload);
    });
  }

  /* ------------------------------------------------------------------ 动作 */
  const actions = {
    'close-modal': closeModal,
    reload: () => render(),
    'leave-session': () => {
      localStorage.removeItem(LS_TOKEN);
      state.me = null; state.answers = {}; state.publicState = null;
      toast('已切换为新的匿名会话');
      location.hash = '#/';
      render();
    },
    'start-dorm': async () => {
      const mode = $('#modeGrid').dataset.mode;
      const consent = $('#consent').checked;
      if (!consent) return toast('请先勾选同意匿名参与', true);
      const alias = ($('#aliasInput').value || '').trim();
      try {
        const res = await api('POST', '/api/dorm', { mode, consent, alias });
        localStorage.setItem(LS_TOKEN, res.member.token);
        state.lastJoinCode = res.join_code;
        state.me = await api('GET', '/api/me');
        state.sectionTouched = false;
        updateTabs();
        if (res.join_code) {
          openModal('宿舍创建成功', `<p>把这串填写码告诉室友（6–8 位数字，72 小时内有效）：</p>
            <div class="code-display">${esc(res.join_code)}</div>
            <p class="tiny muted" style="margin-top:10px">系统只保存哈希，之后无法再次查看；遗失可在「宿舍」页重新生成。</p>`,
            `<button data-action="close-modal">稍后</button><button class="btn btn-primary" data-action="go-survey">开始填写</button>`);
        }
        location.hash = '#/survey';
        render();
      } catch (err) { toast(err.message, true); }
    },
    'join-dorm': async () => {
      const code = ($('#joinCode').value || '').trim();
      const consent = $('#joinConsent').checked;
      if (!consent) return toast('请先勾选同意匿名参与', true);
      if (!code) return toast('请输入填写码', true);
      try {
        const res = await api('POST', '/api/dorm/join', { code, consent });
        localStorage.setItem(LS_TOKEN, res.member.token);
        state.me = await api('GET', '/api/me');
        state.sectionTouched = false;
        updateTabs();
        toast(`已加入 ${res.dorm.dorm_alias}`);
        location.hash = '#/survey';
        render();
      } catch (err) { toast(err.message, true); }
    },
    'go-survey': () => { closeModal(); location.hash = '#/survey'; render(); },
    'submit-form': async () => {
      try {
        const res = await api('POST', '/api/me/submit', {});
        state.me = res;
        toast('已提交，宿舍汇总与图鉴已更新');
        location.hash = '#/dorm';
        render();
      } catch (err) {
        const info = err.info || {};
        if (info.fields) {
          toast(`还有 ${info.fields.length} 项必填未完成：${info.fields.slice(0, 6).map(f => f.field_id).join('、')}`, true);
          info.fields.forEach(f => {
            const el = $(`[data-field-wrap="${f.field_id}"]`);
            if (el) el.classList.add('invalid');
          });
        } else toast(err.message, true);
      }
    },
    'rotate-code': async () => {
      try {
        const res = await api('POST', '/api/dorm/join-code/rotate', {});
        state.lastJoinCode = res.join_code;
        render();
      } catch (err) { toast(err.message, true); }
    },
    'print-dorm': () => window.print(),
    'edit-public': async () => {
      const fields = state.survey.fields.filter(f => f.module === 'P');
      const pub = await loadPublicState();
      const values = {};
      for (const [fid, a] of Object.entries(pub.public_answers)) {
        values[fid] = hydrateOne(fid, a);
      }
      modalFieldForm(fields, values, '宿舍公共信息', async (payload) => {
        try {
          await api('PUT', '/api/dorm/public', { answers: payload });
          toast('公共信息已保存');
          render();
        } catch (err) { toast(err.message, true); }
      }, 'public');
    },
    'confirm-public': async (el) => {
      try {
        await api('POST', '/api/dorm/public/checkin', { field_id: el.dataset.field, decision: 'confirmed' });
        toast('已确认');
        render();
      } catch (err) { toast(err.message, true); }
    },
    'dispute-public': async (el) => {
      const fid = el.dataset.field;
      const f = state.byId[fid];
      const pub = await loadPublicState();
      const values = { [fid]: hydrateOne(fid, pub.public_answers[fid]) };
      modalFieldForm([f], values, `提出更正：${fid}`, async (payload) => {
        try {
          await api('POST', '/api/dorm/public/checkin', {
            field_id: fid, decision: 'disputed', proposed: payload[fid],
          });
          toast('已记录你的更正，等待核对');
          render();
        } catch (err) { toast(err.message, true); }
      }, 'public');
    },
    'pick-species': async (el) => pickMatch('species', el.dataset.id),
    'pick-identity': async (el) => pickMatch('identity', el.dataset.id),
    'pick-place': async (el) => {
      try {
        await api('POST', '/api/dorm/match', { candidate_id: el.dataset.id, action: 'select' });
        toast('已指定地点');
        render();
      } catch (err) { toast(err.message, true); }
    },
    'admin-login': async () => {
      const key = ($('#adminKey').value || '').trim();
      if (!key) return toast('请输入密钥', true);
      localStorage.setItem(LS_ADMIN, key);
      try {
        await api('GET', '/api/admin/overview');
        render();
      } catch (err) {
        localStorage.removeItem(LS_ADMIN);
        toast('密钥无效', true);
      }
    },
    'admin-logout': () => { localStorage.removeItem(LS_ADMIN); render(); },
    'recompute-all': async () => {
      try {
        const res = await api('POST', '/api/admin/recompute', {});
        toast(`已重算 ${res.recomputed.length} 间宿舍`);
        render();
      } catch (err) { toast(err.message, true); }
    },
    export: async (el) => {
      try {
        const key = localStorage.getItem(LS_ADMIN) || '';
        const res = await fetch(`/api/admin/export/${el.dataset.kind}`, {
          headers: { 'X-Admin-Key': key },
        });
        if (!res.ok) {
          toast('导出失败：' + res.status, true);
          return;
        }
        const blob = await res.blob();
        const cd = res.headers.get('content-disposition') || '';
        const m = /filename="([^"]+)"/.exec(cd);
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = m ? m[1] : `export_${el.dataset.kind}`;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 4000);
      } catch (err) { toast(err.message, true); }
    },
    'cluster-run': (el) => runCluster(el.dataset.dataset, false),
    'cluster-force': (el) => runCluster(el.dataset.dataset, true),
    'admin-dorm': async (el) => {
      const id = el.dataset.id;
      try {
        const res = await api('GET', `/api/admin/dorm/${id}`);
        const conflicts = Object.entries(res.public.conflicts || {}).flat().filter(c => c.status === 'open');
        openModal(`宿舍 ${res.dorm.dorm_alias}`, `
          <div class="kv small">
            <dt>ID</dt><dd class="mono">${esc(res.dorm.dorm_id)}</dd>
            <dt>模式</dt><dd>${res.dorm.mode === 'multi' ? '多人协同' : '单人'}</dd>
            <dt>状态</dt><dd>${badge(res.dorm.status === 'active' ? 'dorm_active' : res.dorm.status)}</dd>
            <dt>成员</dt><dd>${res.members.length}</dd>
          </div>
          <h3 style="margin-top:16px">成员</h3>
          <table class="grid"><thead><tr><th>匿名编号</th><th>状态</th><th>答题数</th><th></th></tr></thead>
          <tbody>${res.members.map(m => `<tr>
            <td class="mono">${esc(m.anon_code)}${m.is_creator ? ' · 创建者' : ''}</td>
            <td>${badge(m.status)}</td><td class="mono">${m.n_answers}</td>
            <td>${m.status !== 'withdrawn' ? `<button class="btn btn-sm btn-danger" data-action="delete-member" data-id="${esc(m.member_id)}" data-dorm="${esc(res.dorm.dorm_id)}">撤销并删除</button>` : '—'}</td>
          </tr>`).join('')}</tbody></table>
          ${conflicts.length ? `<h3 style="margin-top:16px">未解决的公共信息分歧</h3>
            ${conflicts.map(c => `<div class="notice danger" style="margin-top:8px">
              <strong>${esc(c.field_id || c.field)}</strong>
              <div class="tiny">原值 ${esc(JSON.stringify(c.original_value))} → 异议值 ${esc(JSON.stringify(c.proposed_value))}</div>
              <div class="row" style="margin-top:6px">
                <button class="btn btn-sm" data-action="resolve" data-id="${esc(c.conflict_id)}" data-res="accept">采纳更正</button>
                <button class="btn btn-sm" data-action="resolve" data-id="${esc(c.conflict_id)}" data-res="keep">维持原值</button>
                <button class="btn btn-sm btn-ghost" data-action="resolve" data-id="${esc(c.conflict_id)}" data-res="dismiss">驳回</button>
              </div></div>`).join('')}` : ''}
          <h3 style="margin-top:16px">派生特征</h3>
          <div class="tiny muted">${res.features.length} 项，示例：${res.features.slice(0, 3).map(f => esc(f.feature_id)).join('、')}…</div>
        `);
      } catch (err) { toast(err.message, true); }
    },
    'delete-member': async (el) => {
      if (!confirm('确认撤销该成员的记录并删除其个人答案？宿舍汇总会立即重算。')) return;
      try {
        await api('DELETE', `/api/admin/member/${el.dataset.id}`);
        toast('已撤销并重算');
        closeModal();
        render();
      } catch (err) { toast(err.message, true); }
    },
    resolve: async (el) => {
      const map = { accept: 'accept', keep: 'keep', dismiss: 'dismiss' };
      try {
        await api('POST', `/api/admin/conflict/${el.dataset.id}/resolve`, { action: map[el.dataset.res] });
        toast('已处理');
        closeModal();
        render();
      } catch (err) { toast(err.message, true); }
    },
  };

  function hydrateOne(fid, a) {
    const single = { [fid]: a };
    return hydrateAnswers(single)[fid];
  }

  async function pickMatch(kind, id) {
    try {
      await api('POST', '/api/me/match', { kind, candidate_id: id, action: 'select' });
      toast('已记下你的选择（手动选择，不是算法识别）');
      render();
    } catch (err) { toast(err.message, true); }
  }

  async function runCluster(dataset, force) {
    toast(`正在运行 Dataset ${dataset}…`);
    try {
      const res = await api('POST', '/api/admin/cluster/run', { dataset, force });
      if (res.status === 'insufficient_sample') toast('样本不足：已记录原因，未运行 K-Means', true);
      else if (res.status === 'completed') toast(`完成：K=${res.metrics.selected_k}，轮廓系数 ${res.metrics.silhouette}`);
      else toast((res.metrics && res.metrics.reason) || '运行失败，详见记录', true);
      render();
    } catch (err) { toast(err.message, true); }
  }

  /* ------------------------------------------------------------------ 事件委托 */
  document.addEventListener('click', (e) => {
    const nav = e.target.closest('[data-nav]');
    if (nav) {
      e.preventDefault();
      location.hash = '#/' + (nav.dataset.nav || '');
      return;
    }
    const secBtn = e.target.closest('[data-section]');
    if (secBtn) {
      state.section = secBtn.dataset.section;
      state.sectionTouched = true;
      render();
      return;
    }
    const act = e.target.closest('[data-action]');
    if (act) {
      const fn = actions[act.dataset.action];
      if (fn) { e.preventDefault(); fn(act); }
    }
  });

  document.addEventListener('change', (e) => {
    const t = e.target;
    if (t.closest('#modal')) return;  // 弹窗表单自己处理
    if (t.dataset.single) {
      const fid = t.dataset.single;
      const payload = { choice: t.value };
      queueSave(fid, payload, t.dataset.scope);
      rerenderAfterChange(fid, t.dataset.scope);
      return;
    }
    if (t.dataset.multi) {
      const fid = t.dataset.multi;
      const cur = state.answers[fid] || { choices: [], quantities: {} };
      const set = new Set(cur.choices || []);
      t.checked ? set.add(t.value) : set.delete(t.value);
      const q = cur.quantities || {};
      if (!t.checked) delete q[t.value];
      // “无”与其他项互斥
      const noneOpt = (state.byId[fid].options || []).find(o => o.code === 'none');
      if (t.checked && noneOpt && t.value === 'none') set.clear(), set.add('none');
      else if (t.checked && noneOpt && set.has('none')) set.delete('none');
      queueSave(fid, { choices: Array.from(set), quantities: q }, t.dataset.scope);
      rerenderAfterChange(fid, t.dataset.scope);
      return;
    }
    if (t.dataset.matrix) {
      const fid = t.dataset.matrix;
      const cur = state.answers[fid] || { rows: {} };
      cur.rows = cur.rows || {};
      cur.rows[t.dataset.row] = t.value;
      queueSave(fid, cur, t.dataset.scope || 'member');
      return;
    }
    if (t.dataset.number) {
      const fid = t.dataset.number;
      const v = t.value === '' ? undefined : Number(t.value);
      if (v === undefined) return;
      queueSave(fid, { value: v }, t.dataset.scope || 'member');
      return;
    }
    if (t.dataset.qty) {
      const fid = t.dataset.qty;
      const cur = state.answers[fid] || { choices: [], quantities: {} };
      cur.quantities = cur.quantities || {};
      cur.quantities[t.dataset.code] = t.value === '' ? undefined : Number(t.value);
      queueSave(fid, cur, t.dataset.scope || 'member');
      return;
    }
    if (t.dataset.text !== undefined) {
      queueSave(t.dataset.text, { text: t.value }, t.dataset.scope || 'member');
      return;
    }
  });

  document.addEventListener('input', (e) => {
    const t = e.target;
    if (t.closest('#modal')) return;
    if (t.dataset.text !== undefined) {
      clearTimeout(t._timer);
      t._timer = setTimeout(() => queueSave(t.dataset.text, { text: t.value }, t.dataset.scope || 'member'), 550);
      const counter = $(`[data-count="${t.dataset.text}"]`);
      if (counter) counter.textContent = `${t.value.length}/${t.maxLength}`;
    }
  });

  function rerenderAfterChange(fid, scope) {
    const wrap = $(`[data-field-wrap="${fid}"]`);
    if (!wrap) return;
    const f = state.byId[fid];
    const fresh = document.createElement('div');
    fresh.innerHTML = fieldHTML(f, scope);
    wrap.replaceWith(fresh.firstElementChild);
    // 依赖该字段的后续字段（跳题 / 动态矩阵）也需要重绘
    const dependents = (state.survey.fields || []).filter(x => depsOf(x).includes(fid));
    dependents.forEach(d => {
      const w = $(`[data-field-wrap="${d.id}"]`);
      if (!w) return;
      const node = document.createElement('div');
      node.innerHTML = fieldHTML(d, scope);
      w.replaceWith(node.firstElementChild);
    });
    updateProgress();
  }

  document.addEventListener('click', (e) => {
    if (e.target.closest('#modal')) return;
    const na = e.target.closest('[data-na]');
    if (na) {
      e.preventDefault();
      const scope = na.dataset.scope || 'member';
      queueSave(na.dataset.na, { na: na.dataset.status }, scope);
      rerenderAfterChange(na.dataset.na, scope);
      return;
    }
    const clear = e.target.closest('[data-clear-na]');
    if (clear) {
      e.preventDefault();
      delete state.answers[clear.dataset.clearNa];
      const wrap = $(`[data-field-wrap="${clear.dataset.clearNa}"]`);
      if (wrap) {
        const f = state.byId[clear.dataset.clearNa];
        const node = document.createElement('div');
        node.innerHTML = fieldHTML(f, 'member');
        wrap.replaceWith(node.firstElementChild);
      }
    }
  });

  /* ------------------------------------------------------------------ 启动 */
  async function boot() {
    state.survey = await api('GET', '/api/survey');
    state.byId = Object.fromEntries(state.survey.fields.map(f => [f.id, f]));
    try {
      state.me = await api('GET', '/api/me');
      state.answers = hydrateAnswers(state.me.answers);
    } catch (err) {
      if (err.status === 401) localStorage.removeItem(LS_TOKEN);
    }
    window.addEventListener('hashchange', render);
    await render();
  }

  boot().catch((err) => {
    $('#app').innerHTML = `<div class="card"><h2>初始化失败</h2>
      <p class="muted">${esc(err.message || err)}</p>
      <p class="tiny muted">请确认服务已启动，并刷新页面。</p></div>`;
  });
})();
