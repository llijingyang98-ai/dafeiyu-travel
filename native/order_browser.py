"""Visible 12306 browser assistant. Manual login, reviewed submission, no payment automation."""
import hashlib
import json
import re
import sys
import time
import queue
import threading
from decimal import Decimal
from urllib.parse import urlsplit


class OrderBlocked(ValueError): pass


class RailOrderDriver:
    def __init__(self, page, request):
        self.page = page
        self.request = None
        self.review = None
        self.state = 'preparing'
        self.load(request)

    def load(self, request):
        # 同一浏览器会话内装载下一单的确认清单；结果未知时整会话锁定，防止重复下单。
        if self.state in ('submitting', 'uncertain'):
            raise OrderBlocked('上一单提交结果未核实，本会话已锁定；请先在官网核对未完成订单。')
        if request.get('route',{}).get('simulated') is not False or request.get('route',{}).get('type')!='train' or request.get('query',{}).get('mode')!='real':
            raise OrderBlocked('演示方案或未核实类型不能进入真实下单助手。')
        if self.state == 'review' and request == self.request:
            return
        self.request = request
        self.review = None
        self.state = 'preparing'

    def official(self, url=None):
        uri = urlsplit(url if url is not None else self.page.url)
        if uri.scheme != 'https' or uri.hostname != 'kyfw.12306.cn' or uri.username or uri.port not in (None, 443):
            raise OrderBlocked('请在12306官方页面操作，当前页面未核实。')

    def read_text(self, selector):
        node = self.page.locator(selector)
        if node.count() != 1 or not node.is_visible(): raise OrderBlocked('官方页面结构或订单状态不符合预期，请在浏览器手动核对。')
        return ' '.join(node.inner_text().split())

    def verify_itinerary(self):
        self.official()
        if not urlsplit(self.page.url).path.startswith('/otn/confirmPassenger/'):
            raise OrderBlocked('请先在官方网页登录、选定车次并进入确认乘车人页面。')
        text = self.read_text('#ticketInfo_id')
        r, q = self.request['route'], self.request['query']
        code = r['code']
        if not re.search(r'(?<![A-Z0-9])' + re.escape(code) + r'(?![A-Z0-9])', text): raise OrderBlocked('网页车次与所选方案不同，请重新核对。')
        dates = re.findall(r'(\d{4})\s*[-年/]\s*(\d{1,2})\s*[-月/]\s*(\d{1,2})', text)
        if not dates or q['date'] != f'{int(dates[0][0]):04}-{int(dates[0][1]):02}-{int(dates[0][2]):02}': raise OrderBlocked('网页出发日期与所选方案不同。')
        stations=[]
        for name in [r['stationA'],r['stationB']]:
            found=list(re.finditer(r'(?<![\u3400-\u9fff])'+re.escape(name)+r'(?![\u3400-\u9fff])',text))
            if len(found)!=1:raise OrderBlocked('无法唯一核实网页发到站，请在官网核对。')
            stations.append(found[0])
        if stations[0].start()>=stations[1].start():raise OrderBlocked('网页出发与到达方向不同。')
        if r.get('dep') and r['dep'] not in re.findall(r'(?<!\d)\d{2}:\d{2}(?!\d)',text[stations[0].end():stations[1].start()]):raise OrderBlocked('网页出发时刻与所选方案不同。')
        return dict(train=code, date=q['date'], stationA=r['stationA'], stationB=r['stationB'])

    def verify_form(self):
        itinerary = self.verify_itinerary()
        r = self.request['route']
        passengers = []
        identities=set()
        for field in self.page.locator('#passengerInfo_id input[id^="passenger_name_"]').all():
            if not field.is_visible(): continue
            ident = field.get_attribute('id').removeprefix('passenger_name_')
            name = field.input_value().strip()
            seat = self.page.locator('#seatType_' + ident)
            if not name or seat.count() != 1: raise OrderBlocked('请在官网选择乘车人和席别。')
            selected = seat.locator('option:checked').inner_text().strip()
            ticket_type=self.page.locator('#ticketType_'+ident)
            identity=self.page.locator('#passenger_id_no_'+ident)
            if ticket_type.count()!=1 or identity.count()!=1:raise OrderBlocked('无法读取票种或核对乘车人证件尾号，请在官网手动完成。')
            id_value=identity.input_value().strip()
            if len(id_value)<4:raise OrderBlocked('乘车人证件信息未完成，请在官网核对。')
            if id_value in identities:raise OrderBlocked('乘车人出现重复，请在官网重新核对。')
            identities.add(id_value)
            passengers.append(dict(name=name,seat=selected,ticketType=ticket_type.locator('option:checked').inner_text().strip(),identityTail=id_value[-4:]))
        if not 1 <= len(passengers) <= 19: raise OrderBlocked('请在官网选择1～19位乘车人（12306官方一笔订单上限19张）。')
        expected_seats = r.get('seats')
        expected_count = r.get('passengerCount')
        if expected_count is None and expected_seats is not None:
            expected_count = len(expected_seats)
        if expected_count is not None and len(passengers) != expected_count:
            raise OrderBlocked(f'官方页面乘车人数（{len(passengers)}）与确认清单（{expected_count}）不同，请在官网重新核对。')
        if expected_seats is not None:
            if sorted(p['seat'] for p in passengers) != sorted(expected_seats):
                raise OrderBlocked('官方页面席别组合与确认清单不同，请在官网重新核对。')
        else:
            for p in passengers:
                if p['seat'] != r['seat']: raise OrderBlocked('网页席别与所选方案不同，请重新核对。')
        return dict(itinerary, passengers=passengers)

    def prepare_review(self):
        if self.state in ('submitting', 'uncertain', 'awaiting_payment'): raise OrderBlocked('已尝试提交，请先在官网核对未完成订单，不能重复提交。')
        previous = self.review
        self.review = None
        self.state = 'preparing'
        summary = self.verify_form()
        confirm = self.page.locator('#confirmBuyTickets')
        existing = confirm.count() == 1 and confirm.is_visible()
        if existing:
            if previous is None or any(previous['summary'].get(key) != value for key, value in summary.items()):
                raise OrderBlocked('请先在官网关闭当前确认弹窗，再重新读取确认单。')
        else:
            self.page.locator('#submitOrder_id').click(timeout=5000)
        try: self.page.locator('#qr_submit_id').wait_for(state='visible', timeout=12000)
        except Exception: raise OrderBlocked('官方确认单未出现；请处理网页提示、验证码或核验后再读取。') from None
        text = self.read_text('#confirmBuyTickets')
        if existing and self.fingerprint(text, previous['summary']) != previous['fingerprint']:
            raise OrderBlocked('确认弹窗内容已变化，请关闭弹窗后重新读取确认单。')
        # 只接受官方确认单上明确写出的应付/总计金额；普通票价片段不足以授权提交。
        cents = self.read_amount(text)
        if cents <= 0 or cents > round(float(self.request['query']['budget'])*100): raise OrderBlocked('官方订单金额超过预算或无法核实，请重新选择。')
        summary.update(totalCents=cents, kind='rail', status='review')
        self.review = dict(summary=summary, fingerprint=self.fingerprint(text, summary))
        self.state = 'review'
        return summary

    @staticmethod
    def read_amount(text):
        price = re.findall(r'(?:应付(?:总额|金额)?|总(?:票价|价|计|金额)|合计)\s*[:：]?\s*(?:(?:[¥￥]|人民币)\s*(\d+(?:\.\d{1,2})?)(?![\d.,，])\s*(?:元)?|(\d+(?:\.\d{1,2})?)(?![\d.,，])\s*元)', text)
        amounts={int(Decimal(a or b)*100) for a,b in price}
        if len(amounts) != 1: raise OrderBlocked('未读取到唯一的官方订单总金额，请在官网手动核对并提交。')
        return next(iter(amounts))

    def fingerprint(self, text, summary):
        return hashlib.sha256(json.dumps([text, summary], ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def open_query(self, url, code):
        # 同一浏览器会话内为下一单导航到官方查询页并点预订；保持登录状态。
        if self.state in ('submitting', 'uncertain'):
            raise OrderBlocked('上一单提交结果未核实，不能继续导航；请先在官网核对未完成订单。')
        self.official(url)
        try:
            if self.verify_itinerary()['train'] == code:
                return  # 保留同日、同车次、同区间页面上已选择的乘车人
        except OrderBlocked:
            pass
        try:
            self.page.goto(url, wait_until='domcontentloaded', timeout=30000)
        except Exception:
            raise OrderBlocked('官方页面打开失败，请检查网络后重试。') from None
        self.official()
        try:
            self.page.locator('#query_ticket').click(timeout=5000)
            number = self.page.locator('#queryLeftTable a.number').filter(has_text=re.compile('^'+re.escape(code)+'$'))
            number.first.wait_for(state='visible', timeout=12000)
            if number.count() != 1: raise OrderBlocked('官方查询结果中该车次不唯一，请手动进入确认乘车人页面。')
            row = number.locator('xpath=ancestor::tr[1]')
            book = row.get_by_role('link', name='预订', exact=True)
            if book.count() != 1: raise OrderBlocked('该车次预订入口不唯一或不可用（可能无票或需先处理未完成订单），请手动核对。')
            book.click(timeout=5000)
        except OrderBlocked: raise
        except Exception:
            raise OrderBlocked('未能在官方页面定位该车次；请手动登录并进入确认乘车人页面。') from None

    def submit(self, wait_seconds=20):
        if self.state != 'review' or self.review is None: raise OrderBlocked('必须先读取并确认这笔官方订单。')
        saved = self.review['summary']
        fingerprint = self.review['fingerprint']
        self.review = None;self.state = 'preparing'
        summary = self.verify_form()
        for key in summary:
            if summary[key] != saved[key]: self.review = None; self.state = 'preparing'; raise OrderBlocked('乘车人或行程已变化，需要重新读取确认单。')
        text = self.read_text('#confirmBuyTickets')
        if self.fingerprint(text, saved) != fingerprint:
            self.review = None; self.state = 'preparing'; raise OrderBlocked('订单金额或确认内容变化，需要重新读取确认单。')
        self.state = 'submitting'  # 在点击前锁定；超时也不允许盲目重试。
        started = time.monotonic()
        timings = {}
        def elapsed():
            return round((time.monotonic() - started) * 1000)
        try:
            self.page.locator('#qr_submit_id').click(timeout=5000)
            timings['clickFeedbackMs'] = elapsed()
            deadline = time.monotonic()+wait_seconds
            while time.monotonic() < deadline:
                self.official()
                if urlsplit(self.page.url).path.startswith('/otn/payOrder/'):
                    timings.setdefault('cashierNavigationMs', elapsed())
                    node = self.page.locator('#sequence_no')
                    order = (node.input_value() if node.count() == 1 and node.evaluate('(el) => el.tagName === "INPUT"') else node.inner_text()).strip() if node.count() == 1 else ''
                    if re.fullmatch('[A-Z][0-9]{9}', order):
                        timings.setdefault('orderNumberMs', elapsed())
                        try:
                            amount = self.read_amount(self.read_text('body'))
                        except OrderBlocked:
                            amount = None
                        if amount == saved['totalCents']:
                            timings['cashierVisibleMs'] = elapsed()
                            self.state = 'awaiting_payment'
                            return dict(status='awaiting_payment', orderId=order, totalCents=amount,
                                        channelTimings=timings, message='官网收银台已核对订单号及金额，请本人在官网操作。')
                self.page.wait_for_timeout(300)
        except Exception: pass
        self.state = 'uncertain'; self.review = None
        return dict(status='uncertain', channelTimings=timings, message='提交结果尚未核实，请到官网检查未完成订单。为避免重复订单，当前会话不再提交。')


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def serve_commands(driver,source,output):
    commands=queue.Queue()
    def read():
        try:
            for line in source:commands.put(line)
        finally:commands.put(None)
    threading.Thread(target=read,daemon=True).start()
    try:
        while not driver.page.is_closed() and driver.page.context.browser.is_connected():
            try:line=commands.get_nowait()
            except queue.Empty:
                driver.page.wait_for_timeout(100);continue
            if line is None:break
            try:
                data=json.loads(line)
                command=data['command']
                if command=='close':break
                if command=='load':
                    driver.load(data.get('request') or {})
                    output(dict(event='loaded',state=driver.state))
                elif command=='open':
                    driver.open_query(data['url'], driver.request['route']['code'])
                    output(dict(event='opened',url=driver.page.url,state=driver.state))
                elif command=='status':
                    output(dict(event='status',state=driver.state,url=driver.page.url))
                elif command=='review':output(dict(event='review',summary=driver.prepare_review()))
                elif command=='submit':
                    try:
                        result = driver.submit()
                    except OrderBlocked as error:
                        if driver.state != 'preparing':
                            raise
                        output(dict(event='blocked', phase='before_submit', message=str(error)))
                    else:
                        output(dict(event='submitted', **result))
            except OrderBlocked as error:output(dict(event='blocked',message=str(error)))
            except Exception:output(dict(event='blocked',message='网页读取失败，请在浏览器核对当前状态；没有自动重试提交。'))
    except Exception:pass
    finally:output(dict(event='closed',message='下单浏览器助手已结束。已尝试提交的行程请先核对官网订单。'))


def main():
    from playwright.sync_api import sync_playwright
    request = json.loads(sys.stdin.readline())
    url = request['url']
    if urlsplit(url).scheme != 'https' or urlsplit(url).hostname != 'kyfw.12306.cn': raise OrderBlocked('只支持12306官方页面。')
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel='msedge', headless=False)
        context = browser.new_context(locale='zh-CN')
        page = context.new_page()
        try:
            driver = RailOrderDriver(page, request)
            # 查询与预订只通过可见DOM，遇到登录弹窗交回用户，不处理验证码。
            try: driver.open_query(url, request['route']['code'])
            except Exception: pass
            emit(dict(event='ready', message='请在可见的12306官网浏览器登录并选择乘车人、席别，然后回App读取官方确认单。'))
            serve_commands(driver,sys.stdin,emit)
        finally:
            for resource in [context,browser]:
                try:resource.close()
                except Exception:pass


if __name__ == '__main__':
    try: main()
    except Exception: emit(dict(event='error', message='下单浏览器未能启动或页面不可用，请检查Edge、网络与既有Playwright环境。'))
