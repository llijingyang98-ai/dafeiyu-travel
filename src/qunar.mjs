import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { AppError, validateQuery } from './domain.mjs';

export function collectQunar(query) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.env.TRAVEL_PYTHON || 'python', [fileURLToPath(new URL('../integrations/qunar_rail.py', import.meta.url))], { windowsHide: true, env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }, stdio: ['pipe', 'pipe', 'pipe'] });
    let output = '', bytes = 0, done = false;
    const finish = (error, value) => { if (done) return; done = true; clearTimeout(timer); error ? reject(error) : resolve(value); };
    const timer = setTimeout(() => { child.kill(); finish(new AppError('去哪儿快照查询超时', 504)); }, 15000);
    child.stdout.setEncoding('utf8'); child.stderr.resume(); child.stdin.on('error', () => {});
    child.stdout.on('data', text => { bytes += Buffer.byteLength(text); if (bytes > 2 * 1024 * 1024) { child.kill(); finish(new AppError('去哪儿返回内容过大', 502)); } else output += text; });
    child.on('error', () => finish(new AppError('无法启动去哪儿采集桥', 503)));
    child.on('close', code => { try { const data = JSON.parse(output); if (!data.ok || code !== 0) throw new AppError(data.error || '去哪儿采集失败', 502); finish(null, data); } catch (e) { finish(e instanceof AppError ? e : new AppError('去哪儿采集返回格式异常', 502)); } });
    child.stdin.end(JSON.stringify(query));
  });
}
export class QunarService {
  constructor({ collect = collectQunar, now = Date.now } = {}) { this.collect = collect; this.now = now; this.cache = new Map(); this.pending = new Map(); this.lastAttempt = 0; this.running = false; }
  async search(input) {
    const query = validateQuery(input, this.now()), key = [query.from, query.to, query.date].join('|'), cached = this.cache.get(key);
    let value, fromCache = false;
    if (cached && cached.until > this.now()) { value = cached.value; fromCache = true; }
    else if (this.pending.has(key)) { value = await this.pending.get(key); fromCache = true; }
    else {
      if (this.running || this.lastAttempt && this.now() - this.lastAttempt < 15000) throw new AppError('去哪儿查询过密，请15秒后重试', 429);
      this.running = true; this.lastAttempt = this.now();
      const task = Promise.resolve().then(() => this.collect(query)).then(data => {
        if (!Array.isArray(data.references) || !Number.isFinite(Date.parse(data.fetchedAt)) || !Number.isFinite(Date.parse(data.sourceUpdatedAt))) throw new AppError('去哪儿快照缺少时间或记录', 502);
        if (this.now() - Date.parse(data.sourceUpdatedAt) > 1200000 || Date.parse(data.sourceUpdatedAt) > this.now() + 120000) throw new AppError('去哪儿快照已过期或时间异常', 502);
        if (data.references.some(r => r.simulated !== false || r.comparable !== false || !Number.isSafeInteger(r.fareCents) || r.fareCents <= 0 || r.date !== query.date || !r.sourceUrl?.startsWith('https://train.qunar.com/train/tickets/'))) throw new AppError('去哪儿快照字段异常', 502);
        if (this.cache.size > 50) this.cache.clear(); this.cache.set(key, { value: data, until: Math.min(this.now() + 60000, Date.parse(data.sourceUpdatedAt) + 1200000) }); return data;
      });
      this.pending.set(key, task);
      try { value = await task; } finally { this.pending.delete(key); this.running = false; }
    }
    return { ...value, cached: fromCache, expiresAt: Date.parse(value.fetchedAt) + 60000 };
  }
}
