import {esc, iconMark, money} from './app.js';
import {UNASSIGNED_DIVISION} from './catalog.js';

const colors = ['#2e7655','#78a875','#bc8e51','#69839c','#9d797e','#815f4f','#6d8f86','#899b55','#a7754c','#8575a2','#3f8793','#5e80aa'];
const line = ([label, value]) => `<li><span>${esc(label)}</span><b class="money">${money(value)}</b></li>`;
const pointLabel = point => point.label ?? point.month;
const axisLabel = point => pointLabel(point).length === 10 ? pointLabel(point).slice(5) : pointLabel(point);
const labelPositions = length => {
  const count = Math.min(length, 5);
  return Array.from({length:count}, (_, i) => count === 1 ? 0 : Math.round(i * (length - 1) / (count - 1)));
};

function bars(series, type, catalog, stacked) {
  const items = new Map(catalog.map((item, index) => [item.id, {...item, order:index, color:item.color || colors[index % colors.length]}]));
  const color = key => /^#[a-f\d]{6}$/i.test(items.get(key)?.color || '') ? items.get(key).color : colors[0];
  const order = key => items.get(key)?.order ?? items.size;
  if (!series.length) return '<p class="muted">当前区间没有数据。</p>';
  const values = series.map(item => stacked ? Object.entries(item[type]).filter(([,value]) => value !== 0)
    .sort(([left], [right]) => order(left) - order(right)) : [['', item.amount]]);
  const positive = Math.max(0, ...values.map(items => items.reduce((sum, [,v]) => sum + Math.max(0, v), 0)));
  const negative = Math.max(0, ...values.map(items => items.reduce((sum, [,v]) => sum - Math.min(0, v), 0)));
  const baseline = positive + negative ? positive / (positive + negative) * 100 : 100;
  const active = new Set(values.flatMap(entries => entries.map(([key]) => key)));
  const segments = (item, entries, above) => entries.filter(([, amount]) => above ? amount > 0 : amount < 0)
    .map(([key, amount]) => `<span style="height:${Math.abs(amount)/(above ? positive : negative)*100}%;background:${color(key)}" title="${esc(items.get(key)?.name || pointLabel(item))} ${money(amount)}"></span>`).join('');
  const bars = series.map((item,i) => `<div class="bar-column" title="${esc(pointLabel(item))} · ${money(item.amount)}"><div style="height:100%">
    <div class="bar-track" style="height:${baseline}%">${segments(item,values[i],true)}</div>
    <div class="bar-track" style="height:${100-baseline}%;flex-direction:column;border:0">${segments(item,values[i],false)}</div></div></div>`).join('');
  const ticks = labelPositions(series.length).map(index => `<span>${esc(axisLabel(series[index]))}</span>`).join('');
  const legend = catalog.filter(item => active.has(item.id)).map(item => `<span><i class="legend-color" style="--tone:${color(item.id)}"></i>${type === 'categories' ? iconMark(item.icon) : ''}${esc(item.name)}</span>`).join('');
  return `<div class="chart-bars" style="height:160px;gap:2px;grid-template-columns:repeat(${series.length},minmax(0,1fr))" role="img" aria-label="${esc(series.map(item=>`${pointLabel(item)} ${money(item.amount)}`).join('，'))}">${bars}</div>
    <div class="chart-note" style="display:flex;justify-content:space-between">${ticks}</div>${legend ? `<div class="chart-legend">${legend}</div>` : ''}`;
}

function categoryBreakdown(report, data, drill) {
  const catalog = Object.fromEntries(data.categories.map(item => [item.id,item]));
  const combined = new Map();
  for (const [id, amount] of Object.entries(report.category_totals)) {
    const cat = catalog[id];
    if (drill && cat?.id !== drill && cat?.parent_id !== drill) continue;
    const target = (drill ? cat?.id : cat?.parent_id || cat?.id) || '';
    combined.set(target, (combined.get(target) || 0) + amount);
  }
  const entries = [...combined].filter(([, amount])=>amount > 0).sort((a,b)=>b[1]-a[1]);
  if (!entries.length) return '<div class="empty"><p>当前区间没有可展示的净支出。</p></div>';
  const total = entries.reduce((sum,[,amount])=>sum+amount,0);
  let running = 0;
  const segments = entries.map(([, amount],index) => {
    const start = running; running += amount/total*100;
    return `${colors[index%colors.length]} ${start}% ${running}%`;
  });
  const rows = entries.map(([id,amount],index) => {
    const name = catalog[id]?.name || '未分类';
    const label = `<span class="catalog-label"><i class="legend-color" style="--tone:${colors[index%colors.length]}"></i>${iconMark(catalog[id]?.icon)}${esc(name)}</span><b class="money">${money(amount)}</b>`;
    return !drill && data.categories.some(row=>row.parent_id===id) ? `<button class="text-button" data-action="category-drill" data-id="${esc(id)}">${label}</button>` : `<div class="info-row small">${label}</div>`;
  }).join('');
  return `<div class="donut-layout"><div class="donut" style="background:conic-gradient(${segments.join(',')})" role="img" aria-label="分类支出占比"><b class="money" title="${money(total)}">${money(total)}</b></div><div class="breakdown">${rows}</div></div>`;
}

export function charts({report,data,categoryDrill,trendStack,budgetCard,panel,balanceAccount}) {
  const roots = data.categories.filter(row => !row.parent_id);
  const divisions = [...data.division_catalog, {id:UNASSIGNED_DIVISION,name:'未划分',color:'#829087'}];
  const delta = (value, baseline) => baseline > 0 ? `${((value / baseline - 1) * 100).toFixed(1)}%` : '—';
  const merchants = report.merchants.map(line).join('');
  const toggle = `<button class="secondary" data-action="trend-stack" aria-pressed="${trendStack}">${trendStack?'分类堆叠':'合计趋势'}</button>`;
  const drill = categoryDrill ? `<button class="secondary" data-action="category-drill">全部分类</button>` : '';
  const current = data.categories.find(item => item.id === categoryDrill);
  const scope = data.accounts.find(item => item.id === balanceAccount)?.name ?? '全部账户总余额';
  const grain = {day:'按日', month:'按月', year:'按年'}[report.trend_grain] ?? '按月';
  const budgets = report.budgets.map(item => `${budgetCard(item)}<button class="secondary" data-action="edit-budget" data-id="${esc(item.id)}">编辑</button>`).join('');
  const management = '<div class="actions"><button class="secondary" data-action="all-budgets">全部预算</button><button class="primary" data-action="new-budget">新建预算包</button></div>';
  return `<div class="chart-grid" style="align-items:start"><div class="stack">
    ${panel('净支出趋势',`<p class="muted small">${grain}</p>${bars(report.series,'categories',roots,trendStack)}`,toggle)}
    ${panel(current ? `${iconMark(current.icon)} ${esc(current.name)} · 子类` : '分类占比',categoryBreakdown(report,data,categoryDrill),drill)}
    ${panel('划分结构',bars(report.series,'divisions',divisions,true))}
    ${panel('账户余额走势',`<p class="muted small">${esc(scope)} · ${grain}</p><canvas class="line-chart" data-chart="balance" aria-label="区间内余额走势"></canvas>`)}
    ${panel('累计净支出',`<canvas class="line-chart" data-chart="cumulative" aria-label="区间内累计净支出走势"></canvas><p class="chart-note">日均 ${money(report.daily_average)} · 环比 ${delta(report.expense,report.prior_period)} · 同比 ${delta(report.expense,report.prior_year)}</p>`)}
    ${panel('商户排行',merchants ? `<ol class="ranking">${merchants}</ol>` : '<p class="muted small">当前区间没有商户支出。</p>')}
    </div>${panel('预算管理',budgets ? `<div class="stack-sm">${budgets}</div>` : '<div class="empty"><p>当前没有预算进度。</p></div>', management)}</div>`;
}

function plot(canvas, labels, series, labelIndices) {
  if (!canvas || !labels.length) return;
  const width = Math.max(200,canvas.clientWidth), height = canvas.clientHeight || 168;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const context = canvas.getContext('2d');
  if (!context) return;
  context.scale(ratio,ratio);
  const styles = getComputedStyle(canvas);
  const values = series.flatMap(s=>s.values);
  const bottom = Math.min(0,...values), top = Math.max(1,...values);
  const unit = value => `${Math.round(value/100).toLocaleString('zh-CN')}`;
  const pad = Math.max(33,Math.max(unit(bottom).length,unit(top).length)*6+8);
  const range = top - bottom, innerHeight = height - 31, innerWidth = width-pad-13;
  const x = i => pad + (labels.length === 1 ? innerWidth/2 : i/(labels.length-1)*innerWidth);
  const y = value => 9 + (top-value)/range*innerHeight;
  context.font = '11px sans-serif';
  context.textAlign = 'right';
  context.fillStyle = styles.getPropertyValue('--muted');
  context.strokeStyle = styles.getPropertyValue('--subtle');
  for (let index = 0;index<=3;index++) {
    const value = bottom+range/3*index;
    context.beginPath(); context.moveTo(pad,y(value)); context.lineTo(width-8,y(value)); context.stroke();
    context.fillText(unit(value),pad-4,y(value)+4);
  }
  context.textAlign = 'center';
  for (const index of labelIndices) context.fillText(labels[index],x(index),height-4);
  series.forEach((item,index)=>{
    context.strokeStyle = context.fillStyle = colors[index%colors.length];
    context.lineWidth = 2;
    context.beginPath();
    item.values.forEach((value,i)=> {if (i) context.lineTo(x(i),y(value)); else context.moveTo(x(i),y(value));});
    context.stroke();
    if (item.values.length <= 12) item.values.forEach((value,i)=>{context.beginPath();context.arc(x(i),y(value),2.5,0,Math.PI*2);context.fill();});
  });
}

export function drawLines(root, report, data, filters) {
  const labels = report.series.map(item=>`${item.month.slice(5)}月`);
  const accounts = data.accounts.filter(item=>!filters.account_id || filters.account_id === item.id);
  const balances = accounts.map(account=>({values:report.series.map(item=>item.balances[account.id] || 0)}));
  plot(root.querySelector('[data-chart=balance]'),labels,balances,[0,2,4,6,8,11]);
  const heat = report.heat;
  let accrued = report.expense - heat.reduce((sum,item)=>sum+item.amount,0);
  const values = heat.map(item=>{accrued+=item.amount;return accrued;});
  const indices = [...new Set([0,Math.floor((heat.length-1)/2),heat.length-1])];
  plot(root.querySelector('[data-chart=cumulative]'),heat.map(item=>item.date.slice(5)),[{values}],indices);
}
