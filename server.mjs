import http from 'node:http';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, resolve } from 'node:path';
import { randomBytes } from 'node:crypto';
import { Store } from './src/store.mjs';
import { TravelService } from './src/service.mjs';
import { demoProvider } from './src/demo-provider.mjs';
import { RailService } from './src/rail-provider.mjs';
import { FlightService } from './src/flights.mjs';
import { searchPlatforms } from './src/platforms.mjs';
import { TongchengService } from './src/tongcheng.mjs';
import { AccountChannels } from './src/account-channels.mjs';
import { QunarService } from './src/qunar.mjs';
import { citySummary, cities } from './src/cities.mjs';
import { AppError, chinaDate } from './src/domain.mjs';
import { PurchaseBatch, BatchError } from './src/purchase.mjs';

const root = dirname(fileURLToPath(import.meta.url));
export function createApp({ dataPath = join(root, 'data', 'state.json'), now = Date.now, railCollect, flightCollect, qunarCollect, tongchengCollect, purchaseRunner } = {}) {
  const store = new Store(dataPath), service = new TravelService(store, demoProvider, now), rail = new RailService(store, { now, collect: railCollect }), token = randomBytes(32).toString('hex');
  const flights = new FlightService(store, { now, collect: flightCollect });
  const qunar = new QunarService({ now, collect: qunarCollect });
  const tongcheng = new TongchengService({ now, collect: tongchengCollect });
  const accounts = new AccountChannels({ now });
  const savedPurchases = store.read().purchaseBatches ?? [];
  function savePurchase(record) {
    record = structuredClone(record);
    store.update(state => {
      const records = state.purchaseBatches ??= [];
      const index = records.findIndex(batch => batch.id === record.id);
      if (index === -1) records.push(record);
      else records[index] = record;
    });
    const index = savedPurchases.findIndex(batch => batch.id === record.id);
    if (index === -1) savedPurchases.push(record);
    else savedPurchases[index] = record;
  }
  const restorePurchase = record => new PurchaseBatch({ record: structuredClone(record), runner: purchaseRunner, now, save: savePurchase });
  let purchaseBatch = savedPurchases.length ? restorePurchase(savedPurchases.at(-1)) : null;
  const purchaseSnapshot = () => purchaseBatch ? purchaseBatch.snapshot() : { empty: true };
  async function purchaseBatchAction(name, body) {
    if (!purchaseBatch) throw new AppError('还没有购票批次；请先在购票清单确认并创建', 404);
    if ((body.planId !== undefined && body.planId !== purchaseBatch.id)
        || (body.index !== undefined && body.index !== purchaseBatch.current + 1)) {
      throw new AppError('购票批次或当前订单已变化，请刷新后核对', 409);
    }
    if (name === 'review') return await purchaseBatch.review();
    if (name === 'confirm') return await purchaseBatch.confirm();
    if (name === 'payment-done') return await purchaseBatch.paymentDone();
    const checkedOfficial = body.checkedOfficial === true && body.planId === purchaseBatch.id
      && body.index === purchaseBatch.current + 1;
    const result = await purchaseBatch.close({ checkedOfficial, orderId: body.orderId });
    return result;
  }
  const files = { '/': ['public/index.html', 'text/html'], '/app.mjs': ['public/app.mjs', 'text/javascript'], '/preferences.mjs': ['src/preferences.mjs', 'text/javascript'], '/style.css': ['public/style.css', 'text/css'], '/domain.mjs': ['src/domain.mjs', 'text/javascript'], '/cities.mjs': ['src/cities.mjs', 'text/javascript'], '/resources/cities.json': ['resources/cities.json', 'application/json'] };
  const server = http.createServer(async (req, res) => {
    const authority = `127.0.0.1:${server.address().port}`, origin = `http://${authority}`;
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'");
    function json(status, value) { res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' }); res.end(JSON.stringify(value)); }
    try {
      if (req.headers.host !== authority) throw new AppError('只接受本机 127.0.0.1 地址', 403);
      if (req.headers.origin && req.headers.origin !== origin) throw new AppError('不接受其他网页的请求', 403);
      const path = new URL(req.url, origin).pathname;
      if (req.method === 'GET') {
        if (path === '/api/cities') { json(200, { ...citySummary, cities }); return; }
        if (path === '/api/channels') { json(200, { channels: accounts.states() }); return; }
        if (path === '/api/bootstrap') { json(200, { token, defaultMode: 'real', provider: 'multi-platform', version: '0.6.0', capabilities: { rail: 'live-read-only', flights: 'fliggy-trial-reference-fares', access: 'not-connected', purchasing: 'reviewed-batch-browser-assistant' }, defaultDate: chinaDate(now() + 7 * 86400000) }); return; }
        if (path === '/api/health') { json(200, { ok: true, simulated: false, version: '0.6.0', purchasing: 'simulation-only' }); return; }
        if (path === '/api/state') { json(200, service.state()); return; }
        if (path === '/api/purchase/batch') { json(200, purchaseSnapshot()); return; }
        if (files[path]) { const [file, type] = files[path]; res.writeHead(200, { 'Content-Type': type + '; charset=utf-8' }); res.end(readFileSync(join(root, file))); return; }
        if (path === '/favicon.ico') { res.writeHead(204); res.end(); return; }
        throw new AppError('页面或接口不存在', 404);
      }
      if (!['POST', 'DELETE'].includes(req.method)) throw new AppError('请求方法不支持', 405);
      if (req.headers['x-local-token'] !== token) throw new AppError('本地会话已失效，请刷新页面', 403);
      let body = {};
      if (req.method === 'POST') {
        if (!req.headers['content-type']?.startsWith('application/json')) throw new AppError('仅接受 JSON', 415);
        const chunks = []; let size = 0;
        for await (const chunk of req) { size += chunk.length; if (size > 16384) throw new AppError('请求过大', 413); chunks.push(chunk); }
        try { body = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw new AppError('JSON 格式错误'); }
        if (!body || typeof body !== 'object' || Array.isArray(body)) throw new AppError('请求体必须是对象');
      }
      let result;
      if (body.mode !== undefined && !['real', 'demo'].includes(body.mode)) throw new AppError('数据模式无效');
      if (req.method === 'POST' && /^\/api\/channels\/(tuniu|variflight)\/(connect|disconnect|query)$/.test(path)) {
        const [, , , id, action] = path.split('/');
        if(action==='connect')result=await accounts.connect(id);
        else if(action==='disconnect'){await accounts.disconnect(id);result={ok:true};}
        else result=await accounts.query(id,body);
      }
      else if (req.method === 'POST' && path === '/api/purchase/batch') {
        if (!Array.isArray(body.tickets)) throw new AppError('确认清单格式无效', 400);
        if (purchaseBatch && purchaseBatch.idempotencyKey === body.idempotencyKey) {
          json(200, purchaseSnapshot()); return;
        }
        const previous = savedPurchases.find(record => record.idempotencyKey === body.idempotencyKey);
        if (previous) { json(200, restorePurchase(previous).snapshot()); return; }
        if (purchaseBatch?.recovered && purchaseBatch.status === 'completed') {
          throw new AppError('已恢复上次购票批次；请先在官网核对订单，再结束此批次', 409);
        }
        if (purchaseBatch && (purchaseBatch.busy || !['completed', 'stopped'].includes(purchaseBatch.status))) {
          throw new AppError('已有进行中的购票批次；请先完成或停止当前批次（可在购票清单查看）', 409);
        }
        try {
          const next = new PurchaseBatch({ tickets: body.tickets, idempotencyKey: body.idempotencyKey,
            runner: purchaseRunner, now, today: chinaDate(now()), save: savePurchase });
          savePurchase(next.record());
          purchaseBatch = next;
        } catch (error) {
          if (error instanceof BatchError) throw new AppError(error.message, error.status);
          throw error;
        }
        result = purchaseSnapshot();
      }
      else if (req.method === 'POST' && /^\/api\/purchase\/batch\/(review|confirm|payment-done|close)$/.test(path)) {
        try { result = await purchaseBatchAction(path.split('/')[4], body); }
        catch (error) {
          if (error instanceof BatchError) throw new AppError(error.message, error.status);
          throw error;
        }
      }
      else if (req.method === 'POST' && path === '/api/legs/verify') {
        if(body.mode!=='real'||!Array.isArray(body.types)||body.types.length!==1||!['train','flight'].includes(body.types[0]))throw new AppError('请选择一个真实铁路或机票路段');
        const input={...body,budget:100000,onlyAvailable:false};
        if(body.types[0]==='train')result=await rail.search(input);
        else {const value=await tongcheng.search(input);result={...value,flightQuotes:value.quotes,routes:[]};}
      }
      else if (req.method === 'POST' && path === '/api/search') result = body.mode === 'real' ? await searchPlatforms(body, { rail, flights, qunar, tongcheng, now }) : service.search(body);
      else if (req.method === 'POST' && path === '/api/quotes') { if (body.mode === 'real') throw new AppError('真实铁路数据目前只读，请到12306核对并购票', 409); result = service.quote(body); }
      else if (req.method === 'POST' && path === '/api/orders') result = service.createOrder(body);
      else if (req.method === 'POST' && /^\/api\/orders\/[\w-]+\/(confirm|cancel|fail)$/.test(path)) { const parts = path.split('/'); result = service.transition(parts[3], parts[4]); }
      else if (req.method === 'POST' && path === '/api/watches') result = service.addWatch(body);
      else if (req.method === 'POST' && path === '/api/watches/tick') result = service.tick();
      else if (req.method === 'POST' && path === '/api/rail/watches') result = await rail.addWatch(body);
      else if (req.method === 'POST' && path === '/api/rail/watches/refresh') result = await rail.refreshWatches();
      else if (req.method === 'POST' && /^\/api\/rail\/watches\/[\w-]+\/refresh$/.test(path)) result = await rail.refreshWatches(path.split('/')[4]);
      else if (req.method === 'POST' && path === '/api/flights/watches') result = await flights.addWatch(body);
      else if (req.method === 'POST' && /^\/api\/flights\/watches\/[\w-]+\/refresh$/.test(path)) result = await flights.refreshWatch(path.split('/')[4]);
      else if (req.method === 'DELETE' && /^\/api\/watches\/[\w-]+$/.test(path)) result = service.removeWatch(path.split('/')[3]);
      else throw new AppError('接口不存在', 404);
      json(200, result);
    } catch (error) {
      if (!(error instanceof AppError)) console.error('Local operation failed:', error.code || error.name);
      if (!res.headersSent) json(error.status || 500, { error: error instanceof AppError ? error.message : '本地保存或处理失败，本次操作未确认，请检查启动窗口', simulated: true });
      else res.end();
    }
  });
  server.requestTimeout = 30000;
  server.headersTimeout = 10000;
  server.once('close', () => {
    void accounts.close();
    void Promise.resolve().then(() => purchaseBatch?.runner?.close()).catch(() => {});
  });
  return server;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.TRAVEL_PORT || 4318);
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('TRAVEL_PORT 无效');
  const server = createApp({ dataPath: process.env.TRAVEL_DATA_PATH || join(root, 'data', 'state.json') });
  server.on('error', e => { console.error(e.code === 'EADDRINUSE' ? `端口 ${port} 已被占用；可设置 TRAVEL_PORT 后重试。` : e.message); process.exitCode = 1; });
  server.listen(port, '127.0.0.1', () => console.log(`大肥鱼行程规划 V0.6\n打开 http://127.0.0.1:${port}\n铁路 + 飞猪机票参考价；其他平台状态单独展示；无真实支付。停止服务可关闭此窗口或按 Ctrl+C。`));
  for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => server.close());
}
