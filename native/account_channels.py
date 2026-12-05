"""Explicit official account authorization and one-shot fare queries."""
import tkinter as tk
from tkinter import messagebox
import webbrowser
import customtkinter as ctk


def open_channels(app):
    from desktop_ui import label, button
    old = getattr(app, 'channel_window', None)
    if old and old.winfo_exists():
        old.lift()
        return
    window = ctk.CTkToplevel(app)
    app.channel_window = window
    window.title('账号渠道 · 官方网页登录授权')
    window.geometry('760x510')
    if not getattr(app, 'browser_window', False): window.transient(app)
    if hasattr(app, 'present_popup'): app.present_popup(window)
    body = ctk.CTkFrame(window, fg_color='transparent')
    body.pack(fill='both', expand=True, padx=24, pady=22)
    label(body, '连接自己的平台账号', size=22, bold=True).pack(anchor='w')
    label(body, '登录和授权在官方网页完成。凭据仅保留在本次电脑程序内，退出后清除。', wraplength=690).pack(anchor='w', pady=(10, 20))
    selected = tk.StringVar(value='途牛')
    ctk.CTkOptionMenu(body, values=['途牛', '飞常准'], variable=selected).pack(anchor='w')
    status = tk.StringVar(value='正在读取渠道状态…')
    label(body, '', textvariable=status, justify='left', wraplength=690).pack(fill='x', pady=20)
    states = {}
    busy = [False]

    def channel_id():
        return 'tuniu' if selected.get() == '途牛' else 'variflight'

    def show(data):
        if not window.winfo_exists():
            return
        states.update({row['id']: row for row in data.get('channels', [])})
        row = states.get(channel_id(), {})
        status.set(row.get('detail', '未连接') + '\n\n查询额度：' + row.get('cost', '待平台确认'))

    def refresh():
        if not window.winfo_exists():
            return
        app.api('/api/channels', callback=show)

    def finish(data):
        busy[0] = False
        if not window.winfo_exists():
            return
        url = data.get('authorizationUrl', '')
        if url.startswith(('https://openapi.tuniu.cn/', 'https://ai.variflight.com/')):
            webbrowser.open(url)
        status.set(data.get('detail', '操作已完成'))
        refresh()

    def failed(message):
        busy[0] = False
        if window.winfo_exists():
            status.set(str(message))

    def connect():
        if busy[0]:
            return
        busy[0] = True
        status.set('正在连接官方授权服务…')
        app.api('/api/channels/' + channel_id() + '/connect', {}, callback=finish, error=failed)

    def disconnect():
        app.api('/api/channels/' + channel_id() + '/disconnect', {}, callback=lambda _: refresh(), error=failed)

    def query():
        if busy[0]:
            return
        current = getattr(app, 'query', None)
        if not current or current.get('mode') != 'real':
            messagebox.showinfo('先选择行程', '请先在行程规划页查询一次真实行程，再回来查账号渠道。', parent=window)
            return
        row = states.get(channel_id(), {})
        if row.get('state') != 'connected':
            status.set('请先完成网页登录授权，再刷新状态。')
            return
        text = f"查询 {current['from']} → {current['to']} / {current['date']}\n\n{row.get('cost', '')}\n仅查询一次，不会自动重试。是否查询？"
        if not messagebox.askyesno('确认本次查询', text, parent=window):
            return
        busy[0] = True
        status.set('正在读取官方工具返回…')

        def result(data):
            busy[0] = False
            q = data['query']
            app.show_text(data['source'] + ' · 官方工具参考返回', f"{q['from']} → {q['to']} / {q['date']}\n采集：{data['fetchedAt']}\n{data['note']}\n\n{data['referenceText']}")
            refresh()

        app.api('/api/channels/' + channel_id() + '/query', {**current, 'acknowledgeCost': True}, callback=result, error=failed)

    actions = ctk.CTkFrame(body, fg_color='transparent')
    actions.pack(fill='x', pady=8)
    for title, action in [('网页登录授权', connect), ('刷新状态', refresh), ('查询本次行程', query), ('断开账号', disconnect)]:
        button(actions, title, action, width=135).pack(side='left', padx=(0, 10))
    label(body, '返回内容先单独展示。完成机场、日期和税费字段核验后，才能进入价格比较。\n携程、去哪儿机票和海航仍可从来源列表打开官方网页购票。', wraplength=690, justify='left').pack(anchor='w', pady=20)
    selected.trace_add('write', lambda *_: refresh())
    refresh()
