"""Read-only railway queries using the existing UniScraper Fetcher.

No login, ordering, payment, captcha handling, or system network changes.
"""
import json
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

from city_catalog import resolve_city
BASE = 'https://kyfw.12306.cn'
INIT = BASE + '/otn/leftTicket/init'
SEATS = {
    '1': ('硬座', 29, 32), '2': ('软座', 24, 50),
    '3': ('硬卧', 28, 68), '4': ('软卧', 23, 85),
    '6': ('高级软卧', 21, 94), '9': ('商务座', 32, 96),
    'M': ('一等座', 31, 88), 'O': ('二等座', 30, 75),
    'W': ('无座', 26, 10),
}

def parse_rows(data, query, verified_prices=None):
    if data.get('status') is not True or not isinstance(data.get('data'), dict):
        raise ValueError('铁路来源没有返回有效查询结果')
    payload = data['data']
    rows = payload.get('result')
    names = payload.get('map', {})
    if not isinstance(rows, list) or not isinstance(names, dict):
        raise ValueError('铁路来源字段发生变化')
    routes, warnings = [], []
    fetched = datetime.now(timezone.utc).isoformat()
    for row in rows:
        if not isinstance(row, str):
            raise ValueError('铁路记录格式异常')
        fields = row.split('|')
        if len(fields) < 40 or not re.fullmatch(r'\d{2}:\d{2}', fields[8]) or not re.fullmatch(r'\d{2}:\d{2}', fields[9]) or not re.fullmatch(r'\d{2,3}:\d{2}', fields[10]):
            raise ValueError('铁路时刻字段发生变化，已停止解析')
        if not re.fullmatch(r'[A-Za-z0-9]+', fields[2]) or not re.fullmatch(r'[A-Z0-9]+', fields[3]):
            raise ValueError('铁路车次字段异常')
        hours, minutes = map(int, fields[10].split(':'))
        main = hours * 60 + minutes
        if main <= 0 or minutes > 59:
            raise ValueError('列车历时无效')
        start_h, start_m = map(int, fields[8].split(':'))
        end_h, end_m = map(int, fields[9].split(':'))
        if start_h > 23 or end_h > 23 or start_m > 59 or end_m > 59 or (start_h * 60 + start_m + main) % 1440 != end_h * 60 + end_m:
            raise ValueError('列车到发时间与历时不一致')
        encoded = fields[39]
        if not encoded or len(encoded) % 10:
            warnings.append(fields[3] + '未返回可解析票价，不参与排名')
            continue
        seen = set()
        for i in range(0, len(encoded), 10):
            part = encoded[i:i + 10]
            if not re.fullmatch(r'[A-Za-z0-9]\d{9}', part):
                warnings.append(fields[3] + '存在未知票价格式')
                continue
            code = 'W' if int(part[6:10]) >= 3000 else part[0]
            if code not in SEATS or code in seen:
                continue
            seen.add(code)
            label, index, comfort = SEATS[code]
            # This source encodes the price in units of 0.1 yuan.
            fare_cents = int(part[1:6]) * 10
            if verified_prices is not None:
                values = verified_prices.get(fields[2] + '|' + fields[16] + '|' + fields[17], {})
                key = {'W': 'WZ', 'M': 'M', 'O': 'O'}.get(code, 'A' + code)
                price = values.get(key)
                if not isinstance(price, str) or not re.fullmatch(r'[¥￥]\d+(?:\.\d{1,2})?', price):
                    warnings.append(fields[3] + label + '未取得单独核验票价，不参与排名')
                    continue
                from decimal import Decimal
                fare_cents = int(Decimal(price[1:]) * 100)
            if fare_cents <= 0:
                warnings.append(fields[3] + label + '票价缺失')
                continue
            count = fields[index]
            available = fields[11] == 'Y' and (count == '有' or (count.isdigit() and int(count) > 0))
            availability = 'available' if available else ('unavailable' if count in ('无', '0') else 'unknown')
            station_a, station_b = names.get(fields[6]), names.get(fields[7])
            if not station_a or not station_b:
                raise ValueError('未返回实际发到站名，不能生成可靠路线')
            routes.append({
                'id': 'rail:' + ':'.join([fields[2], fields[6], fields[7], code]),
                'type': 'train', 'name': fields[3] + ' · ' + label,
                'code': fields[3], 'trainNo': fields[2], 'seatCode': code,
                'fare': fare_cents / 100, 'fareCents': fare_cents, 'fee': 0,
                'access': 0, 'minutes': main, 'main': main, 'first': 0,
                'last': 0, 'buffer': 0, 'comfort': comfort, 'comfortEstimated': True,
                'dep': fields[8], 'arrivalTime': fields[9],
                'arrivalDay': (start_h * 60 + start_m + main) // 1440,
                'stationA': station_a, 'stationB': station_b, 'seat': label,
                'transfer': '直达列车', 'availability': availability,
                'remaining': count or '待核实', 'canBuy': fields[11] == 'Y',
                'simulated': False, 'scope': 'station-to-station',
                'accessKnown': False, 'source': '铁路12306网页查询',
                'sourceUrl': INIT, 'fetchedAt': fetched,
                'priceVerified': verified_prices is not None,
                'priceNote': '12306席别参考价；卧铺上下铺可能不同，以实际购票订单为准',
            })
    if rows and not routes:
        raise ValueError('有车次记录但票价无法可靠解析，请到12306核对')
    return {'routes': routes, 'warnings': list(dict.fromkeys(warnings)),
            'fetchedAt': fetched, 'sourceUrl': INIT, 'trainCount': len({r['code'] for r in routes})}

def run(query):
    start, end = resolve_city(query.get('from')), resolve_city(query.get('to'))
    if not start or not end or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', query.get('date', '')):
        raise ValueError('城市或日期不受支持')
    if not start['railCode'] or not end['railCode']:
        raise ValueError('该城市缺少已登记的铁路城市站码，可尝试机票；未套用邻近城市')
    scraper = Path(os.environ.get('UNISCRAPER_ROOT', str(Path.home() / 'dafeiyu-studio')))
    if not (scraper / 'uniscraper/core/http.py').is_file():
        raise ValueError('未找到已有 UniScraper，请配置 UNISCRAPER_ROOT')
    sys.path.insert(0, str(scraper))
    from uniscraper.core.http import Fetcher
    fetcher = Fetcher(timeout=7, retries=0, delay=1.2)
    cache = Path(os.environ.get('TRAVEL_CACHE_DIR', str(Path.home() / '.dafeiyu-travel' / 'cache')))
    cache.mkdir(parents=True, exist_ok=True)
    path_file = cache / 'query-path.json'
    path = None
    if path_file.exists():
        try:
            value = json.loads(path_file.read_text(encoding='utf-8'))
            if time.time() - value['at'] < 3600:
                path = value['path']
        except (ValueError, KeyError, TypeError):
            pass
    try:
        # A normal page visit obtains the session cookie used by its public query.
        initial = fetcher.fetch(INIT)
        if initial.status != 200:
            raise ValueError('铁路查询页面暂不可用')
        match = re.search(r"CLeftTicketUrl\s*=\s*'([^']+)'", initial.text)
        if match:
            path = match.group(1)
        if not path or not re.fullmatch(r'leftTicket/query[A-Za-z]*', path):
            raise ValueError('未识别铁路查询入口，未尝试其他地址')
        path_file.write_text(json.dumps({'at': time.time(), 'path': path}), encoding='utf-8')
        params = {'leftTicketDTO.train_date': query['date'],
                  'leftTicketDTO.from_station': start['railCode'],
                  'leftTicketDTO.to_station': end['railCode'], 'purpose_codes': 'ADULT'}
        response = fetcher.fetch(BASE + '/otn/' + path + '?' + urlencode(params), referer=INIT)
        if response.status != 200:
            raise ValueError('铁路查询返回 HTTP ' + str(response.status))
        try:
            payload = json.loads(response.content.decode('utf-8-sig'))
        except (ValueError, UnicodeError):
            raise ValueError('铁路来源返回非数据页面，可能需要人工核验；未使用模拟数据替代')
        if not isinstance(payload, dict) or payload.get('status') is not True or not isinstance(payload.get('data'), dict) or not isinstance(payload['data'].get('result'), list):
            raise ValueError('铁路来源没有返回有效查询记录')
        verified_prices = {}
        price_warnings = []
        raw_rows = payload.get('data', {}).get('result', []) if isinstance(payload.get('data'), dict) else []
        if start.get('railScope') == 'station' or end.get('railScope') == 'station':
            raw_rows = [row for row in raw_rows if len(row.split('|')) > 7 and
                (start.get('railScope') != 'station' or row.split('|')[6] == start['railCode']) and
                (end.get('railScope') != 'station' or row.split('|')[7] == end['railCode'])]
            payload['data']['result'] = raw_rows
            price_warnings.append('县级城市按已登记的同名车站查询，已排除上游同城其他车站')
        # Limit per-query work rather than issuing a large burst for every train.
        if len(raw_rows) > 6:
            payload['data']['result'] = raw_rows[:6]
            price_warnings.append('本次仅核验前6条列车区间的席别票价，非全量车次结果')
        for row in payload.get('data', {}).get('result', []):
            fields = row.split('|')
            if len(fields) < 40:
                continue
            price_params = {'train_no': fields[2], 'from_station_no': fields[16],
                            'to_station_no': fields[17], 'seat_types': fields[35],
                            'train_date': query['date']}
            try:
                price_response = fetcher.fetch(BASE + '/otn/leftTicket/queryTicketPrice?' + urlencode(price_params), referer=INIT)
                price_data = json.loads(price_response.content.decode('utf-8-sig'))
                if price_response.status == 200 and price_data.get('status') is True and isinstance(price_data.get('data'), dict):
                    verified_prices[fields[2] + '|' + fields[16] + '|' + fields[17]] = price_data['data']
                else:
                    price_warnings.append(fields[3] + '票价核验失败')
            except Exception:
                price_warnings.append(fields[3] + '票价核验连接失败')
        result = parse_rows(payload, query, verified_prices)
        result['warnings'].extend(price_warnings)
        result['rawTrainCount'] = len(raw_rows)
        result['collector'] = 'UniScraper Fetcher'
        return result
    finally:
        fetcher.session.close()

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps({'ok': True, **run(json.loads(sys.stdin.read()))}, ensure_ascii=False))
    except Exception as error:
        # Do not print request cookies, proxy values, account details or stack traces.
        message = str(error) if isinstance(error, ValueError) else '采集连接失败（' + type(error).__name__ + '），请稍后重试'
        print(json.dumps({'ok': False, 'error': message}, ensure_ascii=False))
        sys.exit(1)
