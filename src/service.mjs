import { randomUUID } from 'node:crypto';
import { AppError, validateQuery, money, totalCents, rankRoutes } from './domain.mjs';
export class TravelService {
  constructor(store, provider, now = Date.now) { this.store = store; this.provider = provider; this.now = now; }
  search(input) {
    const query = validateQuery(input, this.now());
    return { query, routes: rankRoutes(this.provider.search(query), query, input), provider: this.provider.id, simulated: true, fetchedAt: new Date(this.now()).toISOString() };
  }
  quote(input) {
    const found = this.search(input), route = found.routes.find(r => r.id === input.routeId);
    if (!route) throw new AppError('方案不存在或超过预算', 404);
    const quote = { id: randomUUID(), query: found.query, route, totalCents: totalCents(route), provider: this.provider.id, simulated: true, createdAt: this.now(), expiresAt: this.now() + 10 * 60000 };
    return this.store.update(s => { s.quotes = s.quotes.filter(q => q.expiresAt > this.now()); s.quotes.push(quote); return quote; });
  }
  createOrder({ quoteId, idempotencyKey }) {
    if (typeof idempotencyKey !== 'string' || !/^[\w-]{8,100}$/.test(idempotencyKey)) throw new AppError('缺少有效的防重复提交标识');
    return this.store.update(s => {
      const prior = s.orders.find(o => o.idempotencyKey === idempotencyKey);
      if (prior) { if (prior.quoteId !== quoteId) throw new AppError('提交标识已用于其他报价', 409); return prior; }
      const quote = s.quotes.find(q => q.id === quoteId);
      if (!quote || quote.expiresAt <= this.now()) throw new AppError('报价已过期，请重新查询', 409);
      validateQuery(quote.query, this.now());
      const duplicate = s.orders.find(o => o.quoteId === quoteId || (o.query.date === quote.query.date && o.query.from === quote.query.from && o.query.to === quote.query.to && o.route.id === quote.route.id && ['awaiting_confirmation', 'simulated_issued'].includes(o.status)));
      if (duplicate) return duplicate;
      const order = { id: randomUUID(), quoteId, idempotencyKey, query: quote.query, route: quote.route, totalCents: quote.totalCents, status: 'awaiting_confirmation', simulated: true, createdAt: this.now(), events: [{ status: 'awaiting_confirmation', at: this.now() }] };
      s.orders.push(order); return order;
    });
  }
  transition(id, action) {
    return this.store.update(s => {
      const order = s.orders.find(o => o.id === id);
      if (!order) throw new AppError('订单不存在', 404);
      if (!['confirm', 'cancel', 'fail'].includes(action)) throw new AppError('订单操作无效');
      const status = { confirm: 'simulated_issued', cancel: 'cancelled', fail: 'failed' }[action];
      if (order.status === status) return order;
      if (order.status !== 'awaiting_confirmation') throw new AppError('当前订单状态不允许该操作', 409);
      if (action === 'confirm') {
        const quote = s.quotes.find(q => q.id === order.quoteId);
        if (!quote || quote.expiresAt <= this.now()) throw new AppError('报价已过期，请取消待确认订单后重新查询', 409);
        validateQuery(order.query, this.now());
        const latest = this.provider.search(order.query).find(r => r.id === order.route.id);
        if (!latest || totalCents(latest) !== order.totalCents) throw new AppError('价格或余票已变化，请重新查询', 409);
      }
      order.status = status; order.events.push({ status, at: this.now() }); return order;
    });
  }
  addWatch(input) {
    const query = validateQuery(input, this.now());
    if (money(input.target) <= 0) throw new AppError('目标票价必须大于零');
    return this.store.update(s => {
      const old = s.watches.find(w => w.simulated !== false && w.from === query.from && w.to === query.to && w.date === query.date);
      if (old) throw new AppError('该行程已经在监测中', 409);
      const flights = this.provider.search(query).filter(r => r.type === 'flight');
      if (!flights.length) throw new AppError('该路线暂无机票数据', 404);
      const current = Math.min(...flights.map(r => r.fare));
      const watch = { id: randomUUID(), ...query, target: input.target, current, simulated: true, lastCheckedAt: this.now(), history: [{ at: this.now(), fareCents: money(current) }], triggered: current <= input.target, notifications: current <= input.target ? 1 : 0 };
      s.watches.push(watch); return watch;
    });
  }
  tick() {
    return this.store.update(s => {
      for (const w of s.watches) {
        if (w.simulated === false) continue;
        if (w.date < new Date(this.now() + 8 * 3600000).toISOString().slice(0, 10)) continue;
        w.current = Math.max(1, w.current - 35); w.lastCheckedAt = this.now();
        w.history.push({ at: this.now(), fareCents: money(w.current) }); w.history = w.history.slice(-100);
        const triggered = w.current <= w.target;
        if (triggered && !w.triggered) w.notifications++;
        w.triggered = triggered;
      }
      return s.watches;
    });
  }
  removeWatch(id) { return this.store.update(s => { const index = s.watches.findIndex(w => w.id === id); if (index < 0) throw new AppError('监测不存在', 404); s.watches.splice(index, 1); return { removed: true }; }); }
  state() { const s = this.store.read(); return { watches: s.watches, orders: s.orders }; }
}
