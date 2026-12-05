import { validateQuery, normalizeWeights, chinaDate } from './domain.mjs';
export const PREFERENCE_KEY = 'dafeiyu.travel.preferences.v1';

function checked(value, defaultDate, now) {
  if (!value || value.version !== 1 || !['real', 'demo'].includes(value.mode)) return null;
  const date = typeof value.date === 'string' && value.date < chinaDate(now) ? defaultDate : value.date;
  const query = validateQuery({ ...value, date }, now);
  normalizeWeights(value.weights);
  if (!Array.isArray(value.types) || value.types.some(t => !['train', 'flight'].includes(t)) || typeof value.availableFirst !== 'boolean' || typeof value.onlyAvailable !== 'boolean') return null;
  return { version: 1, ...query, mode: value.mode, weights: [...value.weights], types: [...new Set(value.types)], availableFirst: value.availableFirst, onlyAvailable: value.onlyAvailable };
}
export function readPreferences(defaultDate, storage, now = Date.now()) {
  try { const raw = (storage || globalThis.localStorage).getItem(PREFERENCE_KEY); return raw && raw.length <= 4096 ? checked(JSON.parse(raw), defaultDate, now) : null; } catch { return null; }
}
export function writePreferences(value, storage, now = Date.now()) {
  try { const safe = checked({ ...value, version: 1 }, value.date, now); if (!safe) return false; (storage || globalThis.localStorage).setItem(PREFERENCE_KEY, JSON.stringify(safe)); return true; } catch { return false; }
}
