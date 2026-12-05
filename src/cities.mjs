import catalogue from '../resources/cities.json' with { type: 'json' };

export const cities = catalogue.cities;
export const citySummary = { count: cities.length, railCities: cities.filter(c => c.railCode).length, airportReferenceCities: cities.filter(c => c.cityCode).length, stationCount: catalogue.stationCount, builtAt: catalogue.builtAt, scope: catalogue.scope };
function key(value) {
  const text = String(value).normalize('NFKC').trim().toLowerCase();
  return /^[a-zü'\s-]+$/.test(text) ? text.replace(/[\s'-]/g, '').replaceAll('ü', 'v') : text;
}
const canonical = new Map(cities.map(c => [key(c.name), c]));
const byId = new Map(cities.map(c => [c.id, c]));
const aliases = new Map();
for (const city of cities) for (const name of [...city.aliases, city.cityCode, ...city.airportCodes].filter(Boolean)) {
  const k = key(name), matches = aliases.get(k) || [];
  if (!matches.includes(city)) matches.push(city);
  aliases.set(k, matches);
}
export function resolveCity(value) {
  if (typeof value !== 'string' || value.length > 80) return null;
  const k = key(value);
  if (canonical.has(k)) return canonical.get(k);
  if (byId.has(value)) return byId.get(value);
  const matches = aliases.get(k);
  return matches?.length === 1 ? matches[0] : null;
}
export function flightCityMatches(value, segment, prefix) {
  const city = resolveCity(value);
  if (!city) return false;
  const returnedCity = resolveCity(segment[prefix + 'CityCode']);
  if (returnedCity && returnedCity.id !== city.id) return false;
  const name = segment[prefix + 'CityName'];
  // A conflicting explicit city name must not be accepted just because a code matches.
  if (typeof name === 'string' && name.trim()) return resolveCity(name)?.id === city.id || city.aliases.some(a => key(a) === key(name));
  const accepted = new Set([city.cityCode, ...city.airportCodes].filter(Boolean));
  return accepted.has(segment[prefix + 'CityCode']) || accepted.has(segment[prefix + 'StationCode']);
}
export function railQueryUrl(from, to, date) {
  const a = resolveCity(from), b = resolveCity(to);
  const url = new URL('https://kyfw.12306.cn/otn/leftTicket/init');
  if (a?.railCode && b?.railCode) url.search = new URLSearchParams({ linktypeid: 'dc', fs: a.railName + ',' + a.railCode, ts: b.railName + ',' + b.railCode, date, flag: 'N,N,Y' });
  return url.href;
}
