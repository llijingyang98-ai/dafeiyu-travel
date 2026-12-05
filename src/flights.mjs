import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { createHash, randomUUID } from 'node:crypto';
import { AppError, validateQuery, money } from './domain.mjs';
import { flightCityMatches } from './cities.mjs';

export const FLYAI_CLI = 'node_modules\\@fly-ai\\flyai-cli\\dist\\flyai-bundle.cjs';
export function collectFlights(query) {
  return new Promise((resolve, reject) => {
    const cli = process.env.TRAVEL_FLYAI_CLI || FLYAI_CLI;
    if (!existsSync(cli)) { reject(new AppError('未找到飞猪官方FlyAI工具，请按项目说明安装到D/E盘', 503)); return; }
    const env = { ...process.env, FLYAI_JSON: '1' };
    // Debug output from a dependency can contain credentials. Never enable it here.
    for (const key of Object.keys(env)) if (key.startsWith('DEBUG_FLYAI')) delete env[key];
    const args = [cli, 'search-flight', '--origin', query.from, '--destination', query.to, '--dep-date', query.date, '--journey-type', '1', '--sort-type', '3'];
    const child = spawn(process.execPath, args, { windowsHide: true, env, stdio: ['ignore', 'pipe', 'pipe'] });
    let output = '', bytes = 0, settled = false;
    const finish = (error, value) => { if (settled) return; settled = true; clearTimeout(timer); error ? reject(error) : resolve(value); };
    const timer = setTimeout(() => { child.kill(); finish(new AppError('飞猪查询超时，未使用演示报价替代', 504)); }, 35000);
    child.stdout.setEncoding('utf8'); child.stderr.resume();
    child.stdout.on('data', text => { bytes += Buffer.byteLength(text); if (bytes > 2 * 1024 * 1024) { child.kill(); finish(new AppError('飞猪返回内容过大', 502)); } else output += text; });
    child.on('error', () => finish(new AppError('无法启动FlyAI工具', 503)));
    child.on('close', code => {
      try {
        const value = JSON.parse(output);
        if (value.status !== 0 || !Array.isArray(value.data?.itemList)) throw new Error('invalid business result');
        // Node 24 on this Windows host can abort after emitting a complete success JSON.
        // Accept only that observed shutdown code, keep a visible warning, and validate every itinerary.
        if (code !== 0 && ![3221226505, -1073740791].includes(code)) throw new Error('unexpected exit');
        if (code !== 0) value.transportWarning = '飞猪工具本次退出异常；已校验返回数据，仍请到平台核对。工具运行稳定性待验证。';
        finish(null, value);
      } catch { finish(new AppError('飞猪未返回可验证的航班数据，可能是来源、额度或工具运行问题', 502)); }
    });
  });
}

function dateTime(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(value)) return null;
  const time = Date.parse(value.replace(' ', 'T') + '+08:00');
  if (!Number.isFinite(time) || new Date(time + 8 * 3600000).toISOString().slice(0, 19).replace('T', ' ') !== value) return null;
  return time;
}
function bookingUrl(value) {
  try { const url = new URL(value); return url.protocol === 'https:' && ['fliggy.com', 'feizhu.com', 'taobao.com', 'alitrip.com'].some(host => url.hostname === host || url.hostname.endsWith('.' + host)) ? url.href : null; } catch { return null; }
}
export function normalizeFlights(payload, query, now = Date.now()) {
  if (payload?.status !== 0 || !Array.isArray(payload.data?.itemList)) throw new AppError('飞猪返回格式或业务状态异常', 502);
  const groups = new Map(), warnings = []; let skipped = 0;
  for (const item of payload.data.itemList) {
    const journeys = item.journeys;
    if (!Array.isArray(journeys) || journeys.length !== 1 || journeys[0].segments?.length !== 1) { skipped++; continue; }
    const segment = journeys[0].segments[0], depart = dateTime(segment.depDateTime), arrive = dateTime(segment.arrDateTime);
    const rawPrice = item.ticketPrice ?? item.adultPrice;
    const priceText = typeof rawPrice === 'number' ? String(rawPrice) : String(rawPrice ?? '').replace(/^[¥￥]/, '');
    const url = bookingUrl(item.jumpUrl);
    if (!depart || !arrive || arrive <= depart || segment.depDateTime.slice(0, 10) !== query.date || !flightCityMatches(query.from, segment, 'dep') || !flightCityMatches(query.to, segment, 'arr') || !/^[A-Z0-9]{2}\d{3,5}$/.test(segment.marketingTransportNo || '') || !/^\d+(?:\.\d{1,2})?$/.test(priceText) || !url || typeof segment.depStationName !== 'string' || typeof segment.arrStationName !== 'string') { skipped++; continue; }
    let fareCents; try { fareCents = money(Number(priceText)); } catch { skipped++; continue; }
    if (fareCents <= 0) { skipped++; continue; }
    const cabin = String(segment.seatClassName || '舱等待核实');
    const key = [query.date, segment.depStationCode, segment.arrStationCode, segment.marketingTransportNo, segment.depDateTime, segment.arrDateTime, cabin].join('|');
    const id = 'flight:' + createHash('sha256').update(key).digest('hex').slice(0, 24);
    const offer = { sourceId: 'fliggy', source: '飞猪 FlyAI', fareCents, totalCents: null, taxStatus: 'unknown', baggageStatus: 'unknown', refundStatus: 'unknown', bookingUrl: url, fetchedAt: new Date(now).toISOString(), simulated: false };
    if (groups.has(key)) { const existing = groups.get(key); if (!existing.offers.some(o => o.sourceId === offer.sourceId && o.fareCents === fareCents)) existing.offers.push(offer); continue; }
    const minutes = Math.round((arrive - depart) / 60000);
    groups.set(key, { id, type: 'flight', flightNo: segment.marketingTransportNo, airline: String(segment.marketingTransportName || ''), cabin, from: query.from, to: query.to, date: query.date,
      stationA: segment.depStationName, stationB: segment.arrStationName, airportA: segment.depStationCode, airportB: segment.arrStationCode, terminalA: String(segment.depTerm || ''), terminalB: String(segment.arrTerm || ''),
      departAt: segment.depDateTime, arriveAt: segment.arrDateTime, dep: segment.depDateTime.slice(11, 16), arrivalTime: segment.arrDateTime.slice(11, 16), arrivalDay: Math.floor((arrive + 8 * 3600000) / 86400000) - Math.floor((depart + 8 * 3600000) / 86400000), minutes,
      stopCount: Array.isArray(segment.stopInfos) ? segment.stopInfos.length : 0, comparable: false, accessKnown: false, simulated: false,
      availability: segment.quantity === 'A' || /^\d+$/.test(String(segment.quantity)) && Number(segment.quantity) > 0 ? 'available' : 'unknown', offers: [offer], fetchedAt: offer.fetchedAt });
  }
  if (skipped) warnings.push(`${skipped}条航班因日期、城市、价格、链接或航程字段无法核验而未展示`);
  if (payload.data.itemList.length && !groups.size) throw new AppError('飞猪返回了记录，但没有与本次行程一致且可验证的航班', 502);
  if (payload.transportWarning) warnings.push(payload.transportWarning);
  warnings.push('机票为平台页面参考票价；税费、行李、退改规则未知，不作为含税总价，也不参与跨交通方式综合排名。');
  return { quotes: [...groups.values()].sort((a, b) => Math.min(...a.offers.map(o => o.fareCents)) - Math.min(...b.offers.map(o => o.fareCents))), fetchedAt: new Date(now).toISOString(), warnings, platformHint: typeof payload.systemMessage === 'string' ? payload.systemMessage.slice(0, 1500) : '', sourceId: 'fliggy', trial: true, simulated: false };
}

export class FlightService {
  constructor(store, { collect = collectFlights, now = Date.now } = {}) { this.store = store; this.collect = collect; this.now = now; this.cache = new Map(); this.inFlight = new Map(); this.lastAttempt = 0; this.running = false; }
  async search(input) {
    const query = validateQuery(input, this.now()), key = [query.from, query.to, query.date].join('|');
    const cached = this.cache.get(key); let value, fromCache = false;
    if (cached && cached.expiresAt > this.now()) { value = cached.value; fromCache = true; }
    else if (this.inFlight.has(key)) { value = await this.inFlight.get(key); fromCache = true; }
    else {
      if (this.running || this.lastAttempt && this.now() - this.lastAttempt < 15000) throw new AppError('飞猪采集正在进行或请求过密，请15秒后重试', 429);
      this.running = true; this.lastAttempt = this.now();
      const task = Promise.resolve().then(() => this.collect(query)).then(payload => { const data = normalizeFlights(payload, query, this.now()); if (this.cache.size > 50) this.cache.clear(); this.cache.set(key, { value: data, expiresAt: this.now() + 60000 }); return data; });
      this.inFlight.set(key, task);
      try { value = await task; } finally { this.running = false; this.inFlight.delete(key); }
    }
    return { ...value, query, cached: fromCache, expiresAt: Date.parse(value.fetchedAt) + 60000 };
  }
  async addWatch(input) {
    if (money(input.target) <= 0) throw new AppError('目标票价必须大于零');
    const result = await this.search(input), quote = result.quotes.find(q => q.id === input.quoteId);
    if (!quote) throw new AppError('航班不存在，请重新查询', 404);
    const fare = Math.min(...quote.offers.map(o => o.fareCents)) / 100;
    return this.store.update(s => {
      if (s.watches.filter(w => w.kind === 'flight').length >= 20) throw new AppError('机票监测最多20条');
      if (s.watches.some(w => w.kind === 'flight' && w.quoteId === quote.id)) throw new AppError('该航班与舱等已在监测中', 409);
      const triggered = quote.availability === 'available' && fare <= input.target;
      const watch = { id: randomUUID(), ...result.query, kind: 'flight', quoteId: quote.id, transportNo: quote.flightNo, seat: quote.cabin, source: '飞猪 FlyAI', target: input.target, current: fare, fareBasis: '平台页面参考票价，税费未知', simulated: false, lastCheckedAt: Date.parse(result.fetchedAt), triggered, notifications: triggered ? 1 : 0, remaining: quote.availability === 'available' ? '来源显示有票' : '待核实', history: [{ at: Date.parse(result.fetchedAt), fareCents: money(fare) }], error: null };
      s.watches.push(watch); return watch;
    });
  }
  async refreshWatch(id) {
    const selected = this.store.read().watches.find(w => w.id === id && w.kind === 'flight');
    if (!selected) throw new AppError('机票监测不存在', 404);
    let result;
    try { result = await this.search(selected); }
    catch (e) { this.store.update(s => { const w = s.watches.find(w => w.id === id); if (w) w.error = e.message; }); throw e; }
    return this.store.update(s => {
      const w = s.watches.find(w => w.id === id); if (!w) throw new AppError('监测已被移除', 404);
      const quote = result.quotes.find(q => q.id === selected.quoteId);
      if (!quote) { w.error = '该航班未返回，原票价仅供历史参考'; return w; }
      w.error = null; const at = Date.parse(result.fetchedAt); if (w.lastCheckedAt === at) return w;
      const fare = Math.min(...quote.offers.map(o => o.fareCents)) / 100;
      w.current = fare; w.lastCheckedAt = at; w.remaining = quote.availability === 'available' ? '来源显示有票' : '待核实'; w.history.push({ at, fareCents: money(fare) }); w.history = w.history.slice(-100);
      const triggered = quote.availability === 'available' && fare <= w.target; if (triggered && !w.triggered) w.notifications++; w.triggered = triggered; return w;
    });
  }
}
