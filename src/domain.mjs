export class AppError extends Error {
  constructor(message, status = 400) { super(message); this.status = status; }
}
export function money(value) {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0 || value > 100000 || Math.abs(value * 100 - Math.round(value * 100)) > 1e-7) throw new AppError('金额必须为 0～100000 元，最多两位小数');
  return Math.round(value * 100);
}
export function totalCents(route) { return money(route.fare) + money(route.fee) + money(route.access); }
export function normalizeWeights(values) {
  if (!Array.isArray(values) || values.length !== 3 || values.some(v => typeof v !== 'number' || !Number.isFinite(v) || v < 0 || v > 100)) throw new AppError('三个权重必须是 0～100 的数字');
  const sum = values.reduce((a, b) => a + b, 0);
  return sum ? values.map(v => v / sum) : [1 / 3, 1 / 3, 1 / 3];
}
export function scoreRoute(route, weights) {
  const w = normalizeWeights(weights);
  return Math.max(0, 100 - totalCents(route) / 2000) * w[0] + Math.max(0, 100 - route.minutes / 15) * w[1] + route.comfort * w[2];
}
export function duration(n) { return Math.floor(n / 60) + '小时' + (n % 60 ? n % 60 + '分' : ''); }
export function clock(start, delta = 0) {
  const [h, m] = start.split(':').map(Number), n = h * 60 + m + delta;
  return { text: String(Math.floor(n / 60) % 24).padStart(2, '0') + ':' + String(n % 60).padStart(2, '0'), day: Math.floor(n / 1440) };
}
export function chinaDate(now = Date.now()) { return new Date(now + 8 * 3600000).toISOString().slice(0, 10); }
export function validateQuery(input, now = Date.now()) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new AppError('缺少查询参数');
  const { date, budget } = input;
  const start = resolveCity(input.from), end = resolveCity(input.to);
  if (!start || !end) throw new AppError('城市不明确，请从全国城市列表选择完整名称；拼音缩写可能重名');
  if (start.id === end.id) throw new AppError('请选择不同的出发与到达城市');
  const from = start.name, to = end.name;
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(Date.parse(date)) || new Date(date).toISOString().slice(0, 10) !== date) throw new AppError('出发日期无效');
  if (date < chinaDate(now)) throw new AppError('出发日期不能早于中国时区的今天');
  if (money(budget) <= 0) throw new AppError('预算必须大于零');
  return { from, to, date, budget };
}
export function rankRoutes(routes, query, { weights = [30, 40, 30], types = ['flight', 'train'], availableFirst = false, onlyAvailable = false } = {}) {
  normalizeWeights(weights);
  if (typeof availableFirst !== 'boolean' || typeof onlyAvailable !== 'boolean') throw new AppError('余票筛选条件无效');
  if (!Array.isArray(types) || types.some(t => !['flight', 'train'].includes(t))) throw new AppError('交通方式无效');
  const availabilityRank = r => r.availability === 'available' ? 0 : r.availability === 'unavailable' ? 2 : 1;
  return routes.filter(r => types.includes(r.type) && totalCents(r) <= money(query.budget) && (!onlyAvailable || r.availability === 'available')).map(r => ({ ...r, score: scoreRoute(r, weights) })).sort((a, b) => (availableFirst ? availabilityRank(a) - availabilityRank(b) : 0) || b.score - a.score || totalCents(a) - totalCents(b) || a.id.localeCompare(b.id));
}
import { resolveCity } from './cities.mjs';
