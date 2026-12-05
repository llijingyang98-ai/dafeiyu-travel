import { resolveCity, railQueryUrl } from './cities.mjs';
import { tongchengUrl } from './tongcheng.mjs';
export function platformEntries(query) {
  const a = resolveCity(query.from), b = resolveCity(query.to);
  const from = a?.cityCode?.toLowerCase(), to = b?.cityCode?.toLowerCase();
  const qunar = new URL('https://m.flight.qunar.com/ncs/page/flightlist');
  qunar.search = new URLSearchParams({ depCity: query.from, arrCity: query.to, goDate: query.date, from: 'touch_index_search', child: '0', baby: '0', cabinType: '0' });
  return [
    { id: 'rail', name: '铁路12306', kind: 'train', state: 'ready', label: '可查询', detail: 'UniScraper网页查询与单独票价核验；实际发到站以结果为准', url: railQueryUrl(query.from, query.to, query.date) },
    { id: 'fliggy', name: '飞猪 FlyAI', kind: 'flight', state: 'ready', label: '可查询 · 体验额度', detail: '官方工具；返回航班与页面参考价，税费等条件仍需核对', url: 'https://flyai.open.fliggy.com/' },
    { id: 'ctrip', name: '携程', kind: 'flight', state: 'blocked', label: '受限 · 无报价', detail: '2026-11-15：UniScraper和普通浏览器均返回HTTP 432；网页登录账号不等于开放接口授权', url: from && to ? `https://flights.ctrip.com/online/list/oneway-${from}-${to}?depdate=${encodeURIComponent(query.date)}` : 'https://flights.ctrip.com/' },
    { id: 'qunar', name: '去哪儿', kind: 'train', state: 'ready', label: '铁路网页快照可查', detail: '已找到带日期、更新时间和席别价格的铁路页；机票状态单独显示', url: 'https://train.qunar.com/' },
    { id: 'tongcheng', name: '同程旅行', kind: 'flight', state: 'ready', label: '网页航班起价可查', detail: '普通浏览器读取指定城市和日期的公开航班；机场代码与日期逐条核对，税费未知', url: tongchengUrl(query) },
    { id: 'tuniu', name: '途牛', kind: 'flight', state: 'authorization-required', label: '需要网页登录授权', detail: '官方 MCP OAuth；登录账号后仍需本人授权，未授权不调用报价工具', url: 'https://open.tuniu.com/mcp/docs/' },
    { id: 'variflight', name: '飞常准', kind: 'flight', state: 'authorization-required', label: '需要网页登录授权', detail: '官方 MCP OAuth；报价查询消耗账户额度，请在账号渠道页手动查询', url: 'https://ai.variflight.com/docs/aviation' },
    { id: 'qunar-flight', name: '去哪儿机票', kind: 'flight', state: 'entry-only', label: '手机网页 / 可见浏览器核对', detail: '2026-11-15：桌面官网提示网页版机票服务停止；已找到手机查询页，但本次接口ret=false、code=-1。可使用网页核对助手本人登录，尚无已核验报价', url: qunar.href },
    { id: 'hnair', name: '海南航空官网', kind: 'flight', state: 'entry-only', label: '订票页可访问 / 待核验报价', detail: '2026-11-15：独立订票站与手机站均可访问；已接入网页核对助手，需本人选择实际行程；未取得已核验的航班报价', url: 'https://new.hnair.com/hainanair/ibe/common/flightSearch.do' },
  ];
}

export async function searchPlatforms(input, { rail, flights, qunar, tongcheng, now = Date.now }) {
  const { validateQuery, rankRoutes } = await import('./domain.mjs');
  const query = validateQuery(input, now()); rankRoutes([], query, input);
  const types = input.types || ['train', 'flight'];
  const sources = platformEntries(query), tasks = [
    types.includes('train') ? rail.search(input) : Promise.resolve(null),
    types.includes('flight') ? flights.search(input) : Promise.resolve(null),
    types.includes('train') && qunar ? qunar.search(input) : Promise.resolve(null),
    types.includes('flight') && tongcheng ? tongcheng.search(input) : Promise.resolve(null),
  ];
  const results = await Promise.allSettled(tasks), warnings = [], dates = [];
  let routes = [], flightQuotes = [], qunarReferences = [], trainCount = 0, platformHint = '';
  results.forEach((result, index) => {
    const source = sources.find(s => s.id === ['rail', 'fliggy', 'qunar', 'tongcheng'][index]);
    if (result.status === 'rejected') { source.state = 'error'; source.label = '本次查询失败'; source.detail = result.reason instanceof Error ? result.reason.message : '来源暂不可用'; warnings.push(source.name + '：' + source.detail); return; }
    const value = result.value;
    if (!value) { source.state = 'disabled'; source.label = '本次未查询'; return; }
    source.state = 'live'; source.label = value.cached ? '60秒缓存快照' : '本次已返回数据'; source.fetchedAt = value.fetchedAt; source.cached = value.cached;
    dates.push(Date.parse(value.fetchedAt)); warnings.push(...(value.warnings || []).filter(w => !w.includes('国内机票尚未接通')));
    if (index === 0) { routes = value.routes; trainCount = value.trainCount; source.count = value.routes.length; }
    else if (index === 1 || index === 3) { const quotes = input.onlyAvailable ? value.quotes.filter(q => q.availability === 'available') : value.quotes; flightQuotes.push(...quotes); if(index===1)platformHint = value.platformHint; source.count = quotes.length; }
    else { qunarReferences = value.references; source.count = value.references.length; source.sourceUpdatedAt = value.sourceUpdatedAt; source.url = value.sourceUrl || source.url; source.label = '铁路参考快照 · 非实时订单价'; }
  });
  const fetched = dates.length ? Math.min(...dates) : now();
  return { query: { ...query, mode: 'real' }, routes, flightQuotes, qunarReferences, trainCount, sources, warnings, platformHint, provider: 'multi-platform', simulated: false,
    fetchedAt: new Date(fetched).toISOString(), expiresAt: dates.length ? fetched + 60000 : null, allFailed: !dates.length && types.length > 0,
    cached: dates.length > 0 && sources.filter(s => s.state === 'live').every(s => s.cached), comparisonNote: '机票税费与接驳条件不全，单独展示，不冒充全程含税总价。' };
}
