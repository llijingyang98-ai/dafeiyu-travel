"""Visible, session-only browser for user-assisted flight reference checks."""
import json
import queue
import re
import sys
import threading
from urllib.parse import urlsplit

DOMAINS = {'ctrip': 'ctrip.com', 'qunar-flight': 'qunar.com', 'hnair': 'hnair.com'}
HOME_PAGES = {'ctrip': 'https://m.ctrip.com/html5/flight/swift/index', 'qunar-flight': 'https://m.flight.qunar.com/h5/flight/', 'hnair': 'https://new.hnair.com/hainanair/ibe/common/flightSearch.do'}


from channel_links import channel_url


def official_url(value, channel):
    try:
        url = urlsplit(value)
        domain = DOMAINS[channel]
        return url.scheme == 'https' and not url.username and url.port in (None, 443) and (url.hostname == domain or url.hostname.endswith('.' + domain))
    except (KeyError, ValueError, AttributeError):
        return False


def read_reference(page, channel, query):
    if not official_url(page.url, channel):
        raise ValueError('当前不是该平台官方HTTPS页面，请回到官网航班列表。')
    if re.search(r'login|passport|payment|/orders?[/?.#]|passenger|traveler', page.url, re.I):
        raise ValueError('登录、乘机人和订单页面不读取，请打开航班列表。')
    text = page.locator('body').inner_text(timeout=5000)
    if 'whaleguard block' in text.lower() or text.strip().startswith(('403 Forbidden', 'Access Denied')):
        raise ValueError('平台仍拒绝访问；请手动核对，程序不把拦截页当报价。')
    # Read only visible flight snippets, never inputs, cookies, HTML or account storage.
    snippets = page.evaluate(r'''() => {
        const flight=/(?<![A-Z0-9])[A-Z0-9]{2} ?[0-9]{3,5}(?![0-9])/;
        const time=/(?:[01][0-9]|2[0-3]):[0-5][0-9]/g;
        const price=/[\u00a5\uffe5] *[0-9]/;
        const result=[];
        for(const leaf of [...document.querySelectorAll('span,div,p,td,strong')].slice(0,20000)) {
            if(leaf.children.length || !leaf.checkVisibility() || !flight.test(leaf.innerText||''))continue;
            let node=leaf;
            for(let level=0;node&&level<8;level++,node=node.parentElement){
                const text=(node.innerText||'').trim();
                if(text.length>1600)break;
                if(text.match(time)?.length>=2 && price.test(text)){
                    if(!result.includes(text))result.push(text);break;
                }
            }
            if(result.length>=100)break;
        }
        return result;
    }''')
    if not snippets:
        raise ValueError('没有读到含航班号、起降时刻和价格的可见记录；请先完成登录与实际查询。')
    return {'channel': channel, 'query': query, 'snippets': snippets, 'verified': False,
            'note': '官方网页可见摘录，尚未逐条核验线路、日期与税费，不加入报价排名或订单。'}


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def main():
    from playwright.sync_api import sync_playwright
    request = json.loads(sys.stdin.readline())
    channel, query, url = request['channel'], request['query'], request['url']
    if not official_url(url, channel):
        raise ValueError('平台地址未核实')
    commands = queue.Queue()
    def receive():
        try:
            for line in sys.stdin:
                try: commands.put(json.loads(line).get('command'))
                except (ValueError, AttributeError): pass
        finally:
            commands.put('close')
    threading.Thread(target=receive, daemon=True).start()
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel='msedge', headless=False)
        try:
            context = browser.new_context(locale='zh-CN')
            page = context.new_page()
            try: page.goto(HOME_PAGES[channel], wait_until='domcontentloaded', timeout=25000)
            except Exception: pass
            emit({'event': 'ready', 'message': '请本人在浏览器登录并查询该行程，再回App读取航班页。'})
            while browser.is_connected() and context.pages:
                page = context.pages[-1]
                try: command = commands.get_nowait()
                except queue.Empty: command = None
                if command == 'close': break
                if command == 'query':
                    try:
                        page.goto(url, wait_until='domcontentloaded', timeout=25000)
                        emit({'event': 'ready', 'message': '已打开所选行程入口；请核对页面城市日期，海航需手动填写行程。'})
                    except Exception: emit({'event': 'error', 'message': '查询页未能打开，请在官网登录后手动查询。'})
                if command == 'read':
                    try: emit({'event': 'reference', **read_reference(page, channel, query)})
                    except ValueError as error: emit({'event': 'error', 'message': str(error)})
                    except Exception: emit({'event': 'error', 'message': '页面读取未完成，请确认浏览器仍打开且已查询。'})
                try: page.wait_for_timeout(150)
                except Exception: break
        finally:
            browser.close()
            emit({'event': 'closed', 'message': '查询浏览器已关闭，本次登录会话已清除。'})


if __name__ == '__main__':
    try: main()
    except Exception:
        emit({'event': 'error', 'message': '网页查询助手未能启动，请检查Edge与电脑采集环境。'})
        sys.exit(1)
