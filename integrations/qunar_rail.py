"""Read Qunar's explicitly dated public rail snapshot through UniScraper."""
import json
import os
from pathlib import Path
import re
import sys
from datetime import datetime, timezone, timedelta
from decimal import Decimal

from city_catalog import resolve_city, city_matches, qunar_url
TZ = timezone(timedelta(hours=8))

def parse_snapshot(html, query, now=None):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, 'html.parser')
    try:
        meta = json.loads(soup.find('script', id='pageDataJSON').get_text())
        trains = json.loads(soup.find('script', id='pageData').get_text())['trains']
    except (AttributeError, ValueError, KeyError, TypeError):
        raise ValueError('去哪儿日期页缺少结构化铁路快照')
    if meta.get('travelDate') != query['date'] or not city_matches(meta.get('route', {}).get('fromCity'), query['from']) or not city_matches(meta.get('route', {}).get('toCity'), query['to']):
        raise ValueError('去哪儿页面的日期或城市与请求不一致')
    try:
        raw = meta['freshness']['updatedAtIso']
        updated = datetime.fromisoformat(raw)
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=TZ)
    except (KeyError, ValueError, TypeError):
        raise ValueError('去哪儿快照没有可核验的更新时间')
    now = now or datetime.now(TZ)
    age = (now - updated).total_seconds()
    if age < -120 or age > 1200:
        raise ValueError('去哪儿网页快照时间异常或超过20分钟，未作为当前参考展示')
    if trains.get('encoding') != 'tuple_v1':
        raise ValueError('去哪儿车次编码格式发生变化')
    fields, seat_fields = trains.get('fields', []), trains.get('seatFields', [])
    required = {'no', 'departStation', 'arriveStation', 'depart', 'arrive', 'seatStart', 'seatLen'}
    if not required.issubset(fields) or not {'name', 'price', 'stockText'}.issubset(seat_fields):
        raise ValueError('去哪儿车次或席别字段发生变化')
    rows, seats = trains.get('data'), trains.get('seatData')
    if not isinstance(rows, list) or not isinstance(seats, list) or len(rows) > 100 or len(seats) > 2000:
        raise ValueError('去哪儿快照记录格式或数量异常')
    url = qunar_url(query)
    references = []
    start_city, end_city = resolve_city(query['from']), resolve_city(query['to'])
    eligible_count = 0
    for raw_row in rows:
        if not isinstance(raw_row, list) or len(raw_row) != len(fields):
            raise ValueError('去哪儿车次记录格式不符')
        row = dict(zip(fields, raw_row))
        if not isinstance(row['depart'], str) or row['depart'][:10] != query['date'] or not re.fullmatch(r'[A-Z0-9]+', str(row['no'])):
            raise ValueError('去哪儿记录的车次或发车日期不符')
        if start_city.get('railScope') == 'station' and row['departStation'] != start_city['railName']:
            continue
        if end_city.get('railScope') == 'station' and row['arriveStation'] != end_city['railName']:
            continue
        eligible_count += 1
        start, length = row['seatStart'], row['seatLen']
        if type(start) is not int or type(length) is not int or start < 0 or length < 0 or start + length > len(seats):
            raise ValueError('去哪儿席别索引异常')
        for raw_seat in seats[start:start + length]:
            seat = dict(zip(seat_fields, raw_seat))
            value = str(seat.get('price', ''))
            if not re.fullmatch(r'\d+(?:\.\d{1,2})?', value):
                continue
            cents = int(Decimal(value) * 100)
            if not 0 < cents <= 10000000:
                continue
            references.append({'trainNo': row['no'], 'stationA': row['departStation'], 'stationB': row['arriveStation'],
                'departAt': row['depart'], 'arriveAt': row['arrive'], 'date': query['date'], 'seat': seat['name'],
                'fareCents': cents, 'remaining': str(seat.get('stockText', '待核实')), 'sourceId': 'qunar', 'source': '去哪儿铁路网页快照',
                'sourceUrl': url, 'sourceUpdatedAt': updated.isoformat(), 'fetchedAt': now.isoformat(), 'simulated': False,
                'comparable': False, 'priceBasis': '网页快照参考价，服务费及实际可订条件未核验'})
    if eligible_count and not references:
        raise ValueError('去哪儿有车次但没有可验证的席别票价')
    return {'references': references, 'sourceUpdatedAt': updated.isoformat(), 'fetchedAt': now.isoformat(), 'trainCount': len(rows),
        'sourceUrl': url, 'warnings': ['去哪儿为定时更新的铁路网页快照，余票及最终订单价需到平台核对，不用于自动下单。']}

def run(query):
    if not resolve_city(query.get('from')) or not resolve_city(query.get('to')) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', query.get('date', '')):
        raise ValueError('去哪儿查询参数无效')
    root = Path(os.environ.get('UNISCRAPER_ROOT', str(Path.home() / 'dafeiyu-studio')))
    sys.path.insert(0, str(root))
    from uniscraper.core.http import Fetcher
    fetcher = Fetcher(timeout=10, retries=0, delay=1.2)
    url = qunar_url(query)
    try:
        response = fetcher.fetch(url)
        if response.status != 200:
            raise ValueError('去哪儿铁路快照返回HTTP ' + str(response.status))
        return parse_snapshot(response.text, query)
    finally:
        fetcher.session.close()

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps({'ok': True, **run(json.loads(sys.stdin.read()))}, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'ok': False, 'error': str(error) if isinstance(error, ValueError) else '去哪儿快照采集失败（' + type(error).__name__ + '）'}, ensure_ascii=False))
        sys.exit(1)
