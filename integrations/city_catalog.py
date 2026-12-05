"""Shared generated catalogue; never guess station codes or route slugs."""
import json
from pathlib import Path

CATALOGUE = json.loads((Path(__file__).resolve().parents[1] / 'resources/cities.json').read_text(encoding='utf-8'))
CITIES = {c['name']: c for c in CATALOGUE['cities']}

def resolve_city(value):
    if not isinstance(value, str) or len(value) > 80:
        return None
    value = value.strip()
    if value in CITIES:
        return CITIES[value]
    matches = [c for c in CITIES.values() if value in c['aliases']]
    return matches[0] if len(matches) == 1 else None

def city_matches(value, expected):
    city = resolve_city(expected)
    if not city:
        return False
    other = resolve_city(value)
    return bool(other and other['id'] == city['id']) or value in city['aliases']

def qunar_url(query):
    a, b = resolve_city(query.get('from')), resolve_city(query.get('to'))
    if not a or not b:
        raise ValueError('城市不在当前目录，请从城市列表选择')
    if not a['slug'] or not b['slug']:
        raise ValueError('该城市缺少已核对的去哪儿路径拼音，未猜测链接')
    return 'https://train.qunar.com/train/tickets/' + a['slug'] + '-to-' + b['slug'] + '/' + query['date']
