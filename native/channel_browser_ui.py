"""Desktop controls for official visible-browser flight reference checks."""
import json
import os
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox
import customtkinter as ctk


from channel_links import channel_url


def open_browser_channels(app):
    from desktop_ui import label, button
    active = getattr(app, 'channel_browser_window', None)
    if active and active.winfo_exists():
        active.lift()
        return
    window = ctk.CTkToplevel(app)
    app.channel_browser_window = window
    window.title('携程 / 去哪儿机票 / 海航 · 网页核对助手')
    window.geometry('780x460')
    window.configure(fg_color='#eef2f7')
    if not getattr(app, 'browser_window', False): window.transient(app)
    if hasattr(app, 'present_popup'): app.present_popup(window)
    body = ctk.CTkFrame(window, fg_color='transparent')
    body.pack(fill='both', expand=True, padx=24, pady=24)
    label(body, '在官方网页登录并核对', size=22, bold=True).pack(anchor='w')
    label(body, '本人登录、查询行程后，可读取可见航班信息；摘录单独展示，未核验前不加入排名。', wraplength=720).pack(anchor='w', pady=16)
    choice = tk.StringVar(value='携程')
    ctk.CTkOptionMenu(body, values=['携程', '去哪儿机票', '海航'], variable=choice).pack(anchor='w')
    status = tk.StringVar(value='先在行程规划页查询真实行程，再打开独立浏览器。')
    label(body, '', textvariable=status, anchor='w', justify='left', wraplength=720).pack(fill='x', pady=20)
    session = {'process': None, 'reading': False}

    def send(command):
        process = session['process']
        if not process or process.poll() is not None:
            status.set('请先打开查询浏览器。')
            return
        if command in ('read', 'query') and session['reading']:
            return
        try:
            process.stdin.write(json.dumps({'command': command}) + '\n')
            process.stdin.flush()
            if command in ('read', 'query'):
                session['reading'] = True
                status.set('正在读取可见航班信息…' if command == 'read' else '正在打开所选行程查询页…')
        except OSError:
            status.set('查询浏览器已关闭。')

    def event(value, process):
        if process is not session['process'] or not window.winfo_exists():
            return
        if value['event'] in ('ready', 'reference', 'error', 'closed'):
            session['reading'] = False
        if value['event'] == 'reference':
            q = value['query']
            app.show_text('网页航班摘录 · 逐条待核验', f"计划：{q['from']} → {q['to']} / {q['date']}\n{value['note']}\n\n" + '\n\n────────\n\n'.join(value['snippets']))
            status.set(f"已读到 {len(value['snippets'])} 段网页信息；尚未核验为本次行程报价。")
        else:
            status.set(value.get('message', '请在官网继续操作。'))

    def start():
        process = session['process']
        if process and process.poll() is None:
            status.set('请先关闭当前查询浏览器，再切换平台或行程。')
            return
        query = getattr(app, 'query', None)
        if not query or query.get('mode') != 'real':
            messagebox.showinfo('先选择行程', '请先查询一次真实行程。', parent=window)
            return
        channel = {'携程': 'ctrip', '去哪儿机票': 'qunar-flight', '海航': 'hnair'}[choice.get()]
        env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1')
        try:
            process = subprocess.Popen([os.environ.get('TRAVEL_BROWSER_PYTHON', 'python'), str(app.resource_root / 'native/channel_browser.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8', env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            process.stdin.write(json.dumps({'channel': channel, 'query': dict(query), 'url': channel_url(channel, query, app.cities)}) + '\n')
            process.stdin.flush()
        except OSError:
            status.set('无法启动查询助手，请检查电脑采集环境。')
            return
        session['process'] = process
        app.channel_browser_process = process
        status.set(f"正在打开 {choice.get()}：{query['from']} → {query['to']} / {query['date']}。海航需在官网手动选择行程。")

        def read():
            for line in process.stdout:
                try:
                    value = json.loads(line)
                    app.events.put(('callback', (lambda v, p=process: event(v, p), value)))
                except ValueError:
                    pass
            app.events.put(('callback', (lambda v: event(v, process), {'event': 'closed', 'message': '查询浏览器已关闭，本次会话已清除。'})))
        threading.Thread(target=read, daemon=True).start()

    actions = ctk.CTkFrame(body, fg_color='transparent')
    actions.pack(fill='x')
    for title, action in [('打开官网登录', start), ('查询所选行程', lambda: send('query')), ('读取航班页', lambda: send('read')), ('关闭浏览器', lambda: send('close'))]:
        button(actions, title, action, width=150).pack(side='left', padx=(0, 12))
    label(body, '程序不填写密码、不处理验证码、不点击购买或支付。关闭此窗口会关闭独立查询浏览器。', wraplength=720).pack(anchor='w', pady=22)

    def close():
        send('close')
        process = session['process']
        if process and process.stdin:
            try: process.stdin.close()
            except OSError: pass
        window.destroy()
    window.protocol('WM_DELETE_WINDOW', close)
