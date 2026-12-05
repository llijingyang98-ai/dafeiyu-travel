"""Official query links with explicit city/date parameters."""
from urllib.parse import urlencode


def channel_url(channel, query, cities):
    city = lambda side: next((c for c in cities if c['name'] == query[side]), {})
    if channel == 'hnair':
        return 'https://new.hnair.com/hainanair/ibe/common/flightSearch.do'
    if channel == 'qunar-flight':
        return 'https://m.flight.qunar.com/ncs/page/flightlist?' + urlencode(dict(depCity=query['from'], arrCity=query['to'], goDate=query['date'], child=0, baby=0, cabinType=0, **{'from': 'touch_index_search'}))
    a, b = city('from'), city('to')
    if not a.get('cityCode') or not b.get('cityCode'):
        return 'https://m.ctrip.com/html5/flight/swift/index'
    return 'https://m.ctrip.com/html5/flight/taro/first?' + urlencode(dict(tripType='ONE_WAY', dcity=a['cityCode'], dcityName=query['from'], acity=b['cityCode'], acityName=query['to'], ddate=query['date'], cabin='ECONOMY', **{'from': 'inner'}))

