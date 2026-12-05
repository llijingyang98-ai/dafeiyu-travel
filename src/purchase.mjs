import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { createInterface } from 'node:readline';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

// 多票一次确认编排：同日期、同区间的同车次合并为1单，
// 不同车次拆成N单顺序处理。提交结果未知或金额超出确认清单时停止，不自动重试。
// 12306官方购票须知：一笔订单不能超过19张票（2025-10-25起，见kyfw.12306.cn/otn/gonggao/buyTicket.html）
const MAX_PASSENGERS = 19;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const TERMINAL = ['stopped'];

export class BatchError extends Error {
  constructor(message, status = 400) { super(message); this.status = status; }
}

function ticketRefCents(route) {
  const offers = Array.isArray(route.offers) ? route.offers : [];
  const values = offers.map(o => Number(o?.fareCents)).filter(v => Number.isInteger(v) && v > 0);
  if (values.length) return Math.min(...values);
  const fare = Number(route.fare);
  if (Number.isFinite(fare) && fare > 0) return Math.round(fare * 100);
  throw new BatchError('确认清单缺少可核对的参考票价，无法限定官方总额；请重新查价后再确认。');
}

export function planOrders(tickets, today) {
  if (!Array.isArray(tickets) || tickets.length === 0) throw new BatchError('确认清单为空，至少需要1张票');
  if (tickets.length > 20) throw new BatchError('一次确认最多20张票，请分批确认');
  const seenKeys = new Map();
  const groups = new Map();
  for (const [i, ticket] of tickets.entries()) {
    const q = ticket?.query ?? {};
    const r = ticket?.route ?? {};
    if (q.mode !== 'real') throw new BatchError(`第${i + 1}张票不是真实查询方案，不能进入下单编排`);
    if (r.type !== 'train' || r.simulated !== false) throw new BatchError(`第${i + 1}张票不是已核实的真实铁路方案`);
    for (const key of ['code', 'stationA', 'stationB', 'seat']) {
      if (typeof r[key] !== 'string' || !r[key].trim()) throw new BatchError(`第${i + 1}张票缺少${ { code: '车次', stationA: '出发站', stationB: '到达站', seat: '席别' }[key] }`);
    }
    const parsedDate = typeof q.date === 'string' && DATE.test(q.date) ? new Date(q.date + 'T00:00:00Z') : null;
    if (!parsedDate || Number.isNaN(parsedDate.getTime()) || parsedDate.toISOString().slice(0, 10) !== q.date) throw new BatchError(`第${i + 1}张票出发日期无效`);
    if (today && q.date < today) throw new BatchError(`第${i + 1}张票出发日期已过去，请重新选择日期`);
    const refCents = ticketRefCents(r);
    const key = [q.date, r.code, r.stationA, r.stationB].join('|');
    const dep = typeof r.dep === 'string' ? r.dep : '';
    const previous = seenKeys.get(key);
    if (previous && previous.dep !== dep) throw new BatchError(`第${i + 1}张票与清单中同一车次的出发时刻不一致，数据可疑，请重新查价`);
    seenKeys.set(key, { dep });
    const group = groups.get(key) ?? { first: i, tickets: [] };
    if (group.tickets.length >= MAX_PASSENGERS) throw new BatchError(`同一车次（${r.code} ${q.date}）一单最多${MAX_PASSENGERS}张票（官方购票须知），请减少该趟张数或分批确认`);
    group.tickets.push({ refCents, seat: r.seat });
    groups.set(key, group);
  }
  return [...groups.values()].map((group, index) => {
    const first = tickets[group.first];
    return {
      index: index + 1,
      train: first.route.code,
      date: first.query.date,
      stationA: first.route.stationA,
      stationB: first.route.stationB,
      dep: typeof first.route.dep === 'string' ? first.route.dep : '',
      from: typeof first.query.from === 'string' ? first.query.from : '',
      to: typeof first.query.to === 'string' ? first.query.to : '',
      seats: group.tickets.map(t => t.seat),
      passengerCount: group.tickets.length,
      budgetCents: group.tickets.reduce((sum, t) => sum + t.refCents, 0),
      url: first.url ?? '',
      state: 'pending',
      orderId: null,
      summary: null,
      totalCents: null,
      userProceeded: false,
      message: null,
      timings: {},
    };
  });
}

// 默认 runner：为本批次启动一个可见 order_browser.py 会话（保持登录），stdin/stdout JSON 命令。
export function pythonRunner(options = {}) {
  const python = options.python ?? process.env.TRAVEL_ORDER_PYTHON ?? 'python';
  const script = options.script ?? join(dirname(fileURLToPath(import.meta.url)), '..', 'native', 'order_browser.py');
  return function create(initialRequest) {
    const work = options.work ?? process.env.TRAVEL_ORDER_WORK ?? '.travel-order-browser';
    try { mkdirSync(work, { recursive: true }); } catch {}
    const child = spawn(python, [script], {
      cwd: dirname(script), stdio: ['pipe', 'pipe', 'pipe'],
      env: { ...process.env, TEMP: work, TMP: work, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
      windowsHide: true,
    });
    child.stderr.on('data', () => {});
    const lines = createInterface({ input: child.stdout });
    const queue = [];
    let wake = null;
    let failed = false;
    lines.on('line', line => {
      if (failed) return;
      let event; try { event = JSON.parse(line); } catch { return; }
      if (wake) { const resolve = wake; wake = null; resolve(event); }
      else queue.push(event);
    });
    const disconnect = () => {
      failed = true;
      if (wake) { const resolve = wake; wake = null; resolve({ event: 'closed' }); }
    };
    child.on('error', disconnect);
    child.stdin.on('error', disconnect);
    const closed = new Promise(resolve => child.once('close', () => {
      disconnect();
      resolve();
    }));
    child.stdin.write(JSON.stringify(initialRequest) + '\n');
    const alive = () => !failed && child.exitCode === null && !child.killed;
    const next = (timeoutMs, what) => new Promise((resolve, reject) => {
      const pending = queue.shift();
      if (pending) return resolve(pending);
      if (failed) return reject(new BatchError('下单浏览器已退出，请重新创建批次并在官方页面核对订单', 410));
      const timer = setTimeout(() => {
        wake = null;
        failed = true;
        reject(new BatchError(`等待下单浏览器响应超时（${what}）；请查看电脑上的官方浏览器窗口后再操作`, 504));
      }, timeoutMs);
      wake = value => { clearTimeout(timer); resolve(value); };
    });
    return {
      async send(command, { timeoutMs = 45000, what = command?.command ?? '命令' } = {}) {
        if (!alive()) throw new BatchError('下单浏览器已退出，请重新创建批次并在官方页面核对订单', 410);
        child.stdin.write(JSON.stringify(command) + '\n');
        return next(timeoutMs, what);
      },
      alive,
      async close() {
        child.stdin.end();
        const timer = setTimeout(() => {
          if (child.exitCode === null && !child.killed) child.kill();
        }, 2000);
        try { await closed; } finally { clearTimeout(timer); }
      },
      boot: () => next(60000, '浏览器启动'),
    };
  };
}

export class PurchaseBatch {
  constructor({ tickets, idempotencyKey, runner, now = Date.now, today, record, save }) {
    this.now = now;
    this.save = save;
    idempotencyKey = record?.idempotencyKey ?? idempotencyKey;
    if (typeof idempotencyKey !== 'string' || !idempotencyKey.trim() || idempotencyKey.length > 128) throw new BatchError('缺少幂等键，无法创建购票批次');
    this.id = record?.id ?? randomUUID();
    this.idempotencyKey = idempotencyKey;
    this.createdAt = record?.createdAt ?? now();
    this.orders = record?.orders ?? planOrders(tickets, today);
    this.createRunner = runner ?? pythonRunner();
    this.runner = null;
    this.current = 0;
    this.status = 'ready';
    this.message = `批次已创建：共${this.orders.length}单。请在电脑可见的12306官方浏览器登录，然后读取官方确认单。`;
    this.busy = null;
    this.closed = false;
    this.recovered = !!record;
    if (!record) return;
    this.current = record.current;
    this.status = record.status;
    this.message = record.message;
    this.closed = record.status === 'stopped';
    const order = this.orders[this.current];
    if (order.state === 'submitting') {
      order.state = 'uncertain';
      order.message = '服务重启时尚未收到提交结果，请先在官网核对未完成订单。';
      this.status = 'uncertain';
      this.message = `第${order.index}单：${order.message}`;
    } else if (this.status === 'completed') {
      this.message = '已恢复上次批次及订单号。请先在官网核对订单，再结束此批次。';
    } else if (order.state === 'review') {
      order.state = 'pending';
      order.totalCents = null;
      this.status = 'ready';
      this.message = '服务已重启，请重新读取官方确认单。';
    }
  }

  record() {
    return {
      id: this.id, idempotencyKey: this.idempotencyKey, createdAt: this.createdAt,
      current: this.current, status: this.status, message: this.message,
      orders: this.orders.map(({ summary, ...order }) => order),
    };
  }

  #persist() {
    try { this.save?.(this.record()); }
    catch { throw new BatchError('本地购票批次保存失败，请先核对官网订单和本地状态后再操作。', 503); }
  }

  snapshot() {
    return {
      planId: this.id,
      idempotencyKey: this.idempotencyKey,
      createdAt: this.createdAt,
      status: this.status,
      message: this.message,
      index: this.current + 1,
      total: this.orders.length,
      summary: this.orders[this.current]?.state === 'review' ? this.orders[this.current].summary : null,
      orders: this.orders.map(o => ({
        index: o.index, train: o.train, date: o.date, stationA: o.stationA, stationB: o.stationB, dep: o.dep,
        from: o.from, to: o.to, seats: o.seats, passengerCount: o.passengerCount,
        budgetCents: o.budgetCents, state: o.state, orderId: o.orderId, totalCents: o.totalCents,
        userProceeded: o.userProceeded, message: o.message, timings: o.timings,
      })),
    };
  }

  active() { return !this.closed && !TERMINAL.includes(this.status); }

  #singleFlight(step) {
    if (this.busy) return Promise.reject(new BatchError('上一步还在执行，请等当前步骤返回后再操作', 409));
    this.busy = step().then(result => {
      this.#persist();
      return result;
    }).finally(() => { this.busy = null; });
    return this.busy;
  }

  #session() {
    const order = this.orders[this.current];
    this.runner ??= this.createRunner(this.#loadRequest(order));
    return { order, runner: this.runner };
  }

  #blocked(order, event, phase) {
    order.state = 'blocked';
    order.message = event.message ?? '官方页面未核实，请在电脑浏览器手动核对。';
    this.status = 'blocked';
    this.message = `第${order.index}单/共${this.orders.length}单在「${phase}」被拦下：${order.message}`;
  }

  async review() {
    return this.#singleFlight(async () => {
      if (this.closed) throw new BatchError('批次已结束；如需重新下单请创建新批次', 410);
      const order = this.orders[this.current];
      if (order.state === 'uncertain') throw new BatchError('上一单提交结果未知，请先在官网核对未完成订单；本批次不再自动提交', 409);
      if (order.state === 'awaiting_payment') return this.snapshot();

      order.state = 'pending';
      order.summary = null;
      order.totalCents = null;
      this.status = 'ready';
      this.message = '正在读取官方确认单。';
      order.timings.reviewRequestMs = this.now() - this.createdAt;
      let runner;
      try {
        if (this.runner?.alive() === false) {
          const expired = this.runner;
          this.runner = null;
          await expired.close();
        }
        ({ runner } = this.#session());
        if (runner.bootReady !== true) {
          const boot = await runner.boot();
          if (boot.event !== 'ready') throw new BatchError(boot.message ?? '浏览器未能启动');
          runner.bootReady = true;
        }
        const steps = [
          ['loaded', () => runner.send({ command: 'load', request: this.#loadRequest(order) }, { what: '装载确认清单' })],
          ['opened', () => runner.send({ command: 'open', url: order.url }, { what: '打开官方查询页', timeoutMs: 60000 })],
          ['review', () => runner.send({ command: 'review' }, { what: '读取官方确认单', timeoutMs: 60000 })],
        ];
        for (const [expected, step] of steps) {
          const event = await step();
          if (event.event !== expected) {
            this.#blocked(order, event, expected === 'review' ? '读取确认单' : expected === 'opened' ? '打开官方页面' : '装载确认清单');
            return this.snapshot();
          }
          if (expected === 'review') {
            if (!Number.isSafeInteger(event.summary?.totalCents) || event.summary.totalCents <= 0) {
              this.#blocked(order, { message: '官方确认单总额无法核实，请重新读取。' }, '金额核对');
              return this.snapshot();
            }
            order.state = 'review';
            order.summary = event.summary;
            order.totalCents = event.summary.totalCents;
            order.timings.reviewReadyMs = this.now() - this.createdAt;
            if (order.totalCents > order.budgetCents) {
              this.#blocked(order, { message: `官方确认单总额 ¥${order.totalCents / 100} 超出确认清单预算 ¥${order.budgetCents / 100}，不能按原清单提交；请重新核价后再确认。` }, '金额核对');
            } else {
              this.status = 'review';
              this.message = `第${order.index}单/共${this.orders.length}单官方确认单已读取，请在App或电脑核对乘客、车次、席别与总额后点确认。`;
            }
          }
        }
      } catch (error) {
        this.runner = null;
        try { await runner?.close(); } catch {}
        this.#blocked(order, { message: error instanceof BatchError ? error.message : '未能读取官方确认单，请重试。' }, '读取确认单');
      }
      return this.snapshot();
    });
  }

  #loadRequest(order) {
    return {
      url: order.url,
      query: { from: order.from, to: order.to, date: order.date, budget: order.budgetCents / 100, mode: 'real' },
      route: { code: order.train, stationA: order.stationA, stationB: order.stationB, dep: order.dep, seat: order.seats[0], seats: order.seats, passengerCount: order.passengerCount, type: 'train', simulated: false },
    };
  }

  async confirm() {
    return this.#singleFlight(async () => {
      if (this.closed) throw new BatchError('批次已结束；如需重新下单请创建新批次', 410);
      const order = this.orders[this.current];
      const runner = this.runner;
      if (order.state !== 'review' || !order.summary) throw new BatchError('请先读取并核对官方确认单，再确认下单', 409);
      if (order.totalCents > order.budgetCents) throw new BatchError('官方金额超出确认清单预算，不能提交；请重新核价', 409);
      if (runner?.alive() === false) {
        order.summary = null;
        this.#blocked(order, { message: '浏览器已退出，请重新读取官方确认单。' }, '提交前核对');
        return this.snapshot();
      }
      const started = this.now();
      order.state = 'submitting';
      this.status = 'submitting';
      try { this.#persist(); }
      catch (error) {
        order.state = 'review';
        this.status = 'review';
        throw error;
      }
      order.timings.localDispatchMs = this.now() - started;
      let event;
      try { event = await runner.send({ command: 'submit' }, { what: '提交订单', timeoutMs: 60000 }); }
      catch {
        event = null;
      }
      order.summary = null;
      order.timings.submitMs = this.now() - started;
      const validOrderId = typeof event?.orderId === 'string' && /^[A-Z][0-9]{9}$/.test(event.orderId)
        && !this.orders.some(previous => previous.orderId === event.orderId);
      for (const name of ['clickFeedbackMs', 'orderNumberMs', 'cashierNavigationMs', 'cashierVisibleMs']) {
        const value = event?.channelTimings?.[name];
        if (Number.isSafeInteger(value) && value >= 0) {
          (order.timings.channel ??= {})[name] = value;
        }
      }
      if (event?.event === 'submitted' && event.status === 'awaiting_payment' && validOrderId
          && event.totalCents === order.totalCents) {
        order.state = 'awaiting_payment';
        order.orderId = event.orderId;
        order.message = '官网已返回待支付订单号；支付由你本人完成。';
        order.timings.orderIdMs = this.now() - this.createdAt;
        if (this.current === this.orders.length - 1) {
          this.status = 'completed';
          this.message = `全部${this.orders.length}单已生成待支付订单；请在官方收银台逐单核对并完成支付（由你本人操作）。`;
        } else {
          this.status = 'waiting_payment';
          this.message = `第${order.index}单/共${this.orders.length}单已出待支付订单 ${event.orderId}。若官网要求先支付，请完成支付后回App点“继续下一单”；若可直接继续，也点“继续下一单”。`;
        }
      } else if (event?.event === 'blocked' && event.phase === 'before_submit') {
        this.#blocked(order, event, '提交前核对');
      } else {
        order.state = 'uncertain';
        order.message = '提交结果未知，请先在官网核对未完成订单，不要重复提交。';
        this.status = 'uncertain';
        this.message = `第${order.index}单/共${this.orders.length}单：${order.message}`;
      }
      return this.snapshot();
    });
  }

  async paymentDone() {
    return this.#singleFlight(async () => {
      if (this.closed) throw new BatchError('批次已结束', 410);
      const order = this.orders[this.current];
      if (order.state !== 'awaiting_payment') throw new BatchError('当前单还没有已确认的订单号，不能跳过；请先核对官方订单', 409);
      order.userProceeded = true;
      if (this.current < this.orders.length - 1) {
        this.current += 1;
        this.status = 'ready';
        this.message = `继续第${this.current + 1}单/共${this.orders.length}单：请读取官方确认单。若官网提示仍有未完成订单，请先在官网支付或取消。`;
      }
      return this.snapshot();
    });
  }

  async close({ checkedOfficial = false, orderId } = {}) {
    return this.#singleFlight(async () => {
      const order = this.orders[this.current];
      if (order.state === 'uncertain' && !this.closed) {
        if (!checkedOfficial) throw new BatchError('请先在官网核对订单，再确认结束当前批次。', 409);
        if (orderId !== undefined) {
          if (typeof orderId !== 'string' || !/^[A-Z][0-9]{9}$/.test(orderId)
              || this.orders.some(previous => previous !== order && previous.orderId === orderId)) {
            throw new BatchError('核对的订单号无效或已属于本批次其他订单。');
          }
          order.orderId = orderId;
        }
        order.message = '用户确认已在官网核查，批次到此结束。';
      }
      if (this.runner) await this.runner.close();
      this.closed = true;
      this.status = 'stopped';
      this.message = '批次已停止；已生成的待支付订单请在官网或官方App自行核对处理。';
      return this.snapshot();
    });
  }
}
