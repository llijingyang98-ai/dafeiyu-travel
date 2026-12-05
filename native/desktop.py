"""Windows planner controller shared by the WebView2 main window and the Tk interface."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
import customtkinter as ctk
from tkinter import ttk, messagebox, simpledialog
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import webbrowser
from datetime import datetime, timezone, timedelta
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_travel import TravelFeatures
ROOT = Path(__file__).resolve().parents[1]
if getattr(sys, 'frozen', False):
    ROOT = Path(sys._MEIPASS) / 'backend'
BLUE = '#2459a6'


def price(row):
    if row.get('offers'):
        return min(o['fareCents'] for o in row['offers']) / 100
    return sum(row.get(k, 0) or 0 for k in ('fare', 'fee', 'access'))


def duration(minutes):
    return f'{int(minutes) // 60}小时{int(minutes) % 60}分'


def _win32_apis():
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL
    kernel32.WaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForMultipleObjects.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    user32.AllowSetForegroundWindow.restype = wintypes.BOOL
    return kernel32, user32


def acquire_single_instance(singleton_name=None):
    if sys.platform != 'win32':
        return None, None, False
    kernel32, user32 = _win32_apis()
    name = singleton_name or os.environ.get('TRAVEL_SINGLETON_NAME') or 'Local\\DaFeiYuTravelNative'
    mutex = kernel32.CreateMutexW(None, False, name)
    if ctypes.get_last_error() == 183:
        if mutex:
            kernel32.CloseHandle(mutex)
        user32.AllowSetForegroundWindow(0xFFFFFFFF)
        ev = kernel32.CreateEventW(None, False, False, name + '.Activate')
        if ev:
            kernel32.SetEvent(ev)
            kernel32.CloseHandle(ev)
        return None, None, True
    activate_event = kernel32.CreateEventW(None, False, False, name + '.Activate')
    return mutex, activate_event, False


def start_activation_listener(activate_event, on_activate):
    if sys.platform != 'win32' or not activate_event:
        return lambda: None
    kernel32, _ = _win32_apis()
    stop_event = kernel32.CreateEventW(None, True, False, None)
    handles = (wintypes.HANDLE * 2)(activate_event, stop_event)

    def watch():
        while True:
            result = kernel32.WaitForMultipleObjects(2, handles, False, 0xFFFFFFFF)
            if result != 0:
                break
            try:
                on_activate()
            except Exception:
                pass

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()

    def stop():
        if stop_event:
            kernel32.SetEvent(stop_event)
            thread.join(timeout=1.5)
            kernel32.CloseHandle(stop_event)
        kernel32.CloseHandle(activate_event)

    return stop


class App(TravelFeatures, ctk.CTk):
    def __init__(self, *, browser_window=False):
        super().__init__()
        self.browser_window = browser_window
        if browser_window:
            self.withdraw()
        self.title('大肥鱼行程规划')
        scale = self._get_window_scaling()
        width = min(1360, int((self.winfo_screenwidth() - 80) / scale))
        height = min(880, int((self.winfo_screenheight() - 100) / scale))
        self.geometry(f'{width}x{height}')
        self.minsize(1040, 620)
        icon = self.icon_path()
        if icon.exists(): self.iconbitmap(str(icon))
        self.configure(fg_color='#eef2f7')
        self.option_add('*Font', ('Microsoft YaHei UI', 10))
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('.', background='#eef2f7', foreground='#152238', font=('Microsoft YaHei UI', 10))
        style.configure('TNotebook.Tab', padding=(22, 12))
        style.map('TNotebook.Tab', background=[('selected', '#e0ebfa')], foreground=[('selected', BLUE)])
        style.configure('TButton', padding=(14, 9))
        style.configure('Primary.TButton', background=BLUE, foreground='white')
        style.map('Primary.TButton', background=[('active', '#1c4a8c'), ('disabled', '#7f94ae')])
        style.configure('Treeview', rowheight=38, background='white', fieldbackground='white')
        style.configure('Treeview.Heading', padding=8, background='#e8eef6')
        style.configure('Heading.TLabel', font=('Microsoft YaHei UI', 21, 'bold'))
        self.events = queue.Queue()
        self.base = ''; self.token = ''; self.host = None; self.rows = {}; self.watches = {}; self.orders = {}; self.sources = {}
        self.query = None; self.sequence = 0; self.busy = False; self.cities = []
        self.region_scopes = {}; self.ground_overrides = {}; self.resource_root = ROOT
        self.status = tk.StringVar(value='正在启动电脑采集服务…')
        self.share_info = tk.StringVar(value='手机共享已关闭。需要连接手机时再开启；配对码每次开启都会更换。')
        self.pairing = ''; self.addresses = []
        self.prefs_file = Path(os.environ.get('TRAVEL_DESKTOP_PREFS', str(Path(sys.executable).parent / 'preferences.json' if getattr(sys, 'frozen', False) else ROOT / 'data' / 'desktop-preferences.json')))
        self.build_ui()
        self.load_preferences()
        if sys.platform == 'win32' and not browser_window:
            self.paint_timer = None
            self.last_window_size = None
            self.bind('<FocusIn>', self.schedule_window_repaint, add='+')
            self.bind('<Map>', self.schedule_window_repaint, add='+')
            self.after_idle(self.configure_window_paint)
            self.bind('<Configure>', self.schedule_resize_repaint, add='+')
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.after(80, self.drain)
        self.start_host()

    def configure_window_paint(self):
        from windows_paint import configure_widget_tree_paint, repaint_on_move
        color = self.tk.call(self._w, 'cget', '-background')
        red, green, blue = (value // 257 for value in self.winfo_rgb(color))
        background = red | green << 8 | blue << 16
        frame_hwnd = int(str(self.tk.call('wm', 'frame', self._w)), 0)
        repaint_on_move(frame_hwnd, background=background)
        configure_widget_tree_paint(self, frame_hwnd=frame_hwnd, default_color=background)

    def refresh_child_paint(self):
        if sys.platform == 'win32':
            from windows_paint import configure_widget_tree_paint
            configure_widget_tree_paint(self)

    def schedule_window_repaint(self, event):
        if event.widget is self and event.type == tk.EventType.Map:
            self.configure_window_paint()
        if event.widget is self and self.paint_timer is None:
            self.paint_timer = self.after(16, self.repaint_window)

    def schedule_resize_repaint(self, event):
        if event.widget is self:
            size = event.width, event.height
            if size != self.last_window_size:
                self.last_window_size = size
                self.schedule_window_repaint(event)

    def repaint_window(self):
        import ctypes
        self.paint_timer = None
        if self.winfo_viewable():
            client = ctypes.c_void_p(self.winfo_id())
            ctypes.windll.user32.RedrawWindow(client, None, None, 0x0081)  # INVALIDATE | ALLCHILDREN

    def build_ui(self):
        from desktop_ui import build_ui
        build_ui(self)

    def table_widget(self, parent, headings, widths):
        from desktop_ui import RecordList
        return RecordList(parent, headings)

    def start_host(self):
        env = dict(os.environ)
        if getattr(sys, 'frozen', False) and not env.get('TRAVEL_DATA_PATH'):
            config = Path(sys.executable).parent / 'app-config.json'
            if config.exists():
                env['TRAVEL_DATA_PATH'] = json.loads(config.read_text(encoding='utf-8'))['dataPath']
        node = os.environ.get('TRAVEL_NODE', 'node')
        try:
            self.host = subprocess.Popen([node, str(ROOT / 'native' / 'host.mjs')], cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8', env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            def read():
                for line in self.host.stdout:
                    try: self.events.put(('host', json.loads(line)))
                    except ValueError: pass
                self.events.put(('host-exit', None))
            threading.Thread(target=read, daemon=True).start()
        except OSError:
            self.status.set('启动失败：未找到 Node.js，请检查 node 或 TRAVEL_NODE 配置。')

    def command(self, value):
        if self.host and self.host.poll() is None:
            try: self.host.stdin.write(json.dumps({'command': value}) + '\n'); self.host.stdin.flush()
            except OSError: self.status.set('本地服务已关闭，请重新启动 App。')

    def icon_path(self):
        return Path(sys.executable).parent / 'app.ico' if getattr(sys, 'frozen', False) else Path(str(Path(__file__).with_name('app.ico')))

    def present_popup(self, window):
        icon = self.icon_path()
        if icon.exists():
            try:
                window.after(10, lambda w=window, p=str(icon): w.winfo_exists() and w.iconbitmap(p))
            except Exception:
                pass
        if getattr(self, 'browser_window', False):
            def bring_front(w=window):
                try:
                    if not w.winfo_exists():
                        return
                    w.deiconify()
                    w.lift()
                    w.attributes('-topmost', True)
                    w.update_idletasks()
                    w.attributes('-topmost', False)
                    w.focus_force()
                except Exception:
                    pass
            window.after_idle(bring_front)

    def dialog_parent(self, preferred=None):
        if preferred is not None:
            try:
                if preferred.winfo_exists():
                    return preferred
            except Exception:
                pass
        return self

    def activate_window(self):
        try:
            self.deiconify()
            if self.state() == 'iconic':
                self.state('normal')
            self.lift()
            if sys.platform == 'win32':
                self.attributes('-topmost', True)
                self.update_idletasks()
                self.attributes('-topmost', False)
            self.focus_force()
        except Exception:
            pass

    def drain(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == 'host':
                    if data['event'] == 'ready':
                        self.base = data['url']; self.api('/api/bootstrap', callback=self.bootstrapped)
                    elif data['event'] == 'sharing':
                        self.pairing = data['pairing']; self.addresses = data['addresses']
                        self.share_info.set('电脑地址：\n' + ('\n'.join(self.addresses) or '未发现局域网 IPv4 地址，请连接 Wi-Fi 后关闭共享再重试。') + '\n\n配对码：' + self.pairing)
                    elif data['event'] == 'unshared':
                        self.pairing = ''; self.addresses = []; self.share_info.set('手机共享已关闭，原配对码失效。')
                    elif data['event'] == 'error': self.status.set(data['message'])
                elif kind == 'host-exit': self.status.set('电脑采集服务已退出，请重新启动 App。'); self.search_button.configure(state='disabled')
                elif kind == 'activate': self.activate_window()
                elif kind == 'callback': data[0](data[1])
        except queue.Empty: pass
        self.after(80, self.drain)

    def api(self, path, body=None, method=None, callback=None, error=None):
        base, token = self.base, self.token
        def worker():
            try:
                request = Request(base + path, data=json.dumps(body).encode('utf-8') if body is not None else None, headers={'Content-Type': 'application/json', 'X-Local-Token': token}, method=method or ('POST' if body is not None else 'GET'))
                try:
                    with urlopen(request, timeout=60) as response: value = json.load(response)
                except HTTPError as exc:
                    try: message = json.load(exc).get('error', '请求失败')
                    except ValueError: message = '本地服务返回异常'
                    raise ValueError(message) from None
                if callback: self.events.put(('callback', (callback, value)))
            except Exception as exc:
                message = str(exc) if isinstance(exc, ValueError) else '无法连接电脑采集服务或请求超时，请重试；写入操作请先刷新列表核对结果。'
                self.events.put(('callback', (error or (lambda msg: self.status.set(msg)), message)))
        threading.Thread(target=worker, daemon=True).start()

    def bootstrapped(self, data):
        self.token = data['token']
        if not self.values['date'].get() or self.values['date'].get() < datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d'):
            self.values['date'].set(data['defaultDate'])
        self.search_button.configure(state='normal'); self.share_button.configure(state='normal')
        self.status.set('采集服务已连接。真实购票请先核对具体订单，付款由你完成。')
        self.api('/api/cities', callback=self.loaded_cities); self.refresh_state()

    def loaded_cities(self, data):
        self.cities = data['cities']
        for box in self.city_boxes: box.configure(values=[v['name'] for v in self.cities])

    def filter_cities(self, box):
        text = box.get().strip().lower()
        box.configure(values=[v['name'] for v in self.cities if text in json.dumps(v, ensure_ascii=False).lower()][:80])

    def swap(self):
        a = self.values['from'].get(); self.values['from'].set(self.values['to'].get()); self.values['to'].set(a)
        a=self.region_scopes.pop('from',None);b=self.region_scopes.pop('to',None)
        if b:self.region_scopes['from']=b
        if a:self.region_scopes['to']=a

    def invalidate(self):
        self.sequence += 1; self.busy = False; self.rows = {}; self.table.delete(*self.table.get_children()); self.query = None
        self.journey_rows = {}; self.table.filter_kind('全部')
        self.last_result = {}; self.sources = {}; self.source_table.delete(*self.source_table.get_children())
        if self.token: self.search_button.configure(state='normal')
        self.cancel_button.configure(state='disabled'); self.result_note.set('模式已切换，请重新查询。')

    def cancel(self):
        self.invalidate(); self.status.set('已停止等待。上游采集可能继续完成，不会覆盖当前页面。')

    def search(self):
        try:
            if self.expand_regions(): return
            query = {key: value.get().strip() for key, value in self.values.items()}
            query['budget'] = float(query['budget']); query['mode'] = 'real' if query['mode'] == '多平台实查' else 'demo'
            query['types'] = [key for key in ['train', 'flight'] if self.flags[key].get()]
            query.update({key: self.flags[key].get() for key in ['availableFirst', 'onlyAvailable']})
            query['weights'] = [round(v.get()) for v in self.weight_values]
            if not query['types']: raise ValueError('请至少选择一种交通方式。')
        except ValueError as exc:
            messagebox.showinfo('检查查询条件', str(exc) if str(exc).startswith('请') else '预算请输入有效数字。'); return
        self.invalidate(); self.query = query; sequence = self.sequence
        self.busy = True; self.search_button.configure(state='disabled'); self.cancel_button.configure(state='normal')
        self.status.set('正在查询各来源，请稍候…' if query['mode'] == 'real' else '正在读取独立演示，所有价格均为虚构…')
        self.save_preferences()
        def finish(data):
            if sequence != self.sequence: return
            self.busy = False; self.search_button.configure(state='normal'); self.cancel_button.configure(state='disabled')
            self.show_results(data)
        def fail(message):
            if sequence != self.sequence: return
            self.busy = False; self.search_button.configure(state='normal'); self.cancel_button.configure(state='disabled'); self.status.set('查询失败：' + message)
        self.api('/api/search', query, callback=finish, error=fail)

    def show_results(self, data):
        self.rows = {}; self.table.delete(*self.table.get_children())
        for index, row in enumerate(data.get('routes', []) + data.get('flightQuotes', [])):
            key = str(index); self.rows[key] = row
            kind = '机票' if row.get('offers') else ('铁路' if row.get('type') == 'train' else '演示机票')
            if row.get('simulated') is not False: kind = '演示 ' + kind
            self.table.insert('', 'end', iid=key, values=(kind + ' ' + row.get('code', row.get('flightNo', '')), row.get('stationA', '') + ' → ' + row.get('stationB', ''), row.get('dep', '') + ' → ' + row.get('arrivalTime', '') + (' +' + str(row['arrivalDay']) + '天' if row.get('arrivalDay') else '') + ' / ' + duration(row.get('minutes', 0)), row.get('seat', row.get('cabin', '')), f'¥{price(row):.2f}', row.get('remaining', {'available': '有票', 'unavailable': '无票'}.get(row.get('availability'), '未知'))))
        self.source_table.delete(*self.source_table.get_children()); self.sources = {}
        for i, source in enumerate(data.get('sources', [])):
            key = str(i); self.sources[key] = source; self.source_table.insert('', 'end', iid=key, values=(source['name'], source['label'], source['detail']))
        warnings = data.get('warnings', [])
        labels = []
        for source in data.get('sources', []):
            if source['id'] in ('rail', 'fliggy', 'qunar', 'tongcheng'):
                count = source.get('count', 0)
                state = f'{count} 条' if source.get('state') == 'live' else source.get('label', '未返回')
                labels.append(f"{source['name']}：{state}")
        self.source_summary.set('  /  '.join(labels) + '\n去哪儿为参考快照，点右侧「查看参考快照」查看；其他平台接入状态见来源页。')
        if not self.rows:
            self.table.empty.configure(text='本次没有符合条件的直达方案。组合路线在本列表展示，并自动核查可用路段。')
        else:
            self.table.empty.configure(text='选择城市和日期，查找下一程。')
        for source in data.get('sources', []):
            if source.get('state') == 'live' and source.get('count') == 0:
                warnings = [*warnings, source['name'] + '本次成功返回零条记录，不代表两地无法出行。']
        self.result_note.set(('\n'.join(warnings[:3]) + ('\n其余说明请在来源平台中查看。' if len(warnings) > 3 else '')) or ('独立演示：价格与订单为虚构。' if self.query['mode'] == 'demo' else '参考快照有效期60秒；请到来源平台核对最终订单。'))
        self.status.set(('独立演示，所有价格均为虚构' if self.query['mode'] == 'demo' else '真实来源暂不可用' if data.get('allFailed') else '本次查询完成') + f' · {len(self.rows)} 条方案 / {len(data.get("qunarReferences", []))} 条去哪儿参考快照')
        self.last_result = data
        if self.query['mode']=='real':
            self.show_journeys(focus=not bool(self.rows))
        if sys.platform == 'win32' and not self.browser_window:
            self.after_idle(self.refresh_child_paint)

    def selected(self, table, mapping):
        ids = table.selection()
        if not ids or ids[0] not in mapping:
            messagebox.showinfo('先选择一行', '请先在列表中点击要操作的记录。'); return None
        return mapping[ids[0]]

    def show_text(self, title, content):
        window = tk.Toplevel(self); window.title(title); window.geometry('700x510')
        window.configure(bg='#eef2f7'); text = tk.Text(window, wrap='word', padx=22, pady=20, bg='white', fg='#152238', relief='flat', highlightthickness=0, font=('Microsoft YaHei UI', 11)); text.pack(fill='both', expand=True, padx=16, pady=(16, 0)); text.insert('1.0', content); text.configure(state='disabled')
        ctk.CTkButton(window, text='关闭', command=window.destroy, fg_color='#2459a6', hover_color='#1c4a8c', corner_radius=8, height=34, width=110, font=('Microsoft YaHei UI', 12)).pack(pady=12)
        if sys.platform == 'win32':
            def configure_popup():
                if not window.winfo_exists():
                    return
                from windows_paint import configure_widget_tree_paint, repaint_on_move
                frame_hwnd = int(str(window.tk.call('wm', 'frame', window._w)), 0)
                repaint_on_move(frame_hwnd, background=0xF7F2EE)
                configure_widget_tree_paint(window, frame_hwnd=frame_hwnd, default_color=0xF7F2EE)
            window.after_idle(configure_popup)
        self.present_popup(window)

    def details(self):
        row = self.selected(self.table, self.rows)
        if row:
            content = f'{row.get("code", row.get("flightNo", ""))}  {row.get("stationA", "")} → {row.get("stationB", "")}\n参考价 ¥{price(row):.2f}\n'
            content += '演示数据，价格为虚构。\n' if row.get('simulated') is not False else '真实来源参考快照，最终价格以平台下单页为准。\n'
            content += f'\n出发 {row.get("dep", "")}　到达 {row.get("arrivalTime", "")}　跨日 +{row.get("arrivalDay", 0)}天\n耗时 {duration(row.get("minutes", 0))}\n席别 {row.get("seat", row.get("cabin", ""))}\n余票 {row.get("remaining", row.get("availability", "未知"))}\n'
            if row.get('offers'):
                content += '\n机票税费、行李、退改规则未知。\n'
                for offer in row['offers']:
                    content += f'\n{offer.get("source", "")} ¥{offer["fareCents"] / 100:.2f}\n采集 {offer.get("fetchedAt", "")}\n{offer.get("bookingUrl", "")}\n'
            else:
                content += f'\n{row.get("priceNote", "铁路参考价，不含两端接驳；舒适分为估计。")}\n采集 {row.get("fetchedAt", "")}\n{row.get("sourceUrl", "")}\n'
            self.show_text('方案详情与来源', content)

    def qunar_details(self):
        refs = getattr(self, 'last_result', {}).get('qunarReferences', [])
        if not refs: messagebox.showinfo('去哪儿快照', '本次没有返回去哪儿铁路参考快照。'); return
        self.show_text('去哪儿铁路快照 · 非实时订单价', '\n\n'.join(f'{r.get("trainNo", "")}　{r.get("stationA", "")} → {r.get("stationB", "")}\n{r.get("departAt", "")} → {r.get("arriveAt", "")}\n{r.get("seat", "")} ¥{r.get("fareCents", 0)/100:.2f}　余票 {r.get("remaining", "未知")}\n上游更新 {r.get("sourceUpdatedAt", "")}\n{r.get("sourceUrl", "")}' for r in refs))

    def simulate(self):
        row = self.selected(self.table, self.rows)
        if not row or not self.query: return
        if self.query['mode'] != 'demo' or row.get('simulated') is False:
            messagebox.showinfo('真实数据只读', '真实方案请到来源官方平台核对与购买。此 App 不支付、不出票。'); return
        sequence = self.sequence
        def quoted(quote):
            if sequence != self.sequence: return
            if not messagebox.askyesno('模拟购买 · 无真实扣款', f'创建虚构订单并模拟出票？\n演示金额 ¥{quote["totalCents"] / 100:.2f}\n不会购买真实票证。'): return
            def ordered(order):
                self.api('/api/orders/' + order['id'] + '/confirm', {}, callback=lambda _: (self.status.set('模拟出票完成，无真实扣款。'), self.refresh_state(), self.navigate('我的行程')))
            self.api('/api/orders', {'quoteId': quote['id'], 'idempotencyKey': str(uuid.uuid4())}, callback=ordered)
        self.api('/api/quotes', {**self.query, 'routeId': row['id']}, callback=quoted)

    def cancel_order(self):
        order = self.selected(self.order_table, self.orders)
        if not order: return
        if order['status'] != 'awaiting_confirmation': messagebox.showinfo('无法取消', '只能取消模拟待确认订单。'); return
        if messagebox.askyesno('取消模拟订单', '取消这个待确认模拟订单？'):
            self.api('/api/orders/' + order['id'] + '/cancel', {}, callback=lambda _: self.refresh_state())

    def add_watch(self):
        row = self.selected(self.table, self.rows)
        if row and row.get('supportsWatch') is False:
            messagebox.showinfo('网页参考报价', '该渠道目前支持手动重新查询和平台购票跳转，尚未接入票价监测。')
            return
        row = self.selected(self.table, self.rows)
        if not row or not self.query: return
        target = simpledialog.askfloat('添加手动监测', '目标票价 / 元（机票税费等条件未知）', initialvalue=price(row), minvalue=0.01, maxvalue=100000, parent=self)
        if target is None: return
        payload = {**self.query, 'routeId': row['id'], 'target': round(target, 2)}
        path = '/api/rail/watches' if row.get('simulated') is False else '/api/watches'
        if row.get('offers'):
            path = '/api/flights/watches'; payload['quoteId'] = row['id']
        self.api(path, payload, callback=lambda _: (self.status.set('监测已添加，刷新需手动操作。'), self.refresh_state()))

    def refresh_state(self):
        if self.token: self.api('/api/state', callback=self.show_state)

    def show_state(self, state):
        self.watches = {w['id']: w for w in state.get('watches', [])}; self.watch_table.delete(*self.watch_table.get_children())
        for key, w in self.watches.items():
            status = '更新失败，保留历史' if w.get('error') else '达到目标价' if w.get('triggered') else '手动监测'
            if w.get('simulated') is not False: status = '演示 / ' + status
            self.watch_table.insert('', 'end', iid=key, values=(f'{w["from"]} → {w["to"]} / {w["date"]}', w.get('trainCode', w.get('transportNo', '演示')), f'¥{w.get("current", "?")} / ¥{w["target"]}', status, self.timestamp(w.get('lastCheckedAt'))))
        self.orders = {o['id']: o for o in state.get('orders', [])}; self.order_table.delete(*self.order_table.get_children())
        statuses = {'awaiting_confirmation': '模拟待确认', 'simulated_issued': '模拟出票', 'failed': '模拟失败', 'cancelled': '已取消'}
        for key, order in self.orders.items():
            q = order.get('query', order); route = order.get('route', {})
            self.order_table.insert('', 'end', iid=key, values=(f'{q.get("from", "")} → {q.get("to", "")} / {q.get("date", "")}', route.get('code', ''), statuses.get(order.get('status'), '未知'), 'DEMO-' + key[:8]))

    @staticmethod
    def timestamp(value):
        if not value: return '待采集'
        from datetime import datetime, timezone, timedelta
        try: return datetime.fromtimestamp(value / 1000, timezone(timedelta(hours=8))).strftime('%m-%d %H:%M')
        except (TypeError, ValueError): return str(value)

    def refresh_watch(self):
        w = self.selected(self.watch_table, self.watches)
        if not w: return
        if w.get('simulated') is not False: messagebox.showinfo('演示记录', '旧演示记录只保留展示和删除，真实监测可手动刷新。'); return
        kind = 'flights' if w.get('kind') == 'flight' else 'rail'
        self.status.set('正在更新监测，请稍候…'); self.api(f'/api/{kind}/watches/{w["id"]}/refresh', {}, callback=lambda _: (self.status.set('监测已更新'), self.refresh_state()))

    def remove_watch(self):
        w = self.selected(self.watch_table, self.watches)
        if w and messagebox.askyesno('删除监测', '删除选中监测及其历史记录？'):
            self.api('/api/watches/' + w['id'], method='DELETE', callback=lambda _: self.refresh_state())

    def watch_details(self):
        w = self.selected(self.watch_table, self.watches)
        if w: self.show_text('监测历史', f'{w["from"]} → {w["to"]}　{w["date"]}\n目标 ¥{w["target"]}，上次 ¥{w.get("current", "?")}\n' + (('更新失败：' + w['error'] + '\n') if w.get('error') else '') + '\n'.join(f'{self.timestamp(h["at"])}　¥{h["fareCents"] / 100:.2f}' for h in w.get('history', [])))

    def source_details(self):
        source = self.selected(self.source_table, self.sources)
        if source: self.show_text(source['name'], source['label'] + '\n\n' + source['detail'])

    def open_source(self):
        source = self.selected(self.source_table, self.sources)
        if source and source.get('url', '').startswith('https://'): webbrowser.open(source['url'])

    def copy_pair(self):
        if not self.pairing: self.status.set('请先开启手机共享。'); return
        self.clipboard_clear(); self.clipboard_append('\n'.join(self.addresses) + '\n' + self.pairing); self.status.set('已复制电脑地址和配对码。')

    def load_preferences(self):
        try:
            data = json.loads(self.prefs_file.read_text(encoding='utf-8'))
            if not isinstance(data, dict): return
            overrides=data.get('groundDistances',{})
            if isinstance(overrides,dict):self.ground_overrides={k:v for k,v in list(overrides.items())[:2000] if isinstance(k,str) and len(k)<=500 and not isinstance(v,bool) and isinstance(v,(int,float)) and 0<v<=3000}
            if isinstance(data.get('regionScopes'),dict):self.region_scopes={k:v for k,v in data['regionScopes'].items() if k in ['from','to'] and isinstance(v,dict) and all(isinstance(v.get(f,''),str) for f in ['province','city','county','label'])}
            for k in self.values:
                if isinstance(data.get(k), str) and len(data[k]) <= 80 and (k != 'mode' or data[k] in ['多平台实查','独立演示']): self.values[k].set(data[k])
            filters = data.get('filters', {})
            for k,v in (filters.items() if isinstance(filters, dict) else []):
                if k in self.flags and isinstance(v, bool): self.flags[k].set(v)
            weights = data.get('weights')
            if isinstance(weights, list) and len(weights) == 3 and all(isinstance(v, (int,float)) and 0 <= v <= 100 for v in weights):
                for var,value in zip(self.weight_values, weights): var.set(value)
        except (OSError, ValueError): pass

    def save_preferences(self):
        try:
            self.prefs_file.parent.mkdir(parents=True, exist_ok=True)
            self.prefs_file.write_text(json.dumps({**{k: v.get() for k, v in self.values.items()}, 'regionScopes':self.region_scopes, 'groundDistances':self.ground_overrides, 'filters': {k:v.get() for k,v in self.flags.items()}, 'weights':[round(v.get()) for v in self.weight_values]}, ensure_ascii=False), encoding='utf-8')
        except OSError: self.status.set('偏好保存失败，本次查询仍会继续。')

    def has_active_batch(self):
        base, token = getattr(self, 'base', ''), getattr(self, 'token', '')
        if base and token:
            try:
                request = Request(base + '/api/purchase/batch', headers={'X-Local-Token': token}, method='GET')
                with urlopen(request, timeout=1.5) as response:
                    data = json.load(response)
                return bool(data.get('planId')) and data.get('status') not in ('stopped', None)
            except (OSError, ValueError):
                pass
        return bool(getattr(self, 'batch_active', False))

    def close(self):
        channel_process=getattr(self,'channel_browser_process',None)
        if channel_process and channel_process.poll() is None:
            try:
                channel_process.stdin.write('{"command":"close"}\n');channel_process.stdin.flush();channel_process.stdin.close()
            except OSError: pass
            try: channel_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                subprocess.run(['taskkill','/PID',str(channel_process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        order_process=getattr(self,'order_process',None)
        if order_process and order_process.poll() is None:
            if not messagebox.askyesno('退出购票助手？','退出会同时关闭下单浏览器。若正在支付，请先完成后再退出。',parent=self.dialog_parent(getattr(self,'order_window',None))):return False
            self.send_order_command('close')
            try:order_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                subprocess.run(['taskkill','/PID',str(order_process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        elif self.has_active_batch():
            if not messagebox.askyesno('退出购票助手？','当前多票下单批次尚未停止，退出会同时关闭下单浏览器。若正在支付或核对订单，请先完成后再退出。',parent=self.dialog_parent(getattr(self,'batch_window',None))):return False
        self.save_preferences(); self.command('quit')
        if self.host:
            try: self.host.stdin.close(); self.host.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                subprocess.run(['taskkill', '/PID', str(self.host.pid), '/T', '/F'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.destroy()
        return True


def run_self_check():
    app = App()
    app.withdraw()
    started = __import__('time').monotonic()
    def check():
        ready = bool(app.token) and len(app.cities) > 900
        if ready or __import__('time').monotonic() - started > 15:
            result_path = os.environ.get('TRAVEL_SELF_CHECK_OUTPUT')
            if result_path: Path(result_path).write_text(json.dumps({'ok': ready, 'cities': len(app.cities), 'status': app.status.get()}, ensure_ascii=False), encoding='utf-8')
            app.close()
        else: app.after(100, check)
    app.after(100, check)
    app.mainloop()


if __name__ == '__main__':
    if '--self-check' in sys.argv:
        run_self_check()
        sys.exit(0)
    mutex, activate_event, already_running = acquire_single_instance()
    if already_running:
        sys.exit(0)
    stop_listener = lambda: None
    try:
        if sys.platform == 'win32' and '--legacy-ui' not in sys.argv:
            from desktop_web import run
            run(App, activate_event=activate_event)
            sys.exit(0)
        app = App()
        stop_listener = start_activation_listener(activate_event, lambda: app.events.put(('activate', None)))
        app.mainloop()
    finally:
        stop_listener()
        if mutex:
            _win32_apis()[0].CloseHandle(mutex)
