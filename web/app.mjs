import { getCase, getResults, readState, summary, money } from './model.mjs';

const REPO = 'https://github.com/YEMIN11238/mcd-usual-migrate';
const $ = id => document.getElementById(id);
const escape = text => String(text).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
const icons = {
  burger: '<svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M5 13c1-6 5-9 11-9s10 3 11 9H5Zm0 11h22c0 3-2 4-5 4H10c-3 0-5-1-5-4ZM4 18h24M5 22l5-3 6 3 6-3 5 3"/><path d="m12 8 .1.1M18 7l.1.1M21 10l.1.1"/></svg>',
  side: '<svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m7 13 3 15h13l3-15-5 2-5-2-5 2-4-2ZM9 13 8 5l4-1 2 10M16 13V3h4v11M23 14l1-9 4 1-2 8"/></svg>',
  drink: '<svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 10h18l-3 18H10L7 10ZM6 7h20M17 7l2-5h6M12 16h8M13 20h6"/></svg>'
};

let data;
let state;

function updateURL() {
  const params = new URLSearchParams({ case: state.caseId, allow: state.allow ? '1' : '0', budget: String(state.budgetFen / 100) });
  history.replaceState(null, '', `${location.pathname}?${params}`);
}

function renderCase() {
  const item = getCase(data, state.caseId);
  $('case-tabs').innerHTML = data.cases.map(c => `<button class="case-tab" type="button" data-case="${escape(c.id)}" aria-pressed="${c.id === item.id}">${escape(c.tab)}</button>`).join('');
  $('case-date').textContent = `${item.date} 真实记录`;
  $('case-intro').textContent = item.intro;
  $('allow-label').textContent = item.toggle_label;
  $('allow-detail').textContent = item.toggle_detail;
  $('case-source').href = `${REPO}/blob/main/${item.source}`;
  $('recipe').innerHTML = item.components.map(c => `<div class="recipe-item" data-icon="${c.icon}"><div class="food-icon" aria-hidden="true">${icons[c.icon]}</div><div class="recipe-meta"><strong>${escape(c.name)}</strong><small>${escape(c.note)}</small></div></div>`).join('');
}

function planProof(plan, source) {
  return `<p class="proof-title">${escape(plan.product_name)}</p>${plan.components.map(c => `<p>${escape(c.slot)}：${escape(c.actual)}${c.applied_modifications.length ? ` · ${escape(c.applied_modifications.join('、'))}` : ''}</p>`).join('')}<p>核价时间：${escape(plan.quoted_at)}（北京时间）</p><span class="trace">traceId: ${escape(plan.trace_id || '未提供')}</span><p>核价响应确认套餐及总价，未逐项回显全部特制，未验证实际出餐。</p><a href="${REPO}/blob/main/${source}" target="_blank" rel="noopener noreferrer">查看可复现记录 ↗</a>`;
}

function storeCard(row, item, index) {
  const names = { exact: '保留原样', changed: '许可替代', blocked: '必须项未满足', over: '超出金额上限' };
  const shortName = row.store_name.replace(/^麦当劳/, '').replace(/餐厅$/, '');
  const best = row.best;
  const actual = best ? best.components.map(c => c.actual).join(' · ') : '';
  const content = best
    ? `<div class="price-row"><span class="price">${money(best.price_fen)}</span><span class="price-label">官方历史核价</span></div>${best.changes.length ? `<p class="change-line">${best.changes.map(escape).join('<br>')}</p>` : '<p class="preserved">✓ 原餐品及要求的特制参数均保留</p>'}${row.status === 'over' ? '<p class="change-line">这份报价超过你所选的金额上限，仅供对照。</p>' : ''}`
    : `<p class="no-price">先停下，不替你换餐。</p><p class="store-reason">${escape(item.blocked_detail)}</p>`;
  const other = row.plans.slice(1).map(p => `<p class="other-plan">其他已录制方案 ${money(p.price_fen)}${p.inBudget ? '' : '（超出所选上限）'}<br>${escape(p.changes.join('；') || '原要求参数均保留')}<br>核价时间 ${escape(p.quoted_at)}<span class="trace">${escape(p.trace_id || '未提供')}</span></p>`).join('');
  const proof = best ? planProof(best, item.source) + other : `${row.issues.map(t => `<p>${escape(t)}</p>`).join('')}<p>缺少可用选项时不提交核价，没有虚构 ¥0 报价。不推断永久停售或库存原因。</p><a href="${REPO}/blob/main/${item.source}" target="_blank" rel="noopener noreferrer">查看套餐选项证据 ↗</a>`;
  return `<article class="store-card status-${row.status}" data-store="${escape(row.store_code)}"><div class="store-head"><div><span class="store-label">STORE ${String(index + 1).padStart(2, '0')}</span><h3>${escape(shortName)}</h3><p class="store-address">${best ? escape(actual) : '同套餐 · 同次技术查询'}</p></div><span class="status-pill">${names[row.status]}</span></div><div class="store-body">${content}</div><details class="quote-details"><summary>${best ? '查看核价记录与具体搭配' : '为什么没有报价？'}</summary><div class="proof">${proof}</div></details></article>`;
}

function renderResults() {
  const item = getCase(data, state.caseId);
  const rows = getResults(data, state);
  $('allow-change').checked = state.allow;
  $('budget').value = state.budgetFen / 100;
  $('budget-value').textContent = money(state.budgetFen);
  const eligible = rows.filter(r => ['exact', 'changed'].includes(r.status));
  let heading, note;
  if (!eligible.length) {
    heading = '当前金额上限内，没有可选方案';
    note = '你可以调高比较上限；必须保留的条件不会自动放宽。';
  } else if (rows.some(r => r.status === 'blocked')) {
    heading = `${eligible.length} 家能保留这份老样子`;
    note = '另一家缺少必须项的可用匹配。试着打开餐单里的替代许可。';
  } else if (eligible.some(r => r.status === 'changed')) {
    heading = '你明确允许后，调整方案出现了';
    note = '改动逐条列出；仍然优先保留金额上限内的原样方案。';
  } else {
    heading = `${eligible.length} 家都能保留原要求`;
    note = '先比较原样方案，再决定是否接受许可调整与价格变化。';
  }
  $('result-summary').innerHTML = `<strong>${heading}</strong><p>${note}</p>`;
  $('stores').innerHTML = rows.map((row, i) => storeCard(row, item, i)).join('');
  const small = $('recipe').querySelectorAll('small')[1];
  if (small) {
    small.textContent = state.allow ? '已明确允许本场景列出的替代项' : '必须保留 · 不自动替换';
    small.classList.toggle('modified-note', state.allow);
  }
  updateURL();
}

async function clipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const box = document.createElement('textarea');
    box.value = text;
    box.style.cssText = 'position:fixed;left:-9999px;top:0';
    box.setAttribute('readonly', '');
    document.body.append(box);
    box.select();
    const copied = document.execCommand('copy');
    box.remove();
    if (!copied) throw new Error('无法自动复制');
  }
}

async function boot() {
  try {
    const response = await fetch('./data.json');
    if (!response.ok) throw new Error('记录未能加载');
    data = await response.json();
    if (data.mode !== 'recorded' || !data.cases?.length) throw new Error('记录格式不正确');
    state = readState(data, location.search);
    renderCase();
    renderResults();
    $('case-tabs').addEventListener('click', event => {
      const button = event.target.closest('button[data-case]');
      if (!button) return;
      const item = getCase(data, button.dataset.case);
      state = { caseId: item.id, allow: false, budgetFen: item.budget_yuan * 100 };
      $('share-status').textContent = '';
      renderCase();renderResults();
    });
    $('allow-change').addEventListener('change', event => { state.allow = event.target.checked;renderResults(); });
    $('budget').addEventListener('input', event => { state.budgetFen = Math.round(Number(event.target.value) * 100);renderResults(); });
    $('reset').addEventListener('click', () => {
      state.allow = false;state.budgetFen = getCase(data, state.caseId).budget_yuan * 100;
      $('share-status').textContent = '';renderResults();
    });
    $('copy-summary').addEventListener('click', async () => {
      try { await clipboard(`${summary(data, state)}\n\n${location.href}`);$('share-status').textContent = '已复制比较摘要，包含历史日期与演示链接。'; }
      catch { $('share-status').textContent = '浏览器未允许复制，请使用地址栏分享当前链接。'; }
    });
    $('share').addEventListener('click', async () => {
      const content = { title: '老样子，换家店。', text: `真实接口历史回放｜${getCase(data, state.caseId).title}`, url: location.href };
      try {
        if (navigator.share) { await navigator.share(content);$('share-status').textContent = '已打开系统分享面板。'; }
        else { await clipboard(location.href);$('share-status').textContent = '演示链接已复制，朋友打开会看到相同设置。'; }
      } catch (error) { if (error.name !== 'AbortError') $('share-status').textContent = '可以使用浏览器菜单分享当前链接。'; }
    });
    window.addEventListener('popstate', () => { state = readState(data, location.search);renderCase();renderResults(); });
    document.documentElement.dataset.ready = 'true';
  } catch {
    $('result-summary').innerHTML = `<div class="load-error">历史记录暂时没有加载成功。请刷新重试，或<a href="${REPO}/blob/main/docs/case-difference-20261020.md">直接阅读实测报告</a>。</div>`;
    ['allow-change', 'budget', 'reset', 'copy-summary', 'share'].forEach(id => { $(id).disabled = true; });
  }
}

boot();
