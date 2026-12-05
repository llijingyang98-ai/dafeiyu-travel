import http from 'node:http';
import { networkInterfaces } from 'node:os';
import { randomBytes, timingSafeEqual } from 'node:crypto';
import { createInterface } from 'node:readline';
import { resolve, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createApp } from '../server.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
export function lanAddresses() {
  return Object.values(networkInterfaces()).flat().filter(v => v.family === 'IPv4' && !v.internal && /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(v.address)).map(v => v.address);
}
export async function createBridge(localUrl, { port = 0, host = '0.0.0.0' } = {}) {
  const pairing = randomBytes(24).toString('base64url');
  const bootstrapRes = await fetch(localUrl + '/api/bootstrap');
  const bootstrap = await bootstrapRes.json();
  const bridge = http.createServer(async (req, res) => {
    const send = (status, data) => { res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' }); res.end(JSON.stringify(data)); };
    const supplied = Buffer.from(req.headers.authorization || '');
    const expected = Buffer.from('Bearer ' + pairing);
    if (req.headers.origin || supplied.length !== expected.length || !timingSafeEqual(supplied, expected)) return send(401, { error: '连接未授权，请检查电脑当前配对码' });
    if (!req.url?.startsWith('/api/') || req.url.includes('?') || !['GET', 'POST', 'DELETE'].includes(req.method)) return send(404, { error: '接口不存在' });
    if (req.url.startsWith('/api/channels')) return send(403, { error: '账号授权和额度查询请在电脑本机操作' });
    try {
      const chunks = []; let size = 0;
      for await (const chunk of req) { size += chunk.length; if (size > 16384) return send(413, { error: '请求过大' }); chunks.push(chunk); }
      const response = await fetch(localUrl + req.url, {
        method: req.method, headers: { 'Content-Type': 'application/json', 'X-Local-Token': bootstrap.token },
        body: req.method === 'POST' ? Buffer.concat(chunks) : undefined,
        signal: AbortSignal.timeout(55000), redirect: 'error',
      });
      const data = await response.json();
      if (req.url === '/api/bootstrap') delete data.token;
      send(response.status, data);
    } catch { send(502, { error: '电脑采集服务暂不可用，请在电脑端检查' }); }
  });
  bridge.requestTimeout = 60000;
  bridge.headersTimeout = 10000;
  await new Promise((ok, fail) => { bridge.once('error', fail); bridge.listen(port, host, ok); });
  return { bridge, pairing, port: bridge.address().port };
}

export async function startHost() {
  const server = createApp({ dataPath: process.env.TRAVEL_DATA_PATH || join(root, 'data', 'state.json') });
  await new Promise((ok, fail) => { server.once('error', fail); server.listen(0, '127.0.0.1', ok); });
  const localUrl = `http://127.0.0.1:${server.address().port}`;
  const emit = value => process.stdout.write(JSON.stringify(value) + '\n');
  emit({ event: 'ready', url: localUrl });
  let shared;
  const commands = createInterface({ input: process.stdin });
  for await (const line of commands) {
    try {
      const command = JSON.parse(line).command;
      if (command === 'share') {
        if (!shared) shared = await createBridge(localUrl, { port: 4319 });
        emit({ event: 'sharing', pairing: shared.pairing, addresses: lanAddresses().map(ip => `http://${ip}:${shared.port}`) });
      } else if (command === 'unshare') {
        if (shared) { shared.bridge.closeAllConnections(); await new Promise(ok => shared.bridge.close(ok)); shared = null; }
        emit({ event: 'unshared' });
      } else if (command === 'quit') break;
    } catch (error) { emit({ event: 'error', message: error.code === 'EADDRINUSE' ? '手机共享端口4319已被占用，请关闭另一份 App 后重试' : '手机共享未能启动，请重试 [调试]' + (error && error.message ? error.message + ' | code=' + (error.code||'') + ' | cause=' + (error.cause ? (error.cause.message||error.cause.code||'') : '') : String(error)) }); }
  }
  shared?.bridge.closeAllConnections(); shared?.bridge.close();
  server.closeAllConnections(); server.close();
}
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  startHost().catch(() => { process.stdout.write(JSON.stringify({ event: 'error', message: '本地服务启动失败，请检查数据文件和运行环境' }) + '\n'); process.exitCode = 1; });
}
