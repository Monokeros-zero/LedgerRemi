import { charts, drawLines } from './charts.js';
import { normalizeCatalog, UNASSIGNED_DIVISION } from './catalog.js';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const auth = $('#auth'), shell = $('#shell'), content = $('#content'), dialog = $('#dialog');
const pages = {overview: '总览', transactions: '交易', imports: '导入账单', budgets: '预算包', catalog: '账本设置'};
const directions = {expense: '支出', income: '收入', transfer: '转账'};
const statuses = {actual: '真实', virtual: '虚拟', excluded: '排除'};
const reimbursement = {none: '无需报销', eligible: '可报销', pending: '待报销', reimbursed: '已报销'};
const periods = {day: '日', week: '周', month: '月', year: '年', custom: '自定义'};
const homePeriods = {year: '年', month: '月', week: '周', custom: '自定义'};
const modeNames = {amortized: '分摊视角', cash: '现金流视角'};
const format = new Intl.NumberFormat('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
let token = '', configured = false, idleMs = 1800000, idleTimer, toastTimer, sessionGeneration = 0;
let data, page = 'overview', catalogTab = 'accounts', report, pending, preview, selected = new Map(), pageNumber = 0;
let loadSequence = 0, categoryDrill = '', trendStack = false;
let balanceAccount = '';
const filters = {view: 'month', mode: 'amortized', anchor: '', start: '', end: ''};

export function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char]));
}

export function money(value) { return `¥${format.format(value / 100)}`; }
const yuan = value => (value / 100).toFixed(2);
const signTone = value => value < 0 ? 'negative' : 'positive';
const nowLocal = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 19);
const localAt = timestamp => new Date((timestamp + 8 * 3600) * 1000).toISOString().slice(0, 19).replace('T', ' ');
const account = id => data.accounts.find(row => row.id === id)?.name || '—';
const categoryById = id => data.categories.find(row => row.id === id);
const divisionById = id => data.division_catalog.find(row => row.id === id);
const iconGlyph = key => data.icons.find(icon => icon.id === key)?.glyph || '🏷️';
const action = (name, label, css = 'secondary') => `<button type="button" class="${css}" data-action="${name}">${label}</button>`;
const text = (name, label, value = '', type = 'text', attributes = '') => `<label>${label}<input name="${name}" type="${type}" value="${esc(value)}" ${attributes}></label>`;
const area = (name, label, value = '') => `<label>${label}<textarea name="${name}" rows="2">${esc(value)}</textarea></label>`;
const checkbox = (name, label, checked = false) => `<label><input name="${name}" type="checkbox" ${checked ? 'checked' : ''}>${label}</label>`;
const mapOptions = object => Object.entries(object).map(([value, label]) => ({value, label}));
const simpleOptions = values => values.map(value => ({value, label: value}));
const accountOptions = () => data.accounts.map(row => ({value: row.id, label: row.name}));
const categoryOptions = (direction = null, roots = false) => data.categories
  .filter(row => (!direction || row.direction === direction) && (!roots || !row.parent_id))
  .map(row => ({value: row.id, label: `${iconGlyph(row.icon)} ${row.label}`}));
const divisionOptions = () => data.division_catalog.map(row => ({value: row.id, label: row.name}));
const divisionChangeOptions = () => data.catalogEditable ? [...divisionOptions(), {value:UNASSIGNED_DIVISION,label:'未划分'}] : divisionOptions();
const budgetOptions = () => data.budgets.map(row => ({value: row.id, label: row.name}));

export function iconMark(key) {
  return `<span class="catalog-icon" aria-hidden="true">${esc(iconGlyph(key))}</span>`;
}

function categoryLabel(id) {
  const row = categoryById(id);
  return `<span class="catalog-label">${iconMark(row?.icon)}<span>${esc(row?.label || '未分类')}</span></span>`;
}

function divisionBadge(id) {
  const row = divisionById(id);
  if (!row) return esc(id || '未划分');
  return `<span class="division-badge" style="--division-color:${esc(row.color)}">${esc(row.name)}</span>`;
}

function iconPicker(current) {
  if (!data.catalogEditable) return '';
  const choices = [{id: '', glyph: '✦', label: '自动匹配'}, ...data.icons];
  const selected = choices.find(icon => icon.id === current) || choices[0];
  return `<fieldset class="icon-picker"><legend>图标</legend><p class="icon-selection" aria-live="polite">${esc(selected.glyph)} ${esc(selected.label)}</p><div class="icon-grid">${choices.map(icon => `
    <label class="icon-option"><input type="radio" name="icon" value="${esc(icon.id)}" ${icon.id === (current || '') ? 'checked' : ''}>
      <span aria-hidden="true" class="icon-glyph">${esc(icon.glyph)}</span><span>${esc(icon.label)}</span></label>`).join('')}</div></fieldset>`;
}

function options(items, values = '', blank = null) {
  const existing = Array.isArray(values) ? values : [values];
  const choices = blank === null ? items : [{value: '', label: blank}, ...items];
  return choices.map(({value, label}) => `<option value="${esc(value)}" ${existing.includes(value) ? 'selected' : ''}>${esc(label)}</option>`).join('');
}

function select(name, title, items, selectedValue = '', blank = null, multiple = false) {
  return `<label>${title}<select name="${name}" ${multiple ? 'multiple' : ''}>${options(items, selectedValue, blank)}</select></label>`;
}

function fields(form) {
  const values = Object.fromEntries(new FormData(form));
  for (const input of $$('input[type=checkbox]', form)) values[input.name] = input.checked;
  for (const input of $$('select[multiple]', form)) values[input.name] = [...input.selectedOptions].map(option => option.value);
  return values;
}

function toast(message, error = false) {
  const target = $('#toast');
  target.textContent = message;
  target.classList.toggle('error', error);
  target.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { target.hidden = true; }, 4200);
}

function renewIdle() {
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    if (token) fetch('/api/logout', {method: 'POST', keepalive: true, headers: {'X-Remi-Session': token}}).catch(() => {});
    showAuth('账本因闲置已锁定。');
  }, idleMs);
}

async function api(path, {method = 'GET', body, download = false} = {}) {
  const headers = token ? {'X-Remi-Session': token} : {};
  const generation = sessionGeneration;
  if (body !== undefined && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  const response = await fetch(`/api${path}`, {method, headers, body});
  if (generation !== sessionGeneration) throw new Error('账本会话已结束');
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    if (response.status === 401 && token) showAuth(error.error);
    throw new Error(error.error || `请求失败（${response.status}）`);
  }
  if (token) renewIdle();
  if (download) {
    const url = URL.createObjectURL(await response.blob());
    const a = document.createElement('a');
    a.href = url;
    a.download = download;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    return;
  }
  return response.status === 204 ? null : response.json();
}

function showAuth(message = '') {
  token = '';
  data = report = pending = preview = null;
  selected.clear();
  sessionGeneration++;
  clearTimeout(idleTimer);
  if (dialog.open) dialog.close();
  dialog.replaceChildren();
  content.replaceChildren();
  shell.hidden = true;
  auth.hidden = false;
  $('#auth-title').textContent = configured ? '解锁账本' : '创建本地账本';
  $('#auth-description').textContent = configured ? '使用账号和账本口令继续。' : '设置账号和账本口令。口令用于加密此设备上的账本。';
  $('#auth-submit').textContent = configured ? '解锁账本' : '创建账本';
  const field = $('#auth-form').elements.password;
  field.value = '';
  field.autocomplete = configured ? 'current-password' : 'new-password';
  field.minLength = configured ? 0 : 8;
  $('#auth-error').textContent = message;
  $('#auth-error').hidden = !message;
}

$('#auth-form').addEventListener('submit', async event => {
  event.preventDefault();
  const button = $('#auth-submit');
  button.disabled = true;
  $('#auth-error').hidden = true;
  try {
    const response = await api(configured ? '/login' : '/setup', {method: 'POST', body: fields(event.currentTarget)});
    token = response.token;
    configured = true;
    $('#auth-form').elements.password.value = '';
    await bootstrap();
    filters.anchor = data.today;
    switchPage(page);
    auth.hidden = true;
    shell.hidden = false;
  } catch (error) {
    $('#auth-error').textContent = error.message;
    $('#auth-error').hidden = false;
  } finally { button.disabled = false; }
});

$('#logout').addEventListener('click', async () => {
  try { await api('/logout', {method: 'POST'}); } finally { showAuth(); }
});
window.addEventListener('pagehide', () => { if (token) navigator.sendBeacon('/api/logout', token); });
window.addEventListener('pageshow', event => { if (event.persisted) showAuth(); });

function setTheme(value) {
  document.documentElement.dataset.theme = value;
  $('#theme').setAttribute('aria-pressed', String(value === 'dark'));
  if (page === 'overview' && report && data) render();
}
const savedTheme = localStorage.getItem('remi-theme') || localStorage.getItem('notemoney-theme');
setTheme(savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
$('#theme').addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  localStorage.setItem('remi-theme', next);
  setTheme(next);
});

async function bootstrap() {
  data = normalizeCatalog(await api('/bootstrap'));
  const notice = $('#catalog-update');
  if (notice) notice.hidden = data.catalogEditable;
  $('#avatar').textContent = Array.from(data.owner)[0]?.toUpperCase() || 'R';
  $('#avatar').title = data.owner;
  $('#pending-nav').textContent = data.pending;
  $('#pending-nav').hidden = !data.pending;
}

function switchPage(next) {
  page = next;
  if (page === 'overview' && filters.view === 'day') filters.view = 'week';
  selected.clear();
  pageNumber = 0;
  categoryDrill = '';
  $('#breadcrumb').textContent = `个人账本 / ${pages[next]}`;
  for (const button of $$('#nav button')) {
    if (button.dataset.page === next) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  content.innerHTML = '<div class="panel muted">正在读取账本…</div>';
  load().catch(error => { if (token) content.innerHTML = `<p class="notice warn">${esc(error.message)}</p>`; });
}

$('#nav').addEventListener('click', event => {
  const button = event.target.closest('[data-page]');
  if (button) switchPage(button.dataset.page);
});

async function load() {
  const generation = ++loadSequence;
  if (page === 'imports') {
    const history = await api('/import/history');
    if (generation !== loadSequence) return;
    pending = history;
  } else if (page !== 'catalog') {
    const list = page === 'transactions';
    const query = new URLSearchParams(Object.entries({...filters, charts: page === 'overview' ? 'adaptive' : '',
      transactions: list ? '1' : '0', limit: list ? '40' : '', offset: list ? String(pageNumber * 40) : ''}).filter(([, value]) => value));
    const result = await api(`/overview?${query}`);
    if (generation !== loadSequence) return;
    if (list && pageNumber > 0 && pageNumber * 40 >= result.transaction_count) {
      pageNumber = Math.max(0, Math.ceil(result.transaction_count / 40) - 1);
      return load();
    }
    report = result;
  }
  render();
}

async function refresh() { await bootstrap(); await load(); }

const heading = (title, subtitle, buttons = '') => `<div class="page-head"><div><h1>${title}</h1><p class="muted">${subtitle}</p></div><div class="actions">${buttons}</div></div>`;
const empty = (title, detail, button = '') => `<div class="empty"><span class="empty-icon" aria-hidden="true">◇</span><h3>${title}</h3><p class="small">${detail}</p>${button}</div>`;
const stat = (label, value, help = '', css = '') => `<article class="stat ${css}"><span>${label}</span><strong class="money">${value}</strong>${help ? `<small>${help}</small>` : ''}</article>`;
const panel = (title, inner, extra = '', css = '') => `<section class="panel ${css}"><div class="panel-head"><h2>${title}</h2>${extra}</div>${inner}</section>`;
const segmented = (name, choices, active) => `<div class="segmented" role="group" aria-label="${({view:'时间区间',mode:'统计口径',tab:'设置分类'})[name]}">${Object.entries(choices).map(([value, label]) => `<button type="button" data-${name}="${value}" aria-pressed="${value === active}">${label}</button>`).join('')}</div>`;

function filterBar() {
  const f = filters;
  const expanded = ['account_id','category_id','division','direction','status','min_amount','max_amount','merchant','keyword'].some(key => f[key]);
  return `<div class="filterbar">${segmented('view', page === 'overview' ? homePeriods : periods, f.view)}${f.view === 'custom' ? '' : `${action('previous-date','‹','icon-button')}${action('next-date','›','icon-button')}`}
    <span class="date-range">${esc(report.range.join(' 至 '))}</span><i class="grow"></i>${segmented('mode', modeNames, f.mode)}</div>
    ${f.view === 'custom' ? `<form class="range-box" id="range-form">${text('start','开始日期',f.start,'date','required')}${text('end','结束日期',f.end,'date','required')}<button class="secondary" type="submit">应用日期</button></form>` : ''}
    <details class="filters" ${expanded ? 'open' : ''}><summary>筛选交易${expanded ? ' · 已应用' : ''}</summary>
    <form id="filter-form" class="field-grid">${select('account_id','账户',accountOptions(),f.account_id,'全部账户')}${select('category_id','分类',categoryOptions(),f.category_id,'全部分类')}
    ${select('division','划分',divisionChangeOptions(),f.division,'全部划分')}${select('direction','方向',mapOptions(directions),f.direction,'全部方向')}
    ${select('status','状态',mapOptions(statuses),f.status,'全部状态')}${text('min_amount','最低金额',f.min_amount,'number','min="0" step="0.01"')}
    ${text('max_amount','最高金额',f.max_amount,'number','min="0" step="0.01"')}${text('merchant','商户',f.merchant,'search')}${text('keyword','关键字',f.keyword,'search')}
    <div class="actions">${action('clear-filters','重置')}<button class="primary" type="submit">应用筛选</button></div></form></details>`;
}

function stats() {
  const sum = report.budgets.filter(budget => budget.period === 'month').reduce((total, budget) => total + budget.remaining, 0);
  return `<div class="stats">${stat('净支出', money(report.expense), modeNames[filters.mode], 'highlight')}${stat('收入',money(report.income))}
    ${stat('自付净额',money(report.self_paid),'扣除退款与报销')}${stat('月度预算包剩余',report.budgets.some(budget => budget.period === 'month') ? money(sum) : '—')}</div>`;
}

function homeStats() {
  const total = data.accounts.reduce((sum, row) => sum + (!balanceAccount || row.id === balanceAccount ? row.balance : 0), 0);
  return `<div class="stats" style="grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr))">
    ${stat('总收入', money(report.income), '', 'highlight')}${stat('总支出', money(report.expense), `${modeNames[filters.mode]}净额`)}
    ${stat(balanceAccount ? '账户余额' : '总余额', money(total), select('balance_account','余额账户',accountOptions(),balanceAccount,'全部账户'))}</div>`;
}

function render() {
  if (!data) return;
  if (page === 'overview') {
    content.innerHTML = heading('账本总览','',action('new-transaction','＋ 记一笔','primary large')) + homeStats() + filterBar() + charts({report, data, categoryDrill, trendStack, budgetCard, panel, balanceAccount});
    drawLines(content, report, balanceAccount);
  } else if (page === 'transactions') renderTransactions();
  else if (page === 'imports') renderImports();
  else if (page === 'budgets') renderBudgets();
  else renderCatalog();
}

function renderTransactions() {
  const current = report.transactions;
  const maximum = Math.max(0, Math.ceil(report.transaction_count / 40) - 1);
  const selectable = current.filter(row => !row.adjustment && !row.disposal_for && row.direction !== 'transfer');
  const checked = selectable.length > 0 && selectable.every(row => selected.has(row.id));
  const table = `<div class="table-scroll"><table class="table"><thead><tr><th class="check"><input type="checkbox" id="select-page" aria-label="选择本页" ${checked ? 'checked' : ''}></th>
    <th>发生时间</th><th>商户 / 备注</th><th>分类</th><th>划分</th><th>账户</th><th>状态</th><th class="ta-right">口径金额</th><th></th></tr></thead><tbody>${current.map(transactionRow).join('')}</tbody></table></div>`;
  const pager = maximum ? `<div class="pager"><span class="muted small">${pageNumber + 1} / ${maximum + 1} 页</span>${action('table-previous','上一页')}${action('table-next','下一页')}</div>` : '';
  const buttons = action('manage-divisions','管理划分') + action('new-virtual','计划支出') + action('new-transaction','＋ 记一笔','primary large');
  content.innerHTML = heading('交易明细','查找、补记和管理账本流水。',buttons) +
    filterBar() + stats() + `<section class="panel table-panel"><div class="panel-head"><h2>${report.transaction_count} 笔交易</h2><div class="toolbar">
    ${selected.size ? `<span class="muted small">已选 ${selected.size} 笔</span>${action('batch','批量编辑')}${[...selected.values()].every(row => row.direction === 'expense') ? action('batch-division','调整划分') : ''}${selected.size === 2 ? action('merge','合并两条') : ''}` : ''}</div></div>
    ${current.length ? table + pager : empty('这个区间还没有交易','选择其他日期，或补记一笔新的交易。',action('new-transaction','记一笔','primary'))}</section>`;
  if (maximum) {
    $('[data-action="table-previous"]').disabled = pageNumber === 0;
    $('[data-action="table-next"]').disabled = pageNumber === maximum;
  }
}

function transactionRow(row) {
  const accountName = row.direction === 'transfer' ? `${account(row.account_id)} 至 ${account(row.destination_id)}` : account(row.account_id);
  const label = row.merchant || row.note || directions[row.direction];
  const state = row.adjustment ? '余额校准' : row.disposal_for ? '处置' : row.months ? `${statuses[row.status]} · 分摊` : statuses[row.status];
  const credit = row.display_transfer_side === 1 || row.direction === 'income' || row.view_amount < 0;
  const prefix = row.status !== 'actual' ? '' : credit ? '+' : row.direction === 'transfer' && !filters.account_id ? '' : '−';
  return `<tr><td class="check">${row.adjustment || row.disposal_for || row.direction === 'transfer' ? '' : `<input type="checkbox" data-select-id="${row.id}" aria-label="选择 ${esc(label)}" ${selected.has(row.id) ? 'checked' : ''}>`}</td>
    <td><time datetime="${esc(row.local_time)}">${esc(row.day)}</time></td><td class="wrap"><b>${esc(label)}</b>${row.note && row.merchant ? `<em>${esc(row.note)}</em>` : ''}</td>
    <td>${row.category_id ? categoryLabel(row.category_id) : esc(directions[row.direction])}</td>
    <td>${row.division || row.direction === 'expense' && !row.adjustment ? divisionBadge(row.division) : '—'}</td>
    <td>${esc(accountName)}</td><td><span class="pill ${row.status === 'actual' ? 'accent' : ''}">${state}</span></td>
    <td class="ta-right money ${credit ? 'positive' : ''}"><b>${prefix}${money(Math.abs(row.view_amount))}</b>${row.view_amount !== row.amount ? `<em>原额 ${money(row.amount)}</em>` : ''}</td>
    <td class="ta-right"><button class="text-button" data-action="transaction-detail" data-id="${row.id}">详情</button></td></tr>`;
}

function modal(title, inner, onSubmit = null, {submit = '保存', bind = null, wide = false} = {}) {
  if (dialog.open) dialog.close();
  dialog.classList.toggle('mapping-dialog',wide);
  dialog.innerHTML = `<header class="modal-title"><h2 id="dialog-title">${title}</h2><button type="button" class="icon-button" data-close aria-label="关闭">×</button></header>
    ${onSubmit ? `<form class="form-body">${inner}<p class="form-error" role="alert" hidden></p><div class="form-foot"><button type="button" class="secondary" data-close>取消</button><button type="submit" class="primary">${submit}</button></div></form>` : inner}`;
  for (const button of $$('[data-close]', dialog)) button.addEventListener('click', () => dialog.close());
  const icons = $('.icon-picker', dialog);
  if (icons) icons.addEventListener('change', event => {
    const selected = data.icons.find(icon => icon.id === event.target.value);
    $('.icon-selection', icons).textContent = selected ? `${selected.glyph} ${selected.label}` : '✦ 自动匹配';
  });
  const form = $('form', dialog);
  if (onSubmit) form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = $('button[type=submit]', form), errorBox = $('.form-error', form);
    errorBox.hidden = true;
    button.disabled = true;
    try {
      await onSubmit(fields(form), form);
      if (dialog.open && dialog.contains(form)) dialog.close();
    } catch (error) {
      errorBox.textContent = error.message;
      errorBox.hidden = false;
    } finally { button.disabled = false; }
  });
  if (bind) bind(form || dialog);
  dialog.showModal();
}

async function saveAndRefresh(path, method, body, message = '已保存') {
  await api(path, {method, body});
  try { await refresh(); toast(message); }
  catch (error) { if (token) toast(`${message}。页面刷新失败，${error.message}`,true); }
}

async function transactionForm(row = null, virtual = false) {
  const preset = row || await api('/defaults?direction=expense');
  const direction = row?.direction || 'expense', status = virtual ? 'virtual' : row?.status || 'actual';
  const able = row?.ended_month ? 'disabled' : '';
  modal(row ? '编辑交易' : virtual ? '新建计划支出' : '记一笔', `<div class="form-grid">
    ${text('amount','金额（元）',row ? yuan(row.amount) : '','number',`required min="0.01" step="0.01" autofocus ${able}`)}
    ${select('direction','交易方向',mapOptions(virtual || row?.status === 'virtual' ? {expense:'支出'} : row?.direction === 'transfer' ? {transfer:'转账'} : directions),direction)}
    ${select('category_id','分类',categoryOptions(direction),preset.category_id)}${select('division','划分',divisionOptions(),preset.division || '','未划分')}
    ${select('account_id','账户',accountOptions(),preset.account_id)}${select('destination_id','转入账户',accountOptions(),row?.destination_id,'请选择')}
    ${text('occurred_at','发生时间',row?.local_time || nowLocal(),'datetime-local',`required step="1" ${able}`)}${text('merchant','商户 / 对方',row?.merchant || '','text','maxlength="250"')}
    <div class="wide">${area('note','备注',row?.note)}</div></div>
    <details class="group-details" ${virtual || status !== 'actual' || row?.months ? 'open' : ''}><summary>账单状态、分摊与报销</summary><div class="form-grid">
    ${select('status','账单状态',mapOptions(status === 'virtual' ? {virtual:'虚拟'} : {actual:'真实', excluded:'排除', ...(row ? {} : {virtual:'虚拟'})}),status)}
    ${select('reimbursement','报销状态',mapOptions(reimbursement),row?.reimbursement || 'none')}
    ${text('months','分摊月数',preset.months || 0,'number',`min="0" max="1200" step="1" ${able}`)}
    <label>前各月手动金额（元）<input name="custom_amounts" value="${esc(row?.custom_amounts?.map(yuan).join(', ') || '')}" placeholder="用逗号分隔，末月自动补齐" ${able}></label>
    ${select('recurrence','重复周期',mapOptions({month:'每月',year:'每年'}),row?.recurrence,'不重复')}${select('budget_id','指定预算包',budgetOptions(),row?.budget_id,'按归集范围')}
    </div></details><p id="amortization-hint" class="notice" hidden>达到分摊提示金额，可在“账单状态、分摊与报销”中设置使用月数。</p>`, async (values, form) => {
    await form.pendingDefaults;
    values = fields(form);
    if (data.catalogEditable && values.division === '') values.division = null;
    if (row?.ended_month) Object.assign(values, {direction: row.direction, amount: yuan(row.amount), occurred_at: row.local_time, months: row.months, custom_amounts: row.custom_amounts.map(yuan).join(', ')});
    values.custom_amounts = (values.custom_amounts || '').trim().split(/[,，\s]+/).filter(Boolean);
    if (values.direction === 'transfer') values.status = 'actual';
    await saveAndRefresh(row ? `/transactions/${row.id}` : '/transactions', row ? 'PUT' : 'POST', values, row ? '交易已更新' : '交易已入账');
  }, {bind(form) {
    const f = form.elements;
    if (row?.ended_month) for (const name of ['direction','category_id','division','account_id','status','reimbursement','recurrence','budget_id']) {
      f[name].setAttribute('aria-disabled','true');
      f[name].addEventListener('change', () => { f[name].value = row[name] ?? ''; });
    }
    const toggle = (name, hide) => { f[name].closest('label').hidden = hide; };
    const visibility = () => {
      const transfer = f.direction.value === 'transfer', isExpense = f.direction.value === 'expense';
      const actual = f.status.value === 'actual';
      toggle('destination_id', !transfer);
      toggle('category_id', transfer);
      toggle('division', transfer);
      toggle('status', transfer);
      toggle('reimbursement', !isExpense || !actual);
      toggle('months', !isExpense || f.status.value === 'excluded');
      toggle('custom_amounts', !isExpense || !Number(f.months.value) || f.status.value === 'excluded');
      toggle('recurrence', !isExpense || f.status.value !== 'virtual');
      toggle('budget_id', !isExpense || f.status.value !== 'virtual');
      $('#amortization-hint', form).hidden = !isExpense || !actual || Number(f.months.value) > 0 || Number(f.amount.value) * 100 < data.settings.amortization_hint;
    };
    let sequence = 0, categoryChosen = false, divisionChosen = Boolean(row);
    async function updateDefaults(keepCategory = false) {
      const read = ++sequence;
      try {
        const query = new URLSearchParams({direction: f.direction.value, merchant: f.merchant.value, category_id: keepCategory ? f.category_id.value : ''});
        const result = await api(`/defaults?${query}`);
        if (sequence !== read || !form.isConnected) return;
        f.category_id.innerHTML = options(categoryOptions(f.direction.value),result.category_id);
        if (!divisionChosen) f.division.value = result.division || '';
        f.months.value = result.months;
        visibility();
      } catch (error) { toast(error.message, true); }
    }
    f.direction.addEventListener('change', () => {
      categoryChosen = false;
      if (!row?.ended_month) form.pendingDefaults = updateDefaults();
      visibility();
    });
    f.category_id.addEventListener('change', () => {
      categoryChosen = true;
      if (!row?.ended_month) form.pendingDefaults = updateDefaults(true);
    });
    f.division.addEventListener('change', () => { divisionChosen = true; });
    f.merchant.addEventListener('change', () => { if (!row?.ended_month && !row) form.pendingDefaults = updateDefaults(categoryChosen); });
    for (const name of ['status','months','amount']) f[name].addEventListener('input', visibility);
    visibility();
  }});
}

async function transactionDetail(row) {
  const original = data.schema_version >= 4 ? await api(`/transactions/${row.id}/sources`) : null;
  const realExpense = row.direction === 'expense' && row.status === 'actual' && !row.adjustment && !row.disposal_for;
  const operations = [!row.adjustment && !row.disposal_for ? action('edit','编辑') : '',
    row.status === 'virtual' ? action('confirm-virtual','确认入账','primary') : '',
    realExpense ? action('refund','添加退款') : '',
    realExpense && row.reimbursement !== 'none' ? action('reimbursement','关联回款') : '',
    row.reimbursement_for ? action('unlink-reimbursement','解除报销关联') : '',
    realExpense && row.months && !row.ended_month ? action('dispose','结束分摊') : '',
    row.recurrence ? action('recurrence',row.recurrence_paused ? '恢复周期' : '暂停周期') : '',
    action('history','操作记录'), !row.disposal_for ? action('delete','删除交易','secondary danger') : ''].join('');
  modal('交易详情', `<div class="stack"><div class="info-row"><div><h3>${esc(row.merchant || directions[row.direction])}</h3><p class="muted small">${esc(row.local_time.replace('T',' '))} · ${esc(statuses[row.status])}</p></div><strong class="money">${money(row.amount)}</strong></div>
    <div class="info-row"><div><b>${categoryLabel(row.category_id)}</b><p class="muted small">${divisionBadge(row.division)}</p></div><div>${esc(account(row.account_id))}${row.destination_id ? ` 至 ${esc(account(row.destination_id))}` : ''}</div></div>
    ${row.note ? `<p class="wrap">${esc(row.note)}</p>` : ''}${row.platform !== 'manual' ? `<p class="muted small wrap">来源 ${esc(({wechat:'微信支付',alipay:'支付宝',jd:'京东白条',system:'系统'})[row.platform] || row.platform)} ${esc(row.source_file)}${row.source_line ? ` 第 ${row.source_line} 行` : ''}${row.original_category ? ` · 原始分类 ${esc(row.original_category)}` : ''}</p>` : ''}
    ${original?.sources.length ? sourceDetails(original.sources, original.fields) : ''}
    ${row.months ? `<p class="notice">使用周期 ${row.months} 个月${row.ended_month ? `，已于 ${esc(row.ended_month.slice(0,7))} 结束` : ''}</p>` : ''}
    ${row.reimbursement !== 'none' ? `<p class="notice">${reimbursement[row.reimbursement]} · 回款 ${money(row.reimbursement_total)}</p>` : ''}
    ${row.refunds.length ? `<div><h3>退款</h3>${row.refunds.map(item => `<div class="info-row"><span class="small">${esc(localAt(item.occurred_at))} · ${money(item.amount)} ${esc(item.note)}</span><button class="text-button danger" data-refund-id="${item.id}">删除退款</button></div>`).join('')}</div>` : ''}
    <div class="row-actions">${operations}</div></div>`, null, {bind(root) {
      $('.stack', root).addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (button.dataset.refundId) {
          confirmAction('删除这笔退款？', () => saveAndRefresh(`/refunds/${button.dataset.refundId}`,'DELETE',undefined,'退款已删除'));
          return;
        }
        const handlers = {
          edit: () => transactionForm(row), refund: () => refundForm(row), reimbursement: () => reimbursementForm(row),
          history: () => historyModal(row),
          'unlink-reimbursement': () => confirmAction('解除这笔收入与原支出的报销关联？', () => transactionAction(row.reimbursement_for, 'unlink-reimbursement', {income_id:row.id})),
          'confirm-virtual': () => confirmAction('将这笔计划支出确认入账？', () => transactionAction(row.id,'confirm',{},'已确认入账')),
          recurrence: () => confirmAction(row.recurrence_paused ? '恢复这条周期生成规则？' : '暂停后续周期账单生成？', () => transactionAction(row.id,'recurrence',{paused:!row.recurrence_paused})),
          dispose: () => modal('结束长期采购分摊', `<p class="notice">处置当月起的未摊余额计入处置当天。</p>${text('date','处置日期',data.today,'date','required')}`, values => transactionAction(row.id,'dispose',values)),
          delete: () => confirmAction('删除这笔交易？关联的余额和统计会同步更新。', () => saveAndRefresh(`/transactions/${row.id}`,'DELETE',undefined,'交易已删除')),
        };
        if (handlers[button.dataset.action]) Promise.resolve(handlers[button.dataset.action]()).catch(error => toast(error.message, true));
      });
    }});
}

const transactionAction = (id, name, body, message) => saveAndRefresh(`/transactions/${id}/${name}`, 'POST', body, message);
function confirmAction(description, callback) { modal('确认操作', `<p class="notice">${esc(description)}</p>`, callback, {submit:'确认'}); }

function refundForm(row) {
  modal('添加退款', `<div class="form-grid">${text('amount','退款金额（元）','','number','required min="0.01" step="0.01" autofocus')}
    ${text('occurred_at','到账时间',nowLocal(),'datetime-local','required step="1"')}<div class="wide">${area('note','退款备注')}</div></div>`, values => transactionAction(row.id, 'refund', values, '退款已关联'));
}

async function reimbursementForm(row) {
  const receipts = await api(`/receipts?expense=${row.id}`);
  if (!receipts.length) { modal('关联报销回款','<p class="notice">请先把报销回款记为收入。</p>'); return; }
  const items = receipts.map(item => ({value:item.id,label:`${localAt(item.occurred_at).slice(0,10)} · ${item.merchant || item.note || '收入'} · ${money(item.amount)}`}));
  modal('关联报销回款', select('income_id','选择收入流水',items), values => transactionAction(row.id,'reimbursement',values,'已关联回款'));
}

async function historyModal(row) {
  const entries = await api(`/operations?id=${row.id}`);
  const type = {insert:'新增',update:'修改',delete:'删除'};
  modal('操作记录', `<div class="stack-sm">${entries.map(item => `<details class="group-details"><summary>${esc(localAt(item.created_at))} · ${type[item.action]}</summary><pre class="notice wrap">${esc(JSON.stringify(JSON.parse(item.changes), null, 2))}</pre></details>`).join('')}</div>`);
}

function batchForm(mode = 'edit') {
  if (mode === 'merge') {
    const records = [...selected.values()];
    const items = records.map(row => ({value:row.id,label:`${row.day} · ${row.merchant || row.note || row.platform} · ${money(row.amount)}`}));
    modal('合并两条交易', `<p class="notice">请选择要保留的主记录。被合并的流水会保留操作记录。</p>${select('main_id','主记录',items)}`, async values => {
      await saveAndRefresh('/transactions/merge','POST',{...values,other_id:items.find(item => item.value !== values.main_id).value},'交易已合并');
      selected.clear(); render();
    });
    return;
  }
  const divisionOnly = mode === 'division';
  const allExpenses = [...selected.values()].every(row => row.direction === 'expense');
  const divisionField = allExpenses ? select('division','划分',divisionChangeOptions(),'',divisionOnly ? '请选择划分' : '保持原划分') : '';
  const otherFields = divisionOnly ? '' : select('category_id','分类',categoryOptions(),'','保持原分类') +
    select('account_id','账户',accountOptions(),'','保持原账户');
  modal(divisionOnly ? `调整 ${selected.size} 笔支出的划分` : `批量编辑 ${selected.size} 笔交易`,
    `<div class="form-grid">${divisionField}${otherFields}</div>`, async values => {
    if (values.division === UNASSIGNED_DIVISION) values.division = null;
    await saveAndRefresh('/transactions/batch','POST',{...values,ids:[...selected.keys()]});
    selected.clear(); render();
  }, {bind(form) { if (divisionOnly) form.elements.division.required = true; }});
}

function sourceDetails(sources, labels = {}) {
  const table = (title, cells) => cells.length ? `<h3>${title}</h3><div class="table-scroll"><table class="table"><thead><tr><th>原始列</th><th>内容</th></tr></thead><tbody>${cells.map(cell => {
    const mapped = cell.fields?.map(key => labels[key]).filter(Boolean).join(' / ');
    return `<tr><td>${esc(cell.header || `第 ${cell.column} 列`)}${mapped && mapped !== cell.header ? `<em>${esc(mapped)}</em>` : ''}</td>
      <td class="source-cell">${esc(cell.value ?? '') || '—'}</td></tr>`;
  }).join('')}</tbody></table></div>` : '';
  return sources.map(source => `<details class="group-details source-detail"><summary class="wrap">${esc(source.source_file)} · 第 ${source.source_line} 行${source.unmatched_info.length ? ` · ${source.unmatched_info.length} 列未匹配` : ''}</summary>
    <div class="stack-sm">${table('原始账单字段',source.mapped_fields)}${table('未匹配信息',source.unmatched_info)}</div></details>`).join('');
}

function renderImports() {
  const platforms = {wechat:'微信支付', alipay:'支付宝', jd:'京东白条'};
  const canImport = data.schema_version >= 4;
  const recent = pending.reports.map(item => {
    const stats = item.report, review = item.review;
    return `<details class="group-details info-row"><summary>${esc(stats.filename)} · ${esc(platforms[item.platform] || item.platform)} · ${esc(account(stats.account_id))}</summary>
      <p class="muted small">新增 ${stats.new} · 跳过重复 ${stats.duplicate}${stats.enriched ? ` · 补存来源信息 ${stats.enriched}` : ''} · 待确认 ${review.open || 0} · 确认为同一笔 ${review.same || 0} · 确认为两笔 ${review.distinct || 0} · 异常 ${stats.errors}</p>
      ${stats.error_details?.length ? errorLines(stats.error_details) : ''}</details>`;
  }).join('');
  const review = pending.pending.map(item => {
    const row = item.payload;
    return `<div class="info-row"><div><b class="wrap">${esc(row.merchant || row.note || directions[row.direction])}</b><p class="muted small">${esc(localAt(row.occurred_at))} · ${money(row.amount)} · ${esc(account(row.account_id))}</p></div><button data-action="review" data-id="${item.id}" class="secondary">对比确认</button></div>`;
  }).join('');
  content.innerHTML = heading('导入账单','上传微信支付、支付宝、京东白条 CSV，也可手动映射其他 CSV 或 Excel。') +
    `<div class="grid-two">${panel('上传文件', `<form id="upload-form" class="form-body"><label class="file-label">账单文件<input type="file" name="file" required accept=".csv,.tsv,.xlsx"></label>
    <div class="form-grid">${select('account_id','入账账户',accountOptions(),'','自动选择')}${text('header_line','表头行号（可选）','','number','min="1" max="80" step="1"')}
    ${text('start','只导入自（可选）','','date')}${text('end','只导入到（可选）','','date')}</div><div class="row-actions">${checkbox('custom','手动映射列')}${action('last-year','最近一年')}</div>
    ${canImport ? '' : '<p class="notice">重启知余并重新解锁，即可使用新版导入。</p>'}
    <div class="form-foot"><button type="submit" class="primary" ${canImport ? '' : 'disabled'}>识别并预览</button></div></form>`)}` +
    panel(`疑似重复${pending.pending.length ? ` · ${pending.pending.length}` : ''}`, review || '<p class="muted small">当前没有待确认的记录。</p>') +
    panel('导入历史', recent || '<p class="muted small">还没有导入记录。</p>', '', 'wide') + '</div>';
}

function errorLines(errors) {
  return `<ul class="ranking">${errors.map(item => `<li><span>第 ${item.line} 行</span><span class="danger wrap">${esc(item.error)}</span></li>`).join('')}</ul>`;
}

async function importPreview(file, settings) {
  const body = new FormData();
  body.set('file', file);
  body.set('settings', JSON.stringify(settings));
  preview = await api('/import/preview', {method:'POST',body});
  if (preview.needs_mapping) {
    mappingForm(file, settings, preview);
    return;
  }
  const meta = preview;
  const sample = meta.samples.map(item => `<tr><td>${item.record.source_line}</td><td>${esc(localAt(item.record.occurred_at).slice(0,10))}</td>
    <td class="wrap">${esc(item.record.merchant || item.record.note || '—')}</td><td class="money">${money(item.record.amount)}</td><td>${({new:'新增',duplicate:'跳过',pending:'待确认'})[item.result]}</td></tr>`).join('');
  modal('确认导入账单', `<p class="notice wrap">${esc(meta.filename)} · ${esc(meta.platform_label)} · ${esc(meta.encoding)} · 表头第 ${meta.header_line} 行 · ${esc(account(meta.account_id))}</p>
    <div class="row-actions">${action('adjust-mapping','调整列映射')}</div>
    <div class="form-grid">${stat('新增',meta.counts.new)}${stat('跳过重复',meta.counts.duplicate)}${stat('疑似重复',meta.counts.pending)}${stat('异常',meta.error_count,`日期范围外 ${meta.outside} 行`)}</div>
    ${sample ? `<div class="table-scroll"><table class="table"><thead><tr><th>行号</th><th>时间</th><th>商户</th><th>金额</th><th>预览</th></tr></thead><tbody>${sample}</tbody></table></div>` : ''}
    ${meta.errors.length ? `<details class="group-details"><summary>查看异常行</summary>${errorLines(meta.errors)}</details>` : ''}`, async () => {
    const result = await api('/import/commit',{method:'POST',body:{preview_id:meta.preview_id}});
    preview = null;
    await refresh();
    toast(`已导入 ${result.new} 笔，跳过 ${result.duplicate} 笔，待确认 ${result.pending} 笔${result.enriched ? `，补存来源信息 ${result.enriched} 笔` : ''}`);
  }, {submit:'确认导入', bind(form) {
    $('[data-action="adjust-mapping"]', form).addEventListener('click', () => mappingForm(file, settings, meta));
  }});
}

function mappingForm(file, settings, meta) {
  const names = meta.fields;
  const columns = meta.headers.map((label,index) => ({value:String(index),label:`${index + 1} · ${label || '无表头'}`}));
  const samples = meta.sample_rows.length ? `<div class="table-scroll source-preview" tabindex="0" aria-label="原始账单样本"><table class="table"><thead><tr><th scope="col">原始行号</th>
    ${columns.map(({label}) => `<th scope="col">${esc(label)}</th>`).join('')}</tr></thead><tbody>
    ${meta.sample_rows.map(row => `<tr><th scope="row">${row.line}</th>${columns.map((_,index) => `<td class="source-cell">${esc(row.cells[index] ?? '') || '—'}</td>`).join('')}</tr>`).join('')}
    </tbody></table></div>` : '<p class="muted small">表头下方没有可预览的数据。</p>';
  modal('映射账单列', `<p class="notice wrap">${esc(meta.filename)} · 表头第 ${meta.header_line} 行${meta.builtin_label ? ` · ${esc(meta.builtin_label)}` : ''}</p>
    <div class="stack-sm"><h3>原始账单样本</h3>${samples}</div><p class="muted small">未映射的列会随交易保存在「未匹配信息」。</p>
    <div class="form-grid">${names.map(({key,label}) => select(key,label,columns,meta.mapping[key] == null ? '' : String(meta.mapping[key]),'不映射')).join('')}
    ${select('default_direction','未映射时的默认方向',mapOptions({expense:'支出',income:'收入'}),settings.default_direction || meta.mapping._default_direction,'请选择')}
    ${meta.builtin_label ? '' : text('platform','自定义平台名称',settings.platform || meta.platform || '','text','maxlength="40"') + checkbox('save_template','保存此列映射',Boolean(settings.save_template))}</div>`, values => {
    const mapping = Object.fromEntries(names.filter(({key}) => values[key] !== '').map(({key}) => [key,Number(values[key])]));
    return importPreview(file,{...settings,mapping,platform:values.platform,save_template:values.save_template,default_direction:values.default_direction});
  }, {submit:'预览账单', wide:true});
}

function reviewPending(item) {
  const row = item.payload;
  const options = item.candidates.map(candidate => ({value:candidate.id,label:`${localAt(candidate.occurred_at)} · ${candidate.merchant || candidate.note || '流水'} · ${money(candidate.amount)} · ${account(candidate.account_id)}`}));
  const platforms = {manual:'手工录入', wechat:'微信支付', alipay:'支付宝', jd:'京东白条'};
  const choose = (key, label, enabled = true) => `<label><span><input type="radio" name="keep" value="${key}" required ${enabled ? '' : 'disabled'}> ${label}</span></label>`;
  const comparisonRow = (record, choice) => `<tr><td>${choice}</td><td>${esc(localAt(record.occurred_at))}</td>
    <td class="wrap">${esc(record.merchant || record.note || '—')}${record.merchant && record.note ? `<em>${esc(record.note)}</em>` : ''}</td>
    <td class="money">${money(record.amount)}</td><td>${esc(record.status === 'excluded' ? '不计收支' : directions[record.direction] || '—')}</td>
    <td>${esc(account(record.account_id))}<em>${esc(platforms[record.platform] || record.platform)}</em></td>
    <td>${categoryLabel(record.category_id)}<em>${divisionBadge(record.division)}</em></td></tr>`;
  const comparison = candidate => `${candidate ? comparisonRow(candidate, choose('ledger', '保留账本记录')) : ''}
    ${comparisonRow(row, candidate ? choose('imported', '保留导入记录', Boolean(pending.can_keep_imported)) : choose('both', '导入这条'))}`;
  let candidate = item.candidates[0];
  modal('对比疑似重复流水', `<p class="muted">${candidate ? '同一笔交易请选择要保留的记录，两笔不同交易请选择「保留两条」。' : '疑似重复的账本记录已不存在，可以直接导入这条流水。'}</p>
    ${options.length > 1 ? select('transaction_id','切换要对比的账本记录',options,candidate.id) : ''}
    ${candidate ? `<p class="muted">${row.review_basis === 'same_source_values' ? '原始交易时间、金额和收支方向一致，两条流水的单号来自不同平台。' : '这笔由旧规则标记。当前规则要求原始交易时间精确到秒、金额和收支方向一致。'}</p>` : ''}
    <div class="table-scroll"><table class="table"><thead><tr><th>记录</th><th>交易时间</th><th>商户 / 备注</th><th>金额</th><th>收支</th><th>账户 / 来源</th><th>分类 / 划分</th></tr></thead>
    <tbody>${comparison(candidate)}</tbody></table></div>
    ${candidate ? choose('both', '保留两条') : ''}
    ${candidate && !pending.can_keep_imported ? '<p class="muted">重启知余服务后可以保留导入记录。</p>' : ''}
    ${row.source_rows?.length ? sourceDetails(row.source_rows) : ''}`, values => {
      const keep = values.keep;
      const body = keep === 'both' ? {decision:'distinct'} : {decision:'same', keep, transaction_id:candidate.id,
        candidate_revision:candidate.modified_seq};
      return saveAndRefresh(`/import/pending/${item.id}`,'POST',body,'已完成确认');
    }, {submit:'确认保留',wide:true,bind(form) {
      form.elements.transaction_id?.addEventListener('change', event => {
        candidate = item.candidates.find(record => record.id === event.target.value);
        $('tbody', form).innerHTML = comparison(candidate);
        for (const input of $$('input[name="keep"]', form)) input.checked = false;
      });
    }});
}

function budgetCard(item, detailed = false) {
  const periodLabel = {month:'月度',year:'年度',custom:'自定义'}[item.period];
  const ratio = item.allowance <= 0 ? (item.used + item.reserved > 0 ? 100 : 0) : Math.max(0, Math.min(100, (item.used + item.reserved) / item.allowance * 100));
  const ranking = (title, items, label) => items.length ? `<div><h3 class="small">${title}</h3><ul class="ranking">${items.map(([key, value]) => `<li>${label(key)}<b class="money">${money(value)}</b></li>`).join('')}</ul></div>` : '';
  const predictedOver = item.forecast != null && item.forecast > item.allowance;
  const prediction = predictedOver && item.allowance > 0 ? ` · 预计超 ${Math.round((item.forecast / item.allowance - 1) * 100)}%` : '';
  return `<article class="panel budget-item flat"><div class="panel-head"><h3>${esc(item.name)}</h3><span class="pill ${item.remaining < 0 ? 'warn' : 'accent'}">${periodLabel}${item.remaining < 0 ? ' · 超支' : ''}</span></div>
    <div class="amount-line"><strong class="money">${money(item.used)}</strong><span class="muted small">/ ${money(item.allowance)} ${periodLabel}额度</span></div>
    <div class="meter ${item.remaining < 0 ? 'over' : ''}" role="progressbar" aria-label="${esc(item.name)} 额度占用" aria-valuenow="${Math.round(ratio)}" aria-valuemin="0" aria-valuemax="100"><span style="width:${ratio}%"></span></div>
    <p class="small muted">${item.reserved ? `计划占用 ${money(item.reserved)} · ` : ''}<b class="${signTone(item.remaining)}">剩余 ${money(item.remaining)}</b>${item.carry_amount ? ` · 结转 ${money(item.carry_amount)}` : ''}</p>
    ${detailed ? `<div class="stack-sm section-gap"><p class="muted small">${esc(item.start)} 至 ${esc(item.end)}</p>${item.forecast !== null ? `<p class="notice ${predictedOver ? 'warn' : ''}">预计月末 ${money(item.forecast)}${prediction}</p>` : ''}
    ${item.remaining < 0 ? `<div class="grid-two">${ranking('超支包分类排行',item.category_spending,categoryLabel)}${ranking('超支包划分排行',item.division_spending,divisionBadge)}</div>` : ''}</div>` : ''}</article>`;
}

function renderBudgets() {
  const cards = report.budgets.map(item => budgetCard(item,true));
  const all = data.budgets.map(item => `<div class="info-row"><div><b>${esc(item.name)}</b><p class="muted small">${item.enabled ? '启用' : '暂停'} · ${money(item.amount)}</p></div><button class="secondary" data-action="edit-budget" data-id="${item.id}">编辑</button></div>`).join('');
  content.innerHTML = heading('预算包','查看额度、计划占用和剩余可花。',action('new-budget','＋ 新建预算包','primary large')) + filterBar() +
    (cards.length ? `<div class="budget-list">${cards.join('')}</div>` : panel('预算进度',empty('当前区间没有预算进度','创建预算包，设定周期和归集范围。',action('new-budget','新建预算包','primary')))) +
    `<div class="section-gap">${panel('管理预算包',all || '<p class="muted small">暂无预算包。</p>')}</div>`;
}

function budgetForm(item) {
  modal(item ? '编辑预算包' : '新建预算包', `<div class="form-grid">${text('name','名称',item?.name,'text','required maxlength="40"')}
    ${text('amount','额度（元）',item ? yuan(item.amount) : '','number','required min="0.01" step="0.01"')}
    ${select('period','周期',mapOptions({month:'月度',year:'年度',custom:'自定义'}),item?.period || 'month')}${text('start_date','生效日期',item?.start_date || `${data.today.slice(0,7)}-01`,'date','required')}
    ${text('end_date','结束日期',item?.end_date || '','date')}
    ${select('category_ids','归集分类',categoryOptions('expense'),item?.category_ids || [],null,true)}${select('divisions','归集划分',divisionOptions(),item?.divisions || [],null,true)}
    ${select('account_ids','归集账户',accountOptions(),item?.account_ids || [],null,true)}
    <p class="notice wide">范围留空时统计该维度的全部记录。可使用 Ctrl 或 ⌘ 多选。</p>
    ${checkbox('carry','结转上期余额或超支',Boolean(item?.carry))}${checkbox('enabled','启用预算包',item ? Boolean(item.enabled) : true)}</div>`,
    values => catalogSave('budgets',item,values), {bind(form) {
      const f = form.elements;
      const update = () => { const custom = f.period.value === 'custom'; f.end_date.closest('label').hidden = !custom; f.end_date.required = custom; f.carry.disabled = custom; };
      f.period.addEventListener('change',update); update();
    }});
}

const catalogTabs = {accounts:'账户', categories:'分类', divisions:'划分', rules:'商户规则', backup:'备份与偏好'};

function catalogRows(records, kind, title, subtitle, editable = true) {
  return records.map(item => `<div class="info-row"><div><b class="wrap">${title(item)}</b><p class="muted small">${subtitle(item)}</p></div>
    <div class="row-actions">${kind === 'accounts' ? `<button class="secondary" data-action="reconcile" data-id="${item.id}">校准</button>` : ''}
    ${editable ? `<button class="secondary" data-action="catalog-edit" data-id="${esc(item.id)}">编辑</button>` : ''}</div></div>`).join('');
}

function renderCatalog() {
  let inner;
  if (catalogTab === 'accounts') {
    const total = data.accounts.reduce((sum,item) => sum + item.balance,0);
    inner = panel('账户余额',catalogRows(data.accounts,'accounts',item=>esc(item.name),item=>`${esc(item.type)} · 当前余额 ${money(item.balance)}`),
      `<span class="muted small">合计 ${money(total)}</span>${action('catalog-new','新增账户','primary')}`);
  } else if (catalogTab === 'categories') {
    inner = panel('两级分类',catalogRows(data.categories,'categories',item=>categoryLabel(item.id),
      item=>`${directions[item.direction]}${item.default_division ? ` · 默认建议 ${divisionBadge(item.default_division)}` : ''}${item.months ? ` · 使用 ${item.months} 个月` : ''}`,data.catalogEditable),
      data.catalogEditable ? action('catalog-new','新增分类','primary') : '');
  } else if (catalogTab === 'divisions') {
    inner = panel('划分',catalogRows(data.division_catalog,'divisions',item=>divisionBadge(item.id),item=>`排序 ${item.sort_order}`,data.catalogEditable),
      data.catalogEditable ? action('catalog-new','新增划分','primary') : '');
  } else if (catalogTab === 'rules') {
    inner = panel('商户匹配规则',catalogRows(data.rules,'rules',item=>esc(item.pattern),item=>`${item.mode === 'contains' ? '包含' : '正则'} · 优先级 ${item.priority}${item.category_id ? ` · ${categoryLabel(item.category_id)}` : ''}${item.division ? ` · ${divisionBadge(item.division)}` : ''}${item.months != null ? ` · ${item.months} 个月` : ''}`) || '<p class="muted small">暂无商户规则。</p>',
      `<div class="actions">${data.last_run ? action('undo-rules','撤销上次回放') : ''}${data.rules.length ? action('replay-rules','应用到历史交易') : ''}${action('catalog-new','新增规则','primary')}</div>`);
  } else {
    const snapshots = data.snapshots.map(day => `<div class="info-row"><span>${esc(day)}</span><button class="secondary" data-action="restore" data-id="${esc(day)}">恢复快照</button></div>`).join('');
    inner = `<div class="grid-two">${panel('备份与导出',`<div class="stack-sm"><p class="muted small">加密包包含完整 JSON 和各表 CSV，导出时单独设置口令。</p>${action('backup-encrypted','导出加密包','primary')}
    <p class="notice warn">明文 CSV 和 Excel 导出后将失去加密保护。</p><div class="row-actions">${action('backup-csv','导出 CSV')}${action('backup-xlsx','导出 Excel')}</div></div>`)}
    ${panel('账本偏好',`<div class="info-row"><div><b>长期采购提示阈值</b><p class="muted small">${money(data.settings.amortization_hint)}</p></div>${action('edit-settings','编辑')}</div>`)}
    ${panel('每日加密快照',snapshots || '<p class="muted small">暂无快照。</p>','<span class="muted small">最多保留 14 份</span>','wide')}</div>`;
  }
  content.innerHTML = heading('账本设置','维护账户、分类、划分、商户规则与备份。') + `<div class="subtabs">${segmented('tab',catalogTabs,catalogTab)}</div>${inner}`;
}

function catalogSave(kind, item, values) { return saveAndRefresh(`/catalog/${kind}${item ? `/${encodeURIComponent(item.id)}` : ''}`,item ? 'PUT' : 'POST',values); }

function catalogForm(item = null) {
  const kind = catalogTab;
  if (kind === 'accounts') {
    modal(item ? '编辑账户' : '新增账户', `<div class="form-grid">${text('name','名称',item?.name,'text','required maxlength="40"')}
      ${select('type','类型',simpleOptions(data.account_types),item?.type || '现金')}${text('opening','初始余额（元）',item ? yuan(item.opening) : '0','number','required step="0.01"')}</div>`, values => catalogSave(kind,item,values));
  } else if (kind === 'categories') {
    const direction = item?.direction || 'expense';
    modal(item ? '编辑分类' : '新增分类', `<div class="form-grid">${text('name','名称',item?.name,'text','required maxlength="40"')}
      ${select('direction','方向',mapOptions(item ? {[direction]:directions[direction]} : {expense:'支出',income:'收入'}),direction)}
      ${select('parent_id','所属大类',categoryOptions(direction,true).filter(option => option.value !== item?.id),item?.parent_id,'设为大类')}
      ${select('default_division','划分建议（可选）',divisionOptions(),item?.default_division || '','不设默认建议')}
      ${text('months','默认使用月数',item?.months || '0','number','min="0" max="1200" step="1"')}</div>${iconPicker(item?.icon)}`, values => catalogSave(kind,item,values),{bind(form){
        const f = form.elements;
        f.direction.addEventListener('change',() => {f.parent_id.innerHTML = options(categoryOptions(f.direction.value,true),'','设为大类'); f.months.closest('label').hidden = f.direction.value === 'income';});
        f.months.closest('label').hidden = direction === 'income';
      }});
  } else if (kind === 'divisions') {
    const nextOrder = Math.min(9999, Math.max(0, ...data.division_catalog.map(row => row.sort_order)) + 10);
    modal(item ? '编辑划分' : '新增划分', `<div class="form-grid">${text('name','名称',item?.name,'text','required maxlength="40"')}
      ${text('color','颜色',item?.color || '#2e7655','color')}
      ${text('sort_order','排序（数字越小越靠前）',item?.sort_order ?? nextOrder,'number','required min="0" max="9999" step="1"')}</div>`,
      values => catalogSave(kind,item,values));
  } else if (kind === 'rules') {
    modal(item ? '编辑商户规则' : '新增商户规则', `<div class="form-grid">${text('pattern','商户匹配条件',item?.pattern,'text','required maxlength="150"')}
      ${select('mode','匹配方式',mapOptions({contains:'包含',regex:'正则'}),item?.mode || 'contains')}
      ${select('category_id','目标分类',categoryOptions(),item?.category_id,'保持原分类')}${select('division','目标划分',divisionOptions(),item?.division,'保持原划分')}
      ${text('months','分摊月数（可选）',item?.months ?? '','number','min="0" max="1200" step="1"')}${text('priority','优先级',item?.priority || 0,'number','min="0" max="9999" step="1"')}</div>`, values => catalogSave(kind,item,values));
  }
}

function dateShift(input, view, step) {
  const date = new Date(`${input}T00:00:00Z`);
  if (view === 'month') { date.setUTCDate(1); date.setUTCMonth(date.getUTCMonth() + step); }
  else if (view === 'year') { date.setUTCMonth(0,1); date.setUTCFullYear(date.getUTCFullYear() + step); }
  else date.setUTCDate(date.getUTCDate() + (view === 'week' ? step * 7 : step));
  return date.toISOString().slice(0,10);
}

function reloadFiltered() { selected.clear(); pageNumber = 0; categoryDrill = ''; return load(); }

content.addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.target;
  try {
    if (form.id === 'filter-form') {
      Object.assign(filters, fields(form));
      await reloadFiltered();
    } else if (form.id === 'range-form') {
      const values = fields(form);
      if (values.start > values.end) throw new Error('结束日期须晚于或等于开始日期');
      Object.assign(filters, values, {anchor: values.end});
      await reloadFiltered();
    } else if (form.id === 'upload-form') {
      if (!(data.schema_version >= 4)) return;
      const values = fields(form);
      const file = values.file;
      delete values.file;
      $('button[type=submit]', form).disabled = true;
      try { await importPreview(file, values); } finally { $('button[type=submit]', form).disabled = false; }
    }
  } catch (error) { toast(error.message,true); }
});

content.addEventListener('change', event => {
  const input = event.target;
  if (input.name === 'balance_account') {
    balanceAccount = input.value;
    render();
    $('[name="balance_account"]', content)?.focus();
  } else if (input.id === 'select-page') {
    for (const row of $$('[data-select-id]', content)) {
      if (input.checked) selected.set(row.dataset.selectId, report.transactions.find(item => item.id === row.dataset.selectId));
      else selected.delete(row.dataset.selectId);
    }
    render();
  } else if (input.dataset.selectId) {
    if (input.checked) selected.set(input.dataset.selectId, report.transactions.find(item => item.id === input.dataset.selectId));
    else selected.delete(input.dataset.selectId);
    render();
    $(`[data-select-id="${input.dataset.selectId}"]`,content)?.focus();
  }
});

const actions = {
  'new-transaction': () => transactionForm(), 'new-virtual': () => transactionForm(null,true),
  'manage-divisions': () => { catalogTab = 'divisions'; switchPage('catalog'); },
  'new-budget': () => budgetForm(), 'edit-budget': id => budgetForm(data.budgets.find(item => item.id === id)),
  'all-budgets': () => switchPage('budgets'),
  'transaction-detail': id => transactionDetail(report.transactions.find(row => row.id === id)),
  batch: () => batchForm(), 'batch-division': () => batchForm('division'), merge: () => batchForm('merge'),
  'table-previous': () => {pageNumber--; return load();}, 'table-next': () => {pageNumber++; return load();},
  'previous-date': () => {filters.anchor = dateShift(filters.anchor,filters.view,-1); return reloadFiltered();},
  'next-date': () => {filters.anchor = dateShift(filters.anchor,filters.view,1); return reloadFiltered();},
  'clear-filters': () => {for (const key of Object.keys(fields($('#filter-form')))) delete filters[key]; return reloadFiltered();},
  'trend-stack': () => {trendStack = !trendStack; render();},
  'category-drill': id => {categoryDrill = id; render();},
  'last-year': () => {
    const f = $('#upload-form').elements, previous = new Date(`${data.today}T00:00:00Z`);
    const month = previous.getUTCMonth();
    previous.setUTCFullYear(previous.getUTCFullYear() - 1);
    if (previous.getUTCMonth() !== month) previous.setUTCDate(0);
    f.start.value = previous.toISOString().slice(0,10); f.end.value = data.today;
  },
  review: id => reviewPending(pending.pending.find(item => item.id === id)),
  'catalog-new': () => catalogForm(),
  'catalog-edit': id => catalogForm((catalogTab === 'divisions' ? data.division_catalog : data[catalogTab]).find(item => item.id === id)),
  reconcile: id => {
    const item = data.accounts.find(row => row.id === id);
    modal('校准账户余额', `<p class="notice">${esc(item.name)} · 当前余额 ${money(item.balance)}。差额将记为余额校准。</p><div class="form-grid">
      ${text('balance','实际余额（元）',yuan(item.balance),'number','required step="0.01"')}${text('occurred_at','校准时间',nowLocal(),'datetime-local','required step="1"')}</div>`, values => saveAndRefresh(`/accounts/${id}/reconcile`,'POST',values,'余额已校准'));
  },
  'replay-rules': () => confirmAction('按现有规则更新历史流水的分类、划分或分摊设置？', async () => {
    const result = await api('/rules/replay',{method:'POST',body:{}}); await refresh(); toast(`已更新 ${result.updated} 笔交易`);
  }),
  'undo-rules': () => confirmAction('撤销最近一次商户规则回放？', () => saveAndRefresh(`/rules/${data.last_run.id}/undo`,'POST',{},'已撤销回放')),
  'edit-settings': () => modal('长期采购提示阈值',text('amortization_hint','金额（元）',yuan(data.settings.amortization_hint),'number','required min="0" step="0.01"'),values=>saveAndRefresh('/settings','PUT',values)),
  'backup-encrypted': () => modal('导出加密备份',text('password','设置独立导出口令','','password','required minlength="8" maxlength="128" autocomplete="new-password"'),
    values => api('/backup/encrypted',{method:'POST',body:values,download:'Remi-backup.nmb'}),{submit:'下载加密包'}),
  'backup-csv': () => plainExport('csv'), 'backup-xlsx': () => plainExport('xlsx'),
  restore: id => modal('恢复加密快照', `<p class="notice warn">恢复 ${esc(id)} 的快照会覆盖当前账本。当前数据会先保存成 before-restore.nm。</p>
    ${text('password','账本口令','','password','required maxlength="128" autocomplete="current-password"')}`,async values => {
      await api('/backup/restore',{method:'POST',body:{...values,date:id,confirmed:true}}); showAuth('已恢复快照，请重新解锁。');
    },{submit:'恢复快照'}),
};

function plainExport(format) {
  modal('导出明文流水', '<p class="notice warn">下载的账单文件不再受加密保护。确定要继续吗？</p>',
    () => api('/backup/plain',{method:'POST',body:{format,confirmed:true},download:`Remi-transactions.${format}`}),{submit:'确认导出'});
}

content.addEventListener('click', async event => {
  const button = event.target.closest('button');
  if (!button) return;
  try {
    if (button.dataset.view) {
      if (button.dataset.view === 'custom' && !filters.start) [filters.start,filters.end]=report.range;
      filters.view = button.dataset.view;
      await reloadFiltered();
    } else if (button.dataset.mode) {
      filters.mode = button.dataset.mode;
      await reloadFiltered();
    } else if (button.dataset.tab) {
      catalogTab=button.dataset.tab; render();
    } else if (actions[button.dataset.action]) await actions[button.dataset.action](button.dataset.id || '');
  } catch (error) { toast(error.message, true); }
});

window.addEventListener('resize', () => { if (page === 'overview' && report && data) drawLines(content,report,balanceAccount); });

try {
  const status = await api('/status');
  configured = status.configured;
  idleMs = status.idle_seconds * 1000;
  showAuth();
} catch (error) { showAuth(error.message); $('#auth-submit').disabled = true; }
