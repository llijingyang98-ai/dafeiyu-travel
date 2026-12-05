import { existsSync, mkdirSync, readFileSync, writeFileSync, renameSync, openSync, fsyncSync, closeSync, rmSync } from 'node:fs';
import { dirname } from 'node:path';
export function replaceFile(source, target, rename = renameSync) {
  for (let attempt = 0; ; attempt++) {
    try { rename(source, target); return; }
    catch (error) {
      if (attempt >= 3 || !['EPERM', 'EBUSY', 'EACCES'].includes(error.code)) throw error;
      // Windows can briefly deny replacement while another process inspects the file.
      // Keep the original file intact; a bounded retry never unlinks the destination.
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 25 * (attempt + 1));
    }
  }
}
export class Store {
  constructor(path) {
    this.path = path;
    mkdirSync(dirname(path), { recursive: true });
    this.state = existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')) : { version: 1, watches: [], orders: [], quotes: [] };
    if (this.state.version !== 1 || !['watches', 'orders', 'quotes'].every(k => Array.isArray(this.state[k]))) throw new Error('本地数据格式异常；请保留文件并检查，不会自动覆盖');
  }
  read() { return structuredClone(this.state); }
  update(fn) {
    const next = this.read(), result = fn(next), temp = this.path + '.tmp';
    try {
      writeFileSync(temp, JSON.stringify(next, null, 2), { mode: 0o600 });
      const fd = openSync(temp, 'r+');
      try { fsyncSync(fd); } finally { closeSync(fd); }
      replaceFile(temp, this.path);
      this.state = next;
      return structuredClone(result);
    } catch (error) { rmSync(temp, { force: true }); throw error; }
  }
}
