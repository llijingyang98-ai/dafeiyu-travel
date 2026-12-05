"""Desktop counterpart of the Android region/candidate planners; no invented fares."""
from urllib.parse import urlencode, urlsplit
from datetime import date
import math
from region_picker import resolve_region

FLIGHT_HUBS = set('北京 上海 广州 成都 深圳 昆明 西安 重庆 乌鲁木齐 哈尔滨 天津 石家庄 太原 呼和浩特 大连 沈阳 长春 杭州 厦门 南京 青岛 福州 济南 南昌 温州 宁波 合肥 南宁 桂林 海口 三亚 郑州 武汉 长沙 贵阳 拉萨 兰州 西宁 银川'.split())
RAIL_HUBS = '广州 长沙 郑州 武汉 上海 北京 西安 成都 南昌 南京 杭州 合肥'.split()


def valid_departure(value, today):
    try:return isinstance(value,str) and date.fromisoformat(value).isoformat()==value and date.fromisoformat(value)>=today
    except ValueError:return False


def validate_purchase_drafts(rows):
    error='购票清单格式异常，旧记录未覆盖。'
    if not isinstance(rows,list):raise ValueError(error)
    seen=set()
    for item in rows:
        if not isinstance(item,dict) or not isinstance(item.get('id'),str) or not item['id'] or item['id'] in seen:raise ValueError(error)
        seen.add(item['id'])
        q,r=item.get('query'),item.get('route')
        if not isinstance(q,dict) or not isinstance(r,dict) or item.get('state') not in ['draft','submission_attempted','uncertain','awaiting_payment']:raise ValueError(error)
        if any(not isinstance(q.get(k),str) or not q[k] for k in ['from','to','date']) or q.get('mode')!='real':raise ValueError(error)
        budget=q.get('budget')
        if type(budget) not in [int,float] or not 0<budget<=100000 or not math.isfinite(budget):raise ValueError(error)
        weights=q.get('weights',[30,40,30]);types=q.get('types',['train','flight'])
        if not isinstance(weights,list) or len(weights)!=3 or any(type(w) not in [int,float] or not 0<=w<=100 or not math.isfinite(w) for w in weights):raise ValueError(error)
        if not isinstance(types,list) or not types or any(t not in ['train','flight'] for t in types):raise ValueError(error)
        if not allowed_url(item.get('url')):raise ValueError(error)
        if r.get('simulated') is not False or r.get('type') not in ['train','flight'] or not isinstance(r.get('id'),str) or not r['id']:raise ValueError(error)
        if r['type']=='train' and any(not isinstance(r.get(k),str) or not r[k] for k in ['code','stationA','stationB','seat','dep']):raise ValueError(error)
        if r['type']=='train':
            for key in ['fare','fee','access']:
                amount=r.get(key)
                if type(amount) not in [int,float] or not 0<=amount<=100000 or not math.isfinite(amount) or (key=='fare' and amount==0):raise ValueError(error)
        else:
            offers=r.get('offers')
            if not isinstance(offers,list) or not offers or any(not isinstance(o,dict) or type(o.get('fareCents')) is not int or not 0<o['fareCents']<=10000000 for o in offers):raise ValueError(error)
        if 'orderId' in item and (not isinstance(item['orderId'],str) or not item['orderId'] or len(item['orderId'])>64):raise ValueError(error)
    return rows


def allowed_url(value):
    try:
        uri = urlsplit(value)
        return uri.scheme == 'https' and not uri.username and uri.port in (None, 443) and any(
            uri.hostname == d or (uri.hostname or '').endswith('.' + d)
            for d in ['12306.cn', 'fliggy.com', 'qunar.com', 'amap.com', 'ctrip.com', 'ly.com', 'hnair.com'])
    except (ValueError, TypeError): return False


def flight_url(a, b, day):
    return 'https://m.flight.qunar.com/ncs/page/flightlist?' + urlencode(dict(depCity=a, arrCity=b, goDate=day, child=0, baby=0, cabinType=0))


def rail_url(a, b, day):
    return 'https://kyfw.12306.cn/otn/leftTicket/init?' + urlencode(dict(linktypeid='dc', fs=f"{a.get('railName') or a['name']},{a.get('railCode') or ''}", ts=f"{b.get('railName') or b['name']},{b.get('railCode') or ''}", date=day, flag='N,N,Y'))


def region_entries(regions, scope, cities):
    out, seen = [], set()
    province, city, county = (scope.get(k, '') for k in ['province', 'city', 'county'])
    def add(name, code, context):
        if name in ['市辖区', '县'] or '直辖县级行政' in name or code in seen: return
        seen.add(code)
        resolved = resolve_region(cities, name, province)
        out.append(dict(name=name, regionCode=code, context=context, city=resolved, queryable=bool(resolved)))
    if county:
        add(county, city + '|' + county, city)
        return out
    for p in regions:
        if p['name'] != province: continue
        if not city and resolve_region(cities, province, province): add(province, p['code'], province)
        for c in p.get('children', []):
            if city and c['name'] != city: continue
            add(c['name'], c['code'], province)
            for x in c.get('children', []): add(x['name'], x['code'], c['name'])
    return out


def journey_candidates(cities, a, b, day, types):
    out = []
    def leg(kind, start, end):
        url = rail_url(start, end, day) if kind == 'train' else flight_url(start['name'], end['name'], day) if kind == 'flight' else 'https://uri.amap.com/search?' + urlencode(dict(keyword=end['name'], src='dafeiyu', callnative=1))
        return dict(type=kind, **{'from': start['name'], 'to': end['name']}, date=day, url=url, state='unverified')
    def add(title, *legs): out.append(dict(title=title, legs=list(legs), state='unverified'))
    def airports(endpoint):
        return [c for c in cities if c['name'] in FLIGHT_HUBS and c.get('cityCode') and
                (c['id'] == endpoint['id'] or endpoint.get('province') and c.get('province') == endpoint['province'])]
    if 'flight' in types:
        if a.get('cityCode') and b.get('cityCode'): add('飞机平台查询（待核验）', leg('flight', a, b))
        for x in airports(a):
            for y in airports(b):
                if x['id'] != y['id']: add('接驳 + 飞机 + 接驳', leg('ground', a, x), leg('flight', x, y), leg('ground', y, b))
        if 'train' in types and a.get('cityCode') and b.get('railCode'):
            for y in airports(b):
                if y['id'] != b['id']: add('飞机 + 机场至车站接驳 + 火车', leg('flight', a, y), leg('ground', y, y), leg('train', y, b))
        if 'train' in types and b.get('cityCode') and a.get('railCode'):
            for x in airports(a):
                if x['id'] != a['id']: add('火车 + 车站至机场接驳 + 飞机', leg('train', a, x), leg('ground', x, x), leg('flight', x, b))
    if 'train' in types and a.get('railCode') and b.get('railCode'):
        for name in RAIL_HUBS:
            hub = next((c for c in cities if c['name'] == name), None)
            if hub and hub['id'] not in (a['id'], b['id']): add('火车中转 · 经' + name, leg('train', a, hub), leg('ground', hub, hub), leg('train', hub, b))
    return out
