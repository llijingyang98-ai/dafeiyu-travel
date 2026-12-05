import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { AppError, chinaDate, money, rankRoutes, validateQuery } from './domain.mjs';
import { randomUUID } from 'node:crypto';

export function collectRail(query) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.env.TRAVEL_PYTHON || 'python', [fileURLToPath(new URL('../integrations/rail_query.py', import.meta.url))], { windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'], env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' } });
    let output = '', bytes = 0, settled = false;
    const finish = (error, value) => { if (settled) return; settled = true; clearTimeout(timer); error ? reject(error) : resolve(value); };
    const timer = setTimeout(() => { child.kill(); finish(new AppError('铁路来源查询超时，未使用模拟数据替代', 504)); }, 45000);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', chunk => { bytes += Buffer.byteLength(chunk); if (bytes > 2 * 1024 * 1024) { child.kill(); finish(new AppError('铁路来源返回内容过大', 502)); } else output += chunk; });
    child.stderr.resume();
    child.on('error', () => finish(new AppError('无法启动 UniScraper 采集桥，请检查 Python 路径', 503)));
    child.stdin.on('error', () => {});
    child.on('close', () => {
      try { const result = JSON.parse(output); if (!result.ok) throw new AppError(result.error || '铁路采集失败', 502); finish(null, result); }
      catch (e) { finish(e instanceof AppError ? e : new AppError('铁路采集返回格式异常', 502)); }
    });
    child.stdin.end(JSON.stringify(query));
  });
}

export class RailService {
  constructor(store, { collect = collectRail, now = Date.now } = {}) { this.store = store; this.collect = collect; this.now = now; this.cache = new Map(); this.inFlight = new Map(); this.running = false; this.lastAttempt = 0; }
  async search(input) {
    const query = validateQuery(input, this.now());
    rankRoutes([], query, input);
    if (query.date > chinaDate(this.now() + 14 * 86400000)) throw new AppError('真实铁路模式目前仅查询今天至未来14天，这是本应用的查询范围限制');
    const key = [query.from, query.to, query.date].join('|');
    const cached = this.cache.get(key);
    let result, fromCache = false;
    if (cached && cached.expiresAt > this.now()) { result = cached.value; fromCache = true; }
    else if (this.inFlight.has(key)) { result = await this.inFlight.get(key); fromCache = true; }
    else {
      if (this.running || (this.lastAttempt && this.now() - this.lastAttempt < 15000)) throw new AppError('正在采集或距离上次请求不足15秒，请稍后重试', 429);
      this.running = true; this.lastAttempt = this.now();
      const task = Promise.resolve().then(() => this.collect(query)).then(value => {
        if (!Array.isArray(value.routes) || !Number.isFinite(Date.parse(value.fetchedAt))) throw new AppError('铁路数据缺少来源时间', 502);
        for (const r of value.routes) {
          if (r.simulated !== false || r.priceVerified !== true || r.type !== 'train' || r.accessKnown !== false || !Number.isFinite(r.minutes) || r.minutes <= 0 || !Number.isFinite(r.comfort) || r.comfort < 0 || r.comfort > 100 || money(r.fare) <= 0 || typeof r.id !== 'string') throw new AppError('铁路路线字段异常，已停止展示', 502);
        }
        if (this.cache.size > 50) this.cache.clear();
        this.cache.set(key, { value, expiresAt: this.now() + 60000 }); return value;
      });
      this.inFlight.set(key, task);
      try { result = await task; } finally { this.inFlight.delete(key); this.running = false; }
    }
    return { ...result, query: { ...query, mode: 'real' }, routes: rankRoutes(result.routes, query, input), provider: '12306-via-uniscraper', simulated: false, cached: fromCache, expiresAt: Date.parse(result.fetchedAt) + 60000, warnings: [...(result.warnings || []), '仅列车站到站票价与耗时，未包含两端接驳；舒适分为估计。', '国内机票尚未接通；未返回模拟机票补充结果。'] };
  }
  async addWatch(input) {
    if (money(input.target) <= 0) throw new AppError('目标票价必须大于零');
    const result = await this.search(input), route = result.routes.find(r => r.id === input.routeId);
    if (!route) throw new AppError('监测方案不存在或超过预算', 404);
    return this.store.update(s => {
      if (s.watches.filter(w => w.simulated === false).length >= 20) throw new AppError('真实监测最多保存20条');
      if (s.watches.some(w => w.simulated === false && w.date === result.query.date && w.routeId === route.id)) throw new AppError('该车次和席别已在监测中', 409);
      const triggered = route.availability === 'available' && route.fare <= input.target;
      const watch = { id: randomUUID(), ...result.query, kind: 'rail', routeId: route.id, trainCode: route.code, seat: route.seat, target: input.target, current: route.fare, remaining: route.remaining, availability: route.availability, simulated: false, sourceUrl: route.sourceUrl, lastCheckedAt: Date.parse(result.fetchedAt), history: [{ at: Date.parse(result.fetchedAt), fareCents: money(route.fare), availability: route.availability }], triggered, notifications: triggered ? 1 : 0, error: null };
      s.watches.push(watch); return watch;
    });
  }
  async refreshWatches(id) {
    const all = this.store.read().watches.filter(w => w.simulated === false && w.kind !== 'flight');
    const selected = id ? all.find(w => w.id === id) : null;
    if (id && !selected) throw new AppError('真实监测记录不存在', 404);
    const watches = selected ? all.filter(w => w.from === selected.from && w.to === selected.to && w.date === selected.date) : all;
    const targets = new Set(watches.map(w => w.id)), groups = new Map();
    for (const w of watches) groups.set([w.from, w.to, w.date].join('|'), w);
    // One uncached route per user action keeps collection intentionally low frequency.
    if (groups.size > 1) throw new AppError('不同路线请使用每条记录上的“更新此路线”，避免一次发送多批采集请求');
    if (!watches.length) return [];
    const first = watches[0];
    let result;
    try { result = await this.search({ ...first, budget: 100000 }); }
    catch (error) { this.store.update(s => { for (const w of s.watches) if (targets.has(w.id)) w.error = error.message; }); throw error; }
    return this.store.update(s => {
      for (const w of s.watches.filter(w => targets.has(w.id))) {
        const route = result.routes.find(r => r.id === w.routeId);
        if (!route) { w.error = '该车次或席别本次未返回，原记录仅供历史参考'; continue; }
        w.error = null;
        if (w.lastCheckedAt === Date.parse(result.fetchedAt)) continue;
        w.current = route.fare; w.availability = route.availability; w.remaining = route.remaining;
        w.lastCheckedAt = Date.parse(result.fetchedAt);
        w.history.push({ at: w.lastCheckedAt, fareCents: money(route.fare), availability: route.availability }); w.history = w.history.slice(-100);
        const triggered = route.availability === 'available' && route.fare <= w.target;
        if (triggered && !w.triggered) w.notifications++;
        w.triggered = triggered;
      }
      return s.watches.filter(w => w.simulated === false);
    });
  }
}
