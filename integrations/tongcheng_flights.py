"""Read the ordinary public itinerary page; never replay its private requests."""
import json
import sys
from urllib.parse import urlencode, urlparse


def collect(query):
    from playwright.sync_api import sync_playwright
    url = 'https://www.ly.com/flights/itinerary/oneway/' + query['fromCode'] + '-' + query['toCode'] + '?' + urlencode(dict(date=query['date'], **{'from': query['from'], 'to': query['to']}, childticket='0,0'))
    records = []
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel='msedge', headless=True)
        try:
            page = browser.new_page(locale='zh-CN')
            def response_received(response):
                if urlparse(response.url).netloc != 'www.ly.com' or urlparse(response.url).path != '/flights/api/getflightlist':
                    return
                try:
                    request = response.request.post_data_json
                    if (request.get('Departure'), request.get('Arrival'), request.get('DepartureDate')) != (query['fromCode'], query['toCode'], query['date']):
                        return
                    data = response.json()
                    if data.get('resCode') == 0:
                        records.extend(data.get('body', {}).get('FlightInfoSimpleList', []))
                except (ValueError, TypeError, AttributeError):
                    pass
            page.on('response', response_received)
            response = page.goto(url, wait_until='domcontentloaded', timeout=25000)
            if not response or response.status != 200:
                raise ValueError('同程网页访问受限，未取得航班报价')
            page.wait_for_timeout(4500)
            # Initial server-rendered rows also live in the public Nuxt state.
            initial = page.evaluate('''() => {
                const found=[]; const seen=new Set();
                function walk(x, depth) {
                    if (!x || typeof x!=='object' || seen.has(x) || depth>12) return;
                    seen.add(x);
                    if (Array.isArray(x)) { if(x.length && x[0]?.flightNo && x[0]?.flyOffTime) found.push(...x); else x.forEach(v=>walk(v,depth+1)); }
                    else Object.values(x).forEach(v=>walk(v,depth+1));
                }
                walk(window.__NUXT__,0); return found;
            }''')
            records.extend(initial)
            if not records:
                raise ValueError('同程未返回可核验的结构化航班；可能需要登录或网页已变化')
            return dict(ok=True, rows=records, sourceUrl=url)
        finally:
            browser.close()


if __name__ == '__main__':
    try:
        print(json.dumps(collect(json.load(sys.stdin)), ensure_ascii=False))
    except Exception:
        print(json.dumps(dict(ok=False, error='同程网页查询未完成；请打开官方入口核对，稍后重试'), ensure_ascii=False))
        sys.exit(1)
