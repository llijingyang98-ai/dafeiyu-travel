import {readPreferences,writePreferences} from '/preferences.mjs';
import {cities,citySummary,resolveCity,railQueryUrl} from '/cities.mjs';
import { normalizeWeights, scoreRoute, totalCents, duration, clock, chinaDate, rankRoutes } from '/domain.mjs';
const $ = id => document.getElementById(id), keys = ['price', 'time', 'comfort'];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const total = r => totalCents(r) / 100;
const timestamp = t => new Date(t).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
let query = { from: '海口', to: '广州', date: chinaDate(), budget: 1500, mode: 'real' };
let qunarReferences = [];
let flightQuotes = [], sources = [], platformHint = '', expandedFlights = false;
let routes = [], watch = [], orders = [], pending = null, token = '', toastTimer, sequence = 0, sourceExpiresAt = null, sourceFetchedAt = null, activeSearch = null, sourceWarnings = [];
const real = () => query.mode === 'real';
const values = () => keys.map(k => Number($(k).value));
const candidates = () => rankRoutes(routes, query, { weights: values(), types: ['flight', 'train'].filter(t => $(t).checked), availableFirst:real()&&$('availableFirst').checked, onlyAvailable:real()&&$('onlyAvailable').checked });
function toast(text) { $('toast').textContent = text; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').textContent = '', 5000); }
function view(id) { document.querySelectorAll('.view').forEach(v => v.hidden = v.id !== id); document.querySelectorAll('nav button').forEach(b => b.classList.toggle('active', b.dataset.view === id)); renderLists(); }
function officialUrl(){return railQueryUrl(query.from,query.to,query.date)}
function availability(r) { return r.availability === 'available' ? '有票 · ' + r.remaining : r.availability === 'unavailable' ? '无票 / 候补请到官网核对' : '余票待核实'; }

function render() {
  normalizeWeights(values()).forEach((w, i) => $(keys[i] + 'Val').textContent = Math.round(w * 100) + '%');
  const list = candidates(), live = real();
  $('preferenceTitle').textContent=live?'铁路偏好排序':'按你的偏好排序';$('preferenceHelp').textContent=live?'铁路按权重更新，机票单独比较':'拖动权重，推荐即时更新';
  $('sortLabel').textContent=real()&&$('availableFirst').checked?'有票优先 · 综合得分 ↓':'按综合得分排序 ↓';
  $('resultsTitle').textContent = live ? '列车站到站方案' : '演示门到门方案';
  $('resultCount').textContent = '· ' + list.length + ' 个席别';
  $('dataNotice').textContent = live ? '真实查询：铁路为站到站席别参考价；机票税费、行李与退改条件待核实。两端接驳未接入，暂不混算全程总价。' : '独立演示：所有车次、票价、接驳和订单均为虚构，不可用于实际出行。';
  $('scopeNote').textContent = live ? '仅比较站到站票价与耗时；不含接驳、候车和安检。舒适度为规则估计，不是官方评分。' : '演示总价包含接驳，演示总时间包含候车与缓冲。';
  updateCityHint(); $('flight').disabled = false; $('flightLabel').textContent=live?'机票（飞猪参考价）':'包含飞机';
  $('timelineTitle').textContent = live ? '当前首选 · 站到站' : '当前首选 · 门到门';
  $('watchHelp').textContent = live ? '保存车次与席别，手动更新；60秒缓存，无后台轮询。' : '独立演示监测，不关联真实票价。';
  $('addWatch').disabled = live && !list.length;
  $('results').innerHTML = list.length ? list.map((r, i) => {
    const end = clock(r.dep, r.minutes);
    const details = live ? `<span>${esc(availability(r))}</span><span>舒适估计 ${r.comfort}/100</span><span>仅列车段</span>` : `<span>${esc(r.seat)}</span><span>舒适 ${r.comfort}/100</span><span>${esc(r.transfer)}</span>`;
    const actions = live ? `<button class="secondary" data-watch="${esc(r.id)}">监测此席别</button><a class="primary official" href="${esc(officialUrl())}" target="_blank" rel="noopener noreferrer">到12306核对 ↗</a>` : `<button class="secondary" data-detail="${esc(r.id)}">查看接驳</button><button class="primary" data-book="${esc(r.id)}">模拟购买 ↗</button>`;
    return `<article class="route ${i === 0 ? 'best' : ''}"><div class="route-top"><h3>${esc(r.name)}</h3><span class="score"><b>${scoreRoute(r, values()).toFixed(1)}</b>分</span></div>
    <div style="margin-top:7px"><span class="tag">${live ? '真实铁路数据' : '虚构演示数据'}${i === 0 ? (live&&r.availability!=='available'?' · 偏好排序第一，余票待核对':' · 当前偏好首选') : ''}</span></div>
    <div class="times"><div><div class="time">${esc(r.dep)}</div><div class="station">${esc(live ? r.stationA : query.from + ' · 出发地点')}</div></div>
    <div class="journey"><span>${duration(r.minutes)}</span><div class="rail"></div><span class="muted">${esc(r.stationA)} → ${esc(r.stationB)}</span></div>
    <div style="text-align:right"><div class="time">${esc(live ? r.arrivalTime : end.text)}<sup style="font-size:11px">${end.day ? ' +' + end.day + '天' : ''}</sup></div><div class="station">${esc(live ? r.stationB : query.to + ' · 最终地点')}</div></div></div>
    <div class="details">${details}</div><div class="route-bottom"><div><div class="price"><small>¥</small>${total(r)}</div><div class="small muted">${live ? '席别参考价 · 接驳费用未知' : '含接驳 ¥' + r.access + ' · 税费 ¥' + r.fee}</div></div><div class="actions">${actions}</div></div>
    <div class="reason">价格分 ${Math.max(0, 100 - total(r) / 20).toFixed(0)} · 时间分 ${Math.max(0, 100 - r.minutes / 15).toFixed(0)} · 舒适${live ? '估计' : '分'} ${r.comfort}</div>
    ${live ? `<div class="small muted">采集 ${esc(timestamp(r.fetchedAt))} · ${esc(r.priceNote)}</div>${qunarForRoute(r)}` : ''}</article>`;
  }).join('') : '<div class="empty">暂无可展示方案。<p class="muted small">请检查预算、交通筛选和日期。演示仅保留海口与广州/上海的样例；真实模式可查全国目录。来源失败不会补入模拟数据。</p></div>';
  timeline(list[0]); renderTrend(list[0]); renderFlights(); renderPlatforms(); renderQunar();
}
function timeline(r) {
  if (!r) { $('timeline').innerHTML = '<p class="muted small">暂无方案。</p>'; return; }
  if (real()) { $('timeline').innerHTML = `<div class="steps"><div class="step"><strong>${esc(r.dep)}　${esc(r.stationA)}</strong><span>${esc(r.code)} · ${esc(r.seat)}</span></div><div class="step"><strong>${esc(r.arrivalTime)}　${esc(r.stationB)}</strong><span>站到站 ${duration(r.minutes)}</span></div></div><p class="small muted">出发地到车站、安检候车、到达后接驳未计算，请自行预留时间。</p>`; return; }
  const steps = [[0, '出发地点', '接驳 ' + r.first + ' 分钟'], [r.first, r.stationA, '候车缓冲 ' + r.buffer + ' 分钟'], [r.first + r.buffer, r.code, '主交通 ' + duration(r.main)], [r.first + r.buffer + r.main, r.stationB, '到达接驳 ' + r.last + ' 分钟'], [r.minutes, '最终地点', '全程 ' + duration(r.minutes)]];
  $('timeline').innerHTML = '<div class="steps">' + steps.map(([m, a, b]) => { const t = clock(r.dep, m); return `<div class="step"><strong>${t.text}${t.day ? ' +' + t.day + '天' : ''}　${esc(a)}</strong><span>${esc(b)}</span></div>`; }).join('') + '</div>';
}
function renderTrend(route) {
  $('trendLabel').textContent = real() ? '铁路来源与历史' : '演示机票 · 近7日价格';
  $('trendTitle').textContent = query.from + ' → ' + query.to;
  $('trendPriceLabel').textContent = real() ? '首选席别参考价' : '演示机票票面价'; $('trendLabels').hidden = real();
  if (real()) {
    const history = watch.find(w => w.simulated === false && w.routeId === route?.id && w.date === query.date)?.history || [];
    $('trend').style.cssText = history.length >= 2 ? '' : 'height:auto;display:block;border:0';
    $('trend').innerHTML = history.length >= 2 ? history.map(v => `<div class="bar" style="height:${v.fareCents / Math.max(...history.map(h => h.fareCents)) * 100}%" title="¥${v.fareCents / 100}"></div>`).join('') : '<p class="small muted">来源：12306网页查询，经 UniScraper 采集并单独核验票价。<br>真实记录不足两次，不绘制价格趋势。</p>';
    $('trendPrice').textContent = route ? '¥' + route.fare : '暂无';
  } else {
    const base = [query.from, query.to].includes('上海') ? 720 : 460, data = [base + 180, base + 100, base + 150, base + 60, base + 90, base + 30, base];
    $('trend').style.cssText = ''; $('trend').innerHTML = data.map(v => `<div class="bar" style="height:${v / Math.max(...data) * 100}%"></div>`).join(''); $('trendPrice').textContent = '¥' + base;
  }
}
function statusText(s) { return { awaiting_confirmation: '待确认', simulated_issued: '模拟出票完成', failed: '模拟出票失败', cancelled: '已取消' }[s] || '未知状态'; }
function renderLists() {
  $('watchCount').textContent = watch.length;
  $('watchList').innerHTML = watch.length ? watch.map(w => {
    const live = w.simulated === false, stale = live && Date.now() - w.lastCheckedAt >= 60000;
    const state = w.date < chinaDate() ? '已过期' : w.error ? '更新失败 · 历史记录' : live ? stale ? '快照过期，请更新' : w.triggered ? '有票且达到目标价' : '已采集快照' : w.current <= w.target ? '已达到目标价（模拟）' : '模拟监测中';
    return `<div class="panel" style="margin-top:15px"><div class="results-head"><h2>${esc(w.from)} → ${esc(w.to)}</h2><span class="tag">${esc(state)}</span></div><div class="muted small">${esc(w.date)} · ${live ? (w.kind==='flight'?'真实机票 · '+esc(w.source)+' · '+esc(w.transportNo):'真实铁路 · '+esc(w.trainCode)) + ' · ' + esc(w.seat) : '虚构机票演示'}</div><div class="stat"><span>${live ? '上次采集' : '模拟价格'} ¥${w.current} / 目标 ¥${w.target}</span><button class="secondary" data-remove="${esc(w.id)}">移除监测</button></div>${live ? `<button class="secondary" data-refresh="${esc(w.id)}" data-kind="${w.kind==='flight'?'flights':'rail'}" style="margin-top:12px">更新此路线</button><p class="small muted">余票 ${esc(w.remaining)} · 采集 ${esc(timestamp(w.lastCheckedAt))} · 历史 ${w.history.length} 次 · 触发 ${w.notifications} 次</p>${w.error ? '<p class="notice">' + esc(w.error) + '</p>' : ''}` : ''}</div>`;
  }).join('') : '<div class="empty">还没有监测行程。<p class="muted">选择列车席别，设置目标价后添加监测。</p></div>';
  $('orderList').innerHTML = orders.length ? orders.map(o => `<div class="panel" style="margin-top:15px"><div class="results-head"><h2>${esc(o.from)} → ${esc(o.to)}</h2><span class="tag">${statusText(o.status)}</span></div><p>${esc(o.date)}　${esc(o.route.name)}　${esc(o.route.code)}</p><p class="muted small">演示订单 DEMO-${esc(o.id.slice(0, 8))} · 全程 ${duration(o.route.minutes)}</p><div class="price"><small>¥</small>${total(o.route)}</div><p class="small muted">无真实票证，无扣款，接驳未预约。</p>${o.status === 'awaiting_confirmation' ? `<button class="secondary" data-cancel="${esc(o.id)}">取消待确认订单</button>` : ''}</div>`).join('') : '<div class="empty">还没有模拟订单。真实查询不会生成购票订单。</div>';
}
async function api(path, body, method, signal) {
  const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 50000);
  const abort=()=>controller.abort();if(signal?.aborted)abort();else signal?.addEventListener('abort',abort,{once:true});
  try {
    const response = await fetch(path, { method: method || (body === undefined ? 'GET' : 'POST'), headers: { 'Content-Type': 'application/json', 'X-Local-Token': token }, body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal });
    const value = await response.json(); if (!response.ok) throw new Error(value.error || '本地服务请求失败'); return value;
  } catch (e) {
    if(signal?.aborted)throw new Error('已停止等待');
    if (e.name === 'AbortError') throw new Error('查询超时，未使用模拟数据替代；订单操作结果请查看我的行程');
    if (e instanceof TypeError) throw new Error('无法连接本地服务，请检查启动窗口'); throw e;
  } finally { clearTimeout(timer); signal?.removeEventListener('abort',abort); }
}
async function refreshState() { const state = await api('/api/state'); watch = state.watches; orders = state.orders.map(o => ({ ...o, ...o.query })); renderLists(); }
async function search(selection) {
  activeSearch?.abort();const controller=new AbortController();activeSearch=controller;
  const number = ++sequence; query = selection; routes = []; flightQuotes=[]; qunarReferences=[]; sources=[]; platformHint=''; expandedFlights=false; sourceExpiresAt = null; sourceWarnings=[];renderWarnings();setSearchPending(true);render();
  $('connection').textContent = real() ? '正在分别查询铁路与飞猪；部分来源失败不会阻塞其他结果，请稍候…' : '正在加载独立演示数据…';
  try {
    const result = await api('/api/search', selection,undefined,controller.signal); if (number !== sequence) return;
    query = { ...result.query, mode: selection.mode }; routes = result.routes; flightQuotes=result.flightQuotes||[]; qunarReferences=result.qunarReferences||[]; sources=result.sources||[]; platformHint=result.platformHint||''; sourceExpiresAt = result.expiresAt || null; sourceFetchedAt = result.fetchedAt; sourceWarnings=result.warnings||[]; renderWarnings(result.allFailed);persistPreferences();render();
    $('connection').textContent = real() ? `${result.allFailed?'真实来源暂不可用':result.cached?'60秒缓存快照':'真实来源已返回'} · ${result.trainCount||0} 趟铁路 / ${flightQuotes.length} 条机票参考报价 / ${qunarReferences.length} 条去哪儿铁路快照${sourceWarnings.length?' · 来源说明 '+sourceWarnings.length+' 项':''}` : '独立演示模式，所有票价与订单均为虚构';
  } catch (e) { if (number !== sequence) return; routes = []; render(); $('connection').textContent = '查询失败：' + e.message; toast(e.message); } finally {if(number===sequence){activeSearch=null;setSearchPending(false);}}
}
async function addRealWatch(route) {
  if (!route) { toast('请先查询真实列车方案'); return; }
  try { await api('/api/rail/watches', { ...query, routeId: route.id, target: $('target').valueAsNumber }); await refreshState(); renderTrend(candidates()[0]); toast('已保存真实车次与席别监测；不会后台轮询'); } catch (e) { toast(e.message); }
}
async function book(route, button) {
  if (real() || $('booking').open || button.disabled) return;
  const selection = { ...query }, before=sequence; button.disabled = true;
  try {
    const quote = await api('/api/quotes', { ...selection, routeId: route.id });if(before!==sequence||query.mode!==selection.mode)return; route = quote.route;
    pending = { ...quote.query, route, quote, idempotencyKey: crypto.randomUUID() };
    $('bookingBody').innerHTML = `<p class="notice">独立演示报价，10分钟内有效，不会真实支付。</p><h3>${esc(pending.from)} → ${esc(pending.to)}</h3><p>${esc(pending.date)} · ${esc(route.name)}</p><div class="modalrow"><span>演示票面价</span><b>¥${route.fare}</b></div><div class="modalrow"><span>演示税费</span><b>¥${route.fee}</b></div><div class="modalrow"><span>演示接驳预算</span><b>¥${route.access}</b></div><div class="divider"></div><div class="modalrow"><span>总预算</span><b>¥${total(route)}</b></div>`; $('booking').showModal();
  } catch (e) { toast(e.message); } finally { button.disabled = false; }
}
async function submitBooking(action) {
  if (!pending || $('pay').disabled) return; $('pay').disabled = true; $('failBooking').disabled = true;
  try { const order = await api('/api/orders', { quoteId: pending.quote.id, idempotencyKey: pending.idempotencyKey }); await api('/api/orders/' + order.id + '/' + action, {}); pending = null; $('booking').close(); await refreshState(); view('orders'); toast(action === 'confirm' ? '模拟出票完成，没有真实扣款' : '已记录模拟出票失败，没有真实扣款'); }
  catch (e) { toast(e.message); try { await refreshState(); } catch {} }
  finally { $('pay').disabled = false; $('failBooking').disabled = false; }
}

document.querySelectorAll('nav button').forEach(b => b.onclick = async () => { try { await refreshState(); } catch (e) { toast(e.message); } view(b.dataset.view); });
keys.forEach(k => $(k).oninput = ()=>{persistPreferences();render();}); ['flight', 'train','availableFirst','onlyAvailable'].forEach(k => $(k).onchange = ()=>{persistPreferences();render();});
document.querySelectorAll('[data-preset]').forEach(b => b.onclick = () => { b.dataset.preset.split(',').forEach((v, i) => $(keys[i]).value = v);persistPreferences(); render(); });
$('swap').onclick = () => { const v = $('from').value; $('from').value = $('to').value; $('to').value = v; updateCityHint(); };
$('search').onsubmit = async e => {e.preventDefault();if(!normalizeCityInputs())return;await search({from:$('from').value,to:$('to').value,date:$('date').value,budget:$('budget').valueAsNumber,mode:$('mode').value,types:['train','flight'].filter(t=>$(t).checked)});};
$('mode').onchange = () => {stopSearch(false);query.mode=$('mode').value;$('flight').checked=true;routes=[];flightQuotes=[];qunarReferences=[];platformHint='';sources=[];sourceWarnings=[];sourceExpiresAt=null;pending=null;$('booking').close();$('connection').textContent='模式已切换，请点击查找出行方案。';renderWarnings();persistPreferences();render();};
$('cancelSearch').onclick=()=>stopSearch(true);

$('results').onclick = async e => { const b = e.target.closest('button'); if (!b) return; const r = candidates().find(r => r.id === (b.dataset.book || b.dataset.detail || b.dataset.watch)); if (!r) return; if (b.dataset.watch) { await addRealWatch(r); return; } if (b.dataset.detail) { timeline(r); toast('已更新接驳时间线'); return; } await book(r, b); };
$('addWatch').onclick = async () => { if (real()) { await addRealWatch(candidates()[0]); return; } try { await api('/api/watches', { ...query, target: $('target').valueAsNumber }); await refreshState(); toast('已保存独立演示监测'); } catch (e) { toast(e.message); } };
$('tick').onclick = async () => { $('tick').disabled = true; try { await api('/api/rail/watches/refresh', {}); await refreshState(); toast('已读取真实监测，一分钟内可能复用缓存'); } catch (e) { try { await refreshState(); } catch {} toast(e.message); } finally { $('tick').disabled = false; } };
$('demoTick').onclick = async () => { try { await api('/api/watches/tick', {}); await refreshState(); toast('仅更新演示价格，真实监测未改变'); } catch (e) { toast(e.message); } };
$('watchList').onclick = async e => { const update = e.target.closest('[data-refresh]'); if(update){update.disabled=true;try{await api('/api/'+update.dataset.kind+'/watches/'+update.dataset.refresh+'/refresh',{});await refreshState();toast('已读取对应路线；短时可能复用缓存')}catch(error){try{await refreshState()}catch{}toast(error.message)}finally{update.disabled=false}return;} const b = e.target.closest('[data-remove]'); if (b) try { await api('/api/watches/' + b.dataset.remove, undefined, 'DELETE'); await refreshState(); } catch (e) { toast(e.message); } };
$('orderList').onclick = async e => { const b = e.target.closest('[data-cancel]'); if (b) try { await api('/api/orders/' + b.dataset.cancel + '/cancel', {}); await refreshState(); } catch (e) { toast(e.message); } };
$('closeModal').onclick = () => $('booking').close(); $('pay').onclick = () => submitBooking('confirm'); $('failBooking').onclick = () => submitBooking('fail');
function qunarForRoute(route){
  const refs=qunarReferences.filter(r=>r.trainNo===route.code&&r.stationA===route.stationA&&r.stationB===route.stationB&&r.seat===route.seat&&r.departAt===query.date+' '+route.dep&&r.arriveAt.slice(11,16)===route.arrivalTime);
  return refs.map(r=>`<div class="platform-reference">去哪儿网页快照参考 <b>¥${r.fareCents/100}</b> · ${esc(r.remaining)}<br>页面更新 ${esc(timestamp(r.sourceUpdatedAt))} · 服务费等条件未核验 <a href="${esc(r.sourceUrl)}" target="_blank" rel="noopener noreferrer">到去哪儿核对 ↗</a></div>`).join('');
}
function renderQunar(){
  $('qunarSection').hidden=!real()||!$('train').checked||!qunarReferences.length;
  $('qunarSummary').textContent='查看去哪儿铁路快照 · '+qunarReferences.length+' 个席别参考';
  $('qunarResults').innerHTML='<table><thead><tr><th>车次 / 席别</th><th>实际发到站</th><th>页面参考价</th><th>来源页面更新时间</th></tr></thead><tbody>'+qunarReferences.map(r=>`<tr><td>${esc(r.trainNo)} · ${esc(r.seat)}</td><td>${esc(r.stationA)} → ${esc(r.stationB)}</td><td>¥${r.fareCents/100}</td><td>${esc(timestamp(r.sourceUpdatedAt))}</td></tr>`).join('')+'</tbody></table>';
}
function renderFlights(){
  const visible=real()&&$('flight').checked;
  $('flightSection').hidden=!visible;
  const eligible=flightQuotes.filter(q=>q.offers.some(o=>o.fareCents<=query.budget*100)&&(!$('onlyAvailable').checked||q.availability==='available'));
  $('flightCount').textContent='· '+eligible.length+' 条（有限体验结果）';
  $('flightResults').innerHTML=eligible.length?(expandedFlights?eligible:eligible.slice(0,4)).map(q=>{
    const offers=q.offers.map(o=>`<div class="stat"><span>${esc(o.source)} · 页面参考价 <b>¥${o.fareCents/100}</b></span><a class="primary official" href="${esc(o.bookingUrl)}" target="_blank" rel="noopener noreferrer">到${esc(o.source)}核对 ↗</a></div>`).join('');
    return `<article class="route flight-quote"><div class="route-top"><h3>${esc(q.airline)} ${esc(q.flightNo)}</h3><span class="tag">真实机票 · ${esc(q.cabin)}</span></div><div class="times"><div><div class="time">${esc(q.dep)}</div><div class="station">${esc(q.stationA)} ${esc(q.terminalA)}</div></div><div class="journey"><span>${duration(q.minutes)}</span><div class="rail"></div><span class="muted">${q.stopCount?'经停 '+q.stopCount+'次':'直达'}</span></div><div style="text-align:right"><div class="time">${esc(q.arrivalTime)}<sup style="font-size:11px">${q.arrivalDay?' +'+q.arrivalDay+'天':''}</sup></div><div class="station">${esc(q.stationB)} ${esc(q.terminalB)}</div></div></div>${offers}<p class="quote-conditions">税费未知 · 行李额未知 · 退改规则未知 · 不属于已核实的含税总价</p><div class="stat"><span class="small muted">获取 ${esc(timestamp(q.fetchedAt))}</span>${q.supportsWatch===false?'网页报价，手动重新查询':`<button class="secondary" data-flight-watch="${esc(q.id)}">监测参考票价</button>`}</div></article>`;
  }).join('')+(eligible.length>4?`<button class="secondary" id="expandFlights">${expandedFlights?'收起航班':'显示全部 '+eligible.length+' 条航班'}</button>`:''):'<div class="panel small muted">当前没有预算内、行程一致的机票参考报价；请在来源平台查看本次状态。不会用演示数据补齐。</div>';
  $('platformHint').textContent=real()?platformHint.replace(/\[([^\]]+)\]\([^)]+\)/g,'$1').replace(/\*/g,''):'';
}
function renderPlatforms(){
  $('platformList').innerHTML=sources.length?sources.map(s=>`<article class="panel"><div class="results-head"><h2>${esc(s.name)}</h2><span class="tag">${esc(s.label)}</span></div><p class="source-status">${esc(s.detail)}${s.fetchedAt?'<br>本次获取 '+esc(timestamp(s.fetchedAt))+' · '+s.count+' 条记录':''}${s.sourceUpdatedAt?'<br>来源页面更新 '+esc(timestamp(s.sourceUpdatedAt)):''}</p><a class="primary official" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${s.state==='live'?'打开平台':'打开平台核对'}</a></article>`).join(''):'<div class="panel">请先完成一次多平台实查，查看各来源状态。</div>';
}
$('flightResults').onclick=async e=>{
  if(e.target.closest('#expandFlights')){expandedFlights=!expandedFlights;renderFlights();return;}
  const b=e.target.closest('[data-flight-watch]');if(!b)return;b.disabled=true;
  try{await api('/api/flights/watches',{...query,quoteId:b.dataset.flightWatch,target:$('target').valueAsNumber});await refreshState();toast('已保存飞猪页面参考价监测；税费仍未知')}catch(error){toast(error.message)}finally{b.disabled=false}
};
function updateCityHint(){
  const a=resolveCity($('from').value),b=resolveCity($('to').value);
  const cityText=c=>c?c.name+'：'+(c.railCode?(c.railScope==='station'?'铁路参考站 '+c.railName+'（仅本站）':'铁路城市站码已登记'):'铁路站码待补')+' / '+(c.cityCode?'机场代码有参考记录':'机场代码待补，可尝试机票'):'请从列表选择明确城市';
  $('cityHint').textContent='全国目录 '+citySummary.count+' 个城市/交通地点 · '+citySummary.stationCount+' 个站点记录。'+cityText(a)+'；'+cityText(b)+'。目录不代表每条路线都有直达车次或航班。';
}
function normalizeCityInputs(){
  for(const id of ['from','to']){const city=resolveCity($(id).value);if(!city){toast('城市名称或缩写不明确，请从建议列表选完整城市');$(id).focus();return false;}$(id).value=city.name;}
  updateCityHint();return true;
}
const cityOptions=document.createDocumentFragment();
for(const c of cities){const o=document.createElement('option');o.value=c.name;o.label=[c.province,c.pinyin,c.initials,c.cityCode].filter(Boolean).join(' · ');cityOptions.append(o);}
$('cityList').append(cityOptions);
for(const id of ['from','to']){
  $(id).addEventListener('input',updateCityHint);
  $(id).addEventListener('blur',()=>{const c=resolveCity($(id).value);if(c)$(id).value=c.name;updateCityHint();});
}
function setSearchPending(busy){$('search').setAttribute('aria-busy',String(busy));$('search').querySelector('[type=submit]').disabled=busy;$('search').querySelector('[type=submit]').textContent=busy?'正在查询…':'查找出行方案 ↗';$('cancelSearch').hidden=!busy;}
function stopSearch(showMessage){sequence++;activeSearch?.abort();activeSearch=null;setSearchPending(false);if(showMessage)$('connection').textContent='已停止等待；已经发出的来源查询可能继续完成并进入短时缓存。';}
function renderWarnings(open=false){$('sourceWarnings').hidden=!sourceWarnings.length;$('sourceWarnings').open=Boolean(open);$('warningSummary').textContent='来源说明与限制 · '+sourceWarnings.length+' 项';$('warningList').innerHTML=sourceWarnings.map(w=>'<li>'+esc(w)+'</li>').join('');}
function persistPreferences(){writePreferences({from:$('from').value,to:$('to').value,date:$('date').value,budget:$('budget').valueAsNumber,mode:$('mode').value,weights:values(),types:['train','flight'].filter(t=>$(t).checked),availableFirst:$('availableFirst').checked,onlyAvailable:$('onlyAvailable').checked});}
async function boot(){try{const info=await api('/api/bootstrap');token=info.token;$('date').min=chinaDate();const saved=readPreferences(info.defaultDate);if(saved){$('from').value=saved.from;$('to').value=saved.to;$('date').value=saved.date;$('budget').value=saved.budget;$('mode').value=saved.mode;keys.forEach((k,i)=>$(k).value=saved.weights[i]);['train','flight'].forEach(k=>$(k).checked=saved.types.includes(k));$('availableFirst').checked=saved.availableFirst;$('onlyAvailable').checked=saved.onlyAvailable;query={from:saved.from,to:saved.to,date:saved.date,budget:saved.budget,mode:saved.mode,types:saved.types};}else{$('date').value=info.defaultDate;query.date=info.defaultDate;query.types=['train','flight'];}await refreshState();await search(query);}catch(e){setSearchPending(false);$('connection').textContent=e.message;toast(e.message);}}
// Only update the age label; never poll the source in the background.
setInterval(()=>{if(real()&&sourceExpiresAt&&Date.now()>=sourceExpiresAt){$('connection').textContent='查询快照已超过60秒，仅供历史参考；请重新查询核对票价与余票。获取 '+timestamp(sourceFetchedAt);renderLists();}},10000);
boot();
