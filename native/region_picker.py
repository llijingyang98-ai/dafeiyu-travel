"""Province/city/county picker using the project's cached administrative data."""
import json
import tkinter as tk
from tkinter import ttk


def resolve_region(cities, name, province=''):
    matches = [c for c in cities if name in [c['name'], *c.get('aliases', [])]
               and (not province or c.get('province') == province)]
    return matches[0] if len(matches) == 1 else None


def open_picker(app, key, resource_root):
    import customtkinter as ctk
    window = ctk.CTkToplevel(app)
    window.title('选择出发地区' if key == 'from' else '选择到达地区')
    window.geometry('780x580'); window.minsize(680, 500)
    if not getattr(app, 'browser_window', False): window.transient(app)
    if hasattr(app, 'present_popup'): app.present_popup(window)
    from desktop_ui import BG, BLUE, BLUE_HOVER, INK, LINE, MUTED, SOFT, FONT, scaling
    window.configure(fg_color=BG)
    style = ttk.Style(window)
    style.configure('Region.Treeview', font=(FONT, 12), rowheight=round(30 * scaling(window)), background='white',
                    fieldbackground='white', foreground=INK, borderwidth=0, relief='flat')
    style.map('Region.Treeview', background=[('selected', SOFT)], foreground=[('selected', BLUE)])
    style.layout('Region.Treeview', [('Treeview.treearea', {'sticky': 'nswe'})])
    regions = json.loads((resource_root / 'regions.json').read_text(encoding='utf-8'))
    title = ctk.CTkLabel(window, text='按省 / 市 / 县选择，或搜索城市', font=(FONT, 18, 'bold'), text_color=INK)
    title.pack(anchor='w', padx=22, pady=(18, 10))
    search = ctk.CTkEntry(window, placeholder_text='搜索中文、拼音或机场代码', height=40, fg_color='white', border_width=1, border_color=LINE, corner_radius=10, text_color=INK, font=(FONT, 13))
    search.pack(fill='x', padx=22)
    results = ttk.Treeview(window, show='tree', height=4, selectmode='browse', style='Region.Treeview')
    candidates = {}
    body = ctk.CTkFrame(window, fg_color='transparent'); body.pack(fill='both', expand=True, padx=22, pady=12)
    trees = []
    for col, text in enumerate(['省 / 自治区', '地级市 / 州', '县 / 区 / 县级市']):
        body.grid_columnconfigure(col, weight=1, uniform='region'); body.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(body, text=text, anchor='w', text_color=MUTED, font=(FONT, 12, 'bold')).grid(row=0, column=col, sticky='ew', padx=6, pady=(0, 6))
        frame = ctk.CTkFrame(body, fg_color='white', corner_radius=12, border_width=1, border_color=LINE); frame.grid(row=1, column=col, sticky='nsew', padx=6)
        tree = ttk.Treeview(frame, show='tree', selectmode='browse', height=10, style='Region.Treeview')
        scroll = ctk.CTkScrollbar(frame, command=tree.yview, width=12, fg_color='white', button_color='#cfd9e6', button_hover_color='#b3c2d6'); tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y', padx=(0, 4), pady=8); tree.pack(side='left', fill='both', expand=True, padx=(8, 0), pady=8); trees.append(tree)
    hint = ctk.CTkLabel(window, text='县区按自身查询，不自动替换为上级城市。', text_color='#58687d', wraplength=720, justify='left')
    hint.pack(fill='x', padx=22, pady=5)
    chosen = [None]; current_province = ['']; current_city = [None]
    chosen_scope = [None]
    def choose(name, province=''):
        chosen_scope[0] = None
        chosen[0] = resolve_region(app.cities, name, province)
        city = chosen[0]
        hint.configure(text=(f"已选 {city['name']} · 铁路站码{'已收录' if city.get('railCode') else '未收录'} · 机场参考码{'已收录' if city.get('cityCode') else '未收录'}；能否直达以查询为准。" if city else f'{name}暂未收录可查询的交通地点。请选择已收录地点，或明确选择上级全市查询。'))
        apply.configure(state='normal' if city else 'disabled')
    def choose_scope(province, city='', county=''):
        chosen[0] = None
        label = province + ' / ' + (city or '全部市县') + ' / ' + (county or '全部县区')
        chosen_scope[0] = dict(province=province, city=city, county=county, label=label)
        hint.configure(text=label + '\n使用后列出全部地点；未登记交通代码的地点也保留并说明。')
        apply.configure(state='normal')
    def load(tree, rows):
        tree.delete(*tree.get_children())
        for i, row in enumerate(rows): tree.insert('', 'end', iid=str(i), text=row['name'])
    def select_province(_=None):
        if not trees[0].selection(): return
        trees[0].see(trees[0].selection()[0])
        province = regions[int(trees[0].selection()[0])]; current_province[0] = province['name']
        current_city[0] = None; load(trees[1], province.get('children', [])); trees[2].delete(*trees[2].get_children())
        choose_scope(province['name'])
    def select_city(_=None):
        if not trees[1].selection(): return
        trees[1].see(trees[1].selection()[0])
        province = regions[int(trees[0].selection()[0])]
        city = province['children'][int(trees[1].selection()[0])]; current_city[0] = city
        counties = [{'name': '全市（不限县区）'}, *city.get('children', [])]; load(trees[2], counties)
        choose_scope(province['name'], city['name'])
    def select_county(_=None):
        if not trees[2].selection(): return
        index = int(trees[2].selection()[0])
        if index == 0: select_city(); return
        choose_scope(current_province[0], current_city[0]['name'], current_city[0]['children'][index-1]['name'])
    def find(_=None):
        text = search.get().strip().lower(); candidates.clear(); results.delete(*results.get_children())
        if not text: results.pack_forget(); return
        results.pack(fill='x', padx=22, pady=(8, 0), before=body)
        for city in app.cities:
            if any(text in str(v).lower() for v in [city['name'], *city.get('aliases', []), city.get('pinyin', ''), city.get('cityCode', '')]):
                ident = str(len(candidates)); candidates[ident] = city
                results.insert('', 'end', iid=ident, text=f"{city['name']}  /  {city.get('province') or '交通地点'}")
                if len(candidates) >= 40: break
    def select_result(_=None):
        if results.selection():
            city = candidates[results.selection()[0]]; choose(city['name'], city.get('province', ''))
    def confirm():
        if chosen_scope[0]:
            app.region_scopes[key] = chosen_scope[0]; app.values[key].set(chosen_scope[0]['label']); window.destroy()
        elif chosen[0]:
            app.region_scopes.pop(key, None); app.values[key].set(chosen[0]['name']); window.destroy()
    apply = ctk.CTkButton(window, text='使用此地区', command=confirm, state='disabled', fg_color=BLUE, hover_color=BLUE_HOVER, text_color_disabled='#c9d6e8', corner_radius=10, height=40, width=140, font=(FONT, 13, 'bold'))
    apply.pack(anchor='e', padx=22, pady=(8, 18))
    for tree, callback in zip(trees, [select_province, select_city, select_county]): tree.bind('<<TreeviewSelect>>', callback)
    results.bind('<<TreeviewSelect>>', select_result); results.bind('<Double-1>', lambda _: confirm())
    search.bind('<KeyRelease>', find)
    load(trees[0], regions)
    window.after(50, lambda: (window.grab_set(), search.focus_set()))
