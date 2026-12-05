"""WebView2 presentation for the existing native planner controller."""
import json
import math
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
import sys
import threading
import tkinter as tk

from desktop_ui import matching_reference
from journey_checks import leg_description, ground_budget, ground_override_key, plan_cost_reference, TRANSFER_NOTE

TABS = ('行程规划', '票价监测', '我的行程', '来源平台', '连接手机')


def with_demo_arrival(row):
    if row.get('simulated') is False or row.get('arrivalTime'):
        return row
    try:
        departure = datetime.strptime(row['dep'], '%H:%M')
        arrival = departure + timedelta(minutes=row['minutes'])
    except (KeyError, TypeError, ValueError, OverflowError):
        return row
    result = dict(row, arrivalTime=arrival.strftime('%H:%M'), arrivalDay=(arrival.date() - departure.date()).days)
    result.setdefault('priceNote', '演示时刻和耗时按门到门全程计算，含两端接驳。')
    return result


class Control:
    def __init__(self, changed, **options):
        self.changed, self.options = changed, options

    def configure(self, **options):
        self.options.update(options)
        self.changed()


class Table:
    def __init__(self, changed):
        self.schedule = self.refresh_journeys = changed
        self.data = {}
        self.key = None
        self.kind = '全部'
        self.empty = Control(changed, text='选择城市和日期，查找下一程。')

    def insert(self, parent, position, iid, values):
        self.data[iid] = values
        self.schedule()

    def delete(self, *keys):
        for key in keys:
            self.data.pop(key, None)
        self.key = None
        self.schedule()

    def get_children(self):
        return tuple(self.data)

    def selection(self):
        return (self.key,) if self.key in self.data else ()

    def filter_kind(self, value):
        self.kind = value
        self.schedule()


def setup(app):
    def changed(*_):
        app.view_dirty = True
    app.view_dirty = True
    app.view_ack = 0
    app.city_boxes = []
    app.values = {k: tk.StringVar(app, v) for k,v in
                  [('from','海口'),('to','广州'),('date',''),('budget','1500'),('mode','多平台实查')]}
    app.flags = {k: tk.BooleanVar(app, k != 'onlyAvailable') for k in ('train','flight','availableFirst','onlyAvailable')}
    app.weight_values = [tk.DoubleVar(app,n) for n in (30,40,30)]
    app.sort = tk.StringVar(app,'均衡')
    app.source_summary = tk.StringVar(app,'铁路 / 飞猪 / 同程 / 去哪儿快照')
    app.result_note = tk.StringVar(app,'')
    for var in [*app.values.values(),*app.flags.values(),*app.weight_values,app.status,app.share_info,app.source_summary,app.result_note,app.sort]:
        var.trace_add('write',changed)
    app.table,app.watch_table,app.order_table,app.source_table = [Table(changed) for _ in range(4)]
    app.search_button,app.cancel_button,app.share_button = [Control(changed,state='disabled') for _ in range(3)]
    app.view_tab = TABS[0]
    def navigate(name):
        app.view_tab = name
        changed()
    app.navigate = navigate


def snapshot(app):
    routes = []
    refs = getattr(app,'last_result',{}).get('qunarReferences',[])
    for key,row in app.rows.items():
        vals = app.table.data.get(key)
        if not vals: continue
        ref = matching_reference(row,refs,app.query['date']) if app.query else None
        routes.append(dict(key=key, values=vals, flight=bool(row.get('offers')) or row.get('type')=='flight',
                           demo=row.get('simulated') is not False, watch=row.get('supportsWatch') is not False,
                           reference=('去哪儿快照 ¥%.2f · %s' % (ref['fareCents']/100,ref.get('sourceUpdatedAt',''))) if ref else ''))
    journeys = []
    for key,plan in getattr(app,'journey_rows',{}).items():
        if key not in app.table.data: continue
        legs = []
        for leg in plan['legs']:
            desc = leg_description(leg,app.journey_checks)
            if leg['type']=='ground':
                lo,hi,basis = ground_budget(leg)
                desc=f'接驳预算 ¥{lo}–{hi} · {basis}（非实时报价）'
            legs.append(dict(kind=leg['type'],name=f"{leg['from']} → {leg['to']} · {leg['date']}",
                             detail=desc,km=leg.get('estimateKm','')))
        ref = plan_cost_reference(plan,app.journey_checks)
        journeys.append(dict(key=key,title=plan['title'],label=ref['label'],detail=ref['detail'],legs=legs,
                             selected=ref['selected'],note=TRANSFER_NOTE if ref['timing'] in ('matched','unmatched','unknown') else ''))
    return dict(seq=app.sequence, ack=app.view_ack, tab=app.view_tab, kind=app.table.kind, values={k:v.get() for k,v in app.values.items()},
                flags={k:v.get() for k,v in app.flags.items()},weights=[round(v.get()) for v in app.weight_values],
                sort=app.sort.get(), status=app.status.get(),share=app.share_info.get(),summary=app.source_summary.get(),
                note=app.result_note.get(), empty=app.table.empty.options['text'],routes=routes,journeys=journeys,
                watches=app.watch_table.data,orders=app.order_table.data,sources=app.source_table.data,
                search=app.search_button.options['state']=='normal', cancel=app.cancel_button.options['state']=='normal',
                canShare=app.share_button.options['state']=='normal')


def dispatch(app, m):
    revision = m.get('revision')
    if type(revision) is int and revision > app.view_ack:
        app.view_ack = revision
        app.view_dirty = True
    modal = app.grab_current()
    if modal is not None:
        modal.winfo_toplevel().lift()
        return
    op = m['op']
    if op=='tab' and m['value'] in TABS: app.navigate(m['value']); return
    if op=='kind' and m.get('seq')==app.sequence and m['value'] in ('全部','铁路','机票','组合'):
        app.table.filter_kind(m['value']); return
    if op=='edit':
        k,v=m['key'],m['value']
        if k in ('date','budget') and isinstance(v,str) and len(v)<=80: app.values[k].set(v)
        elif k=='mode' and v in ('独立演示','多平台实查') and v!=app.values[k].get():
            app.values[k].set(v);app.invalidate()
        elif k in app.flags and isinstance(v,bool):app.flags[k].set(v)
        elif k=='weights' and isinstance(v,list) and len(v)==3 and all(type(x) is int and 0<=x<=100 for x in v):
            for var,n in zip(app.weight_values,v):var.set(n)
            app.sort.set(m['preset'] if m.get('preset') in ('均衡','价格优先','时间优先','舒适优先') else '自定义')
        return
    if op=='city' and m['key'] in ('from','to'):
        from region_picker import open_picker
        open_picker(app,m['key'],app.resource_root/'resources');return
    if op in ('details','simulate','add_watch','prepare_purchase','refresh_watch','remove_watch','watch_details','cancel_order','open_source','source_details'):
        table = (app.watch_table if op in ('refresh_watch','remove_watch','watch_details') else
                 app.order_table if op=='cancel_order' else app.source_table if op in ('open_source','source_details') else app.table)
        if m.get('seq')!=app.sequence or m.get('key') not in table.data:
            app.status.set('列表已更新，请重新选择记录。');return
        table.key=m['key']
        getattr(app,op)();return
    if op in ('km','map','verify'):
        if m.get('seq')!=app.sequence:return
        plan=app.journey_rows[m['key']]
        i=m['index']
        if type(i) is not int or not 0<=i<len(plan['legs']):return
        leg=plan['legs'][i]
        if op=='verify' and leg['type']=='train':app.verify_leg(leg)
        elif op=='map' and leg['type']=='ground':app.open_travel_url(leg['url'])
        elif op=='km' and leg['type']=='ground':
            text=str(m['value']).strip()
            k=ground_override_key(app.query,plan,i)
            if text:
                try:
                    km = float(text)
                except ValueError:
                    raise ValueError('预计公里数请输入有效数字，或留空恢复默认预算。') from None
                if not math.isfinite(km) or not 0<km<=3000:raise ValueError('预计公里数须大于 0 且不超过 3000。')
                leg['estimateKm']=app.ground_overrides[k]=km
            else:leg.pop('estimateKm',None);app.ground_overrides.pop(k,None)
            app.save_preferences();app.table.refresh_journeys()
        return
    if op in ('channels','browser_channels'):
        from account_channels import open_channels
        from channel_browser_ui import open_browser_channels
        (open_channels if op=='channels' else open_browser_channels)(app);return
    if op in ('share','unshare'):
        if app.token:app.command(op)
        return
    if op == 'hide_tray': return
    if op == 'quit_app': app.close(); return
    if op in ('search','cancel') and getattr(app,op+'_button').options['state']!='normal':return
    if op=='show_journeys' and m.get('seq')!=app.sequence:return
    if op in ('search','swap','cancel','show_journeys','show_purchase_drafts','qunar_details','refresh_state','copy_pair'):
        getattr(app,op)()


def run(app_class, activate_event=None):
    from desktop import start_activation_listener
    page_ready = False
    pending_show = False
    proc = None
    app = None

    class WebPlanner(app_class):
        def build_ui(self):
            setup(self)

        def show_results(self, data):
            if self.query['mode'] == 'demo':
                data = dict(data, routes=[with_demo_arrival(row) for row in data.get('routes', [])])
            super().show_results(data)

        def activate_window(self):
            nonlocal pending_show
            if self.browser_window and proc is not None and proc.poll() is None:
                if not page_ready:
                    pending_show = True
                    return
                try:
                    proc.stdin.write('SHOW\n')
                    proc.stdin.flush()
                except (BrokenPipeError, OSError):
                    pass
                return
            super().activate_window()

        def restore_legacy(self, reason):
            # Bootstrap may have supplied a date, enabled search or loaded records before the host failed.
            fields = {**self.values, **self.flags}
            weights, sort = self.weight_values, self.sort.get()
            search, share = self.search_button.options, self.share_button.options
            self.browser_window = False
            super().build_ui()
            for key, var in {**self.values, **self.flags}.items():
                var.set(fields[key].get())
            for var, old in zip(self.weight_values, weights):
                var.set(old.get())
            self.sort.set(sort)
            self.search_button.configure(**search)
            self.share_button.configure(**share)
            self.show_state(dict(watches=self.watches.values(), orders=self.orders.values()))
            self.result_note.set(f'{reason}。已切换到原桌面界面。下次也可用 --legacy-ui 启动。')
            self.paint_timer = self.last_window_size = None
            self.bind('<FocusIn>', self.schedule_window_repaint, add='+')
            self.bind('<Map>', self.schedule_window_repaint, add='+')
            self.bind('<Configure>', self.schedule_resize_repaint, add='+')
            self.activate_window()
    folder=(Path(sys._MEIPASS)/'desktop-window' if getattr(sys,'frozen',False)
            else Path(str(Path(__file__).resolve().parent)))
    icon=Path(sys.executable).parent/'app.ico' if getattr(sys,'frozen',False) else folder.parent/'assets/app.ico'
    app=WebPlanner(browser_window=True)
    stop_listener = start_activation_listener(activate_event, lambda: app.events.put(('activate', None)))
    try:
        proc=subprocess.Popen([str(folder/'TravelWindow.exe'),str(icon)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,text=True,encoding='utf8',creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:
        try:
            app.restore_legacy('无法启动 WebView2 宿主')
            app.mainloop()
        finally:
            stop_listener()
        return
    def received(line):
        nonlocal page_ready, pending_show
        if not app.browser_window:return
        try:
            m=json.loads(line)
            if m.get('op')=='ready':
                page_ready=True;app.view_dirty=True
                if pending_show:
                    pending_show=False
                    app.activate_window()
            elif m.get('op')=='close':
                if app.close() is not True:proc.stdin.write('KEEP\n');proc.stdin.flush()
            elif page_ready:
                dispatch(app,m)
        except (KeyError,ValueError,TypeError,IndexError) as exc:
            app.status.set(f'操作未完成，检查输入后重试。{exc}')
    def reader():
        for line in proc.stdout:app.events.put(('callback',(received,line)))
    threading.Thread(target=reader,daemon=True).start()
    def push():
        code = proc.poll()
        if code is not None:
            if code == 2 or not page_ready:
                app.restore_legacy(f'WebView2 首页启动失败（宿主退出码 {code}）')
                return
            if app.close() is not True:app.after(1000,push)
            return
        if page_ready and app.view_dirty:
            try:
                proc.stdin.write(json.dumps(snapshot(app),ensure_ascii=False)+'\n');proc.stdin.flush()
                app.view_dirty=False
            except (BrokenPipeError,OSError):pass
        app.after(120,push)
    app.after(100,push)
    try:app.mainloop()
    finally:
        stop_listener()
        try:
            if proc.poll() is None:proc.stdin.write('CLOSE\n')
            proc.stdin.close()
        except (OSError,ValueError):pass
        if proc.poll() is None:
            try:proc.wait(timeout=6)
            except subprocess.TimeoutExpired:proc.terminate()
