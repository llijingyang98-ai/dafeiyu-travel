"""Native planner layout: blue shell, search card and ticket-style result cards."""
import tkinter as tk
from tkinter import ttk
import customtkinter as ctk
from pathlib import Path
import sys
from datetime import date, timedelta
from region_picker import open_picker
from customtkinter.windows.widgets.core_rendering import CTkCanvas, DrawEngine

BLUE = '#2459a6'
BLUE_HOVER = '#1c4a8c'
SHELL_HOVER = '#2f66b3'
SHELL_TEXT = '#dbe7f7'
INK = '#152238'
MUTED = '#58687d'
SUBTLE = '#6b7a8f'
BG = '#eef2f7'
LINE = '#e0e7f0'
DIVIDER = '#edf1f6'
SOFT = '#e8f0fb'
SOFT_HOVER = '#d9e6f8'
FIELD = '#f3f6fb'
FIELD_HOVER = '#e8eef7'
TRACK = '#e3e9f2'
GOOD, GOOD_BG = '#17703f', '#e5f4eb'
WARN, WARN_BG = '#9a5b06', '#fcf1de'
BAD, BAD_BG = '#b42318', '#fdeceb'
FONT = 'Microsoft YaHei UI'
PANEL_SCROLL = dict(scrollbar_button_color='#e3e9f1', scrollbar_button_hover_color='#c9d4e3')
LIST_SCROLL = dict(scrollbar_button_color='#c9d4e3', scrollbar_button_hover_color='#a9b9cf')


class DesktopScrollFrame(ctk.CTkScrollableFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        if sys.platform != 'win32':
            return
        from windows_paint import repaint_on_move
        scroll_bg = None
        fg = getattr(self, '_fg_color', None)
        if isinstance(fg, (list, tuple)):
            fg = fg[0] if fg else None
        if isinstance(fg, str) and fg != 'transparent':
            try:
                r, g, b = (value // 257 for value in self.winfo_rgb(fg))
                scroll_bg = r | (g << 8) | (b << 16)
            except Exception:
                pass
        repaint_on_move(self.winfo_id(), scroll_background=scroll_bg)
        # The CTk thumb forces an idle redraw before moving the canvas on every drag event.
        position = self._scrollbar.grid_info()
        self._scrollbar.destroy()
        self._scrollbar = ttk.Scrollbar(
            self._parent_frame, orient='vertical', command=self._parent_canvas.yview,
        )
        self._scrollbar.grid(**position)
        self._parent_canvas.configure(yscrollcommand=self._scrollbar.set)

    def bind_thumb_drag(self, on_start, on_end):
        if not isinstance(self._scrollbar, ttk.Scrollbar):
            return
        bar = self._scrollbar
        canvas = self._parent_canvas
        dragging = False
        pending = None
        frame_timer = None

        def start(event):
            nonlocal dragging
            if bar.identify(event.x, event.y) == 'thumb':
                dragging = True
                on_start()

        def apply_position():
            nonlocal pending, frame_timer
            frame_timer = None
            if pending is not None:
                canvas.yview_moveto(pending)
                pending = None
                self.repaint_viewport()

        def scroll(action, *values):
            nonlocal pending, frame_timer
            if dragging and action == 'moveto':
                pending = float(values[0])
                if frame_timer is None:
                    frame_timer = canvas.after(16, apply_position)
            else:
                canvas.yview(action, *values)

        def finish(_):
            nonlocal dragging, pending
            if not dragging:
                return
            dragging = False
            if frame_timer is not None:
                canvas.after_cancel(frame_timer)
            apply_position()
            on_end()
            canvas.after_idle(self.repaint_viewport)

        bar.configure(command=scroll)
        bar.bind('<ButtonPress-1>', start, add='+')
        bar.bind('<ButtonRelease-1>', finish, add='+')

    def repaint_viewport(self):
        if self._parent_canvas.winfo_exists():
            import ctypes
            hwnd = ctypes.c_void_p(self._parent_canvas.winfo_id())
            # Invalidate the viewport and its child windows after Windows finishes moving them.
            ctypes.windll.user32.RedrawWindow(hwnd, None, None, 0x0081)  # INVALIDATE | ALLCHILDREN


def matching_reference(row, references, travel_date):
    if row.get('simulated') is not False or row.get('type') != 'train': return None
    arrival_date = (date.fromisoformat(travel_date) + timedelta(days=row.get('arrivalDay', 0))).isoformat()
    for ref in references:
        if (ref.get('date') == travel_date and ref.get('trainNo') == row.get('code')
            and ref.get('stationA') == row.get('stationA') and ref.get('stationB') == row.get('stationB')
            and ref.get('seat') == row.get('seat')
            and ref.get('departAt', '').replace('T', ' ')[:16] == travel_date + ' ' + row.get('dep', '')
            and ref.get('arriveAt', '').replace('T', ' ')[:16] == arrival_date + ' ' + row.get('arrivalTime', '')):
            return ref
    return None


def label(parent, text='', size=14, color=INK, bold=False, **kwargs):
    return ctk.CTkLabel(parent, text=text, font=(FONT, size, 'bold' if bold else 'normal'), text_color=color, **kwargs)


def button(parent, text, command, primary=False, ghost=False, **kwargs):
    if primary:
        style = dict(fg_color=BLUE, hover_color=BLUE_HOVER, text_color='white', text_color_disabled='#c9d6e8', border_width=0)
    elif ghost:
        style = dict(fg_color='transparent', hover_color=SOFT, text_color=BLUE, text_color_disabled='#a7b3c3', border_width=0)
    else:
        style = dict(fg_color='white', hover_color=SOFT, text_color=BLUE, text_color_disabled='#a7b3c3', border_width=1, border_color=LINE)
    style.update(height=36, corner_radius=8, font=(FONT, 13, 'bold' if primary else 'normal'))
    style.update(kwargs)
    return ctk.CTkButton(parent, text=text, command=command, **style)


def card(parent, **kwargs):
    style = dict(fg_color='white', corner_radius=14, border_width=1, border_color=LINE)
    style.update(kwargs)
    return ctk.CTkFrame(parent, **style)


def chip(parent, text, color=BLUE, bg=SOFT, size=11):
    return ctk.CTkLabel(parent, text=text, font=(FONT, size), text_color=color, fg_color=bg, corner_radius=6, height=22)


def availability(row):
    state = row.get('availability')
    if state == 'available': return '有票', GOOD, GOOD_BG
    if state == 'unavailable': return '无票', BAD, BAD_BG
    return '余票待核实', WARN, WARN_BG


def scaling(widget):
    try: return float(ctk.ScalingTracker.get_widget_scaling(widget))
    except Exception: return 1.0


def logo_canvas(parent, bg, s):
    n = round(30 * s); r = 8 * s
    canvas = tk.Canvas(parent, width=n, height=n, bg=bg, highlightthickness=0)
    canvas.create_polygon([r, 0, n - r, 0, n, 0, n, r, n, n - r, n, n, n - r, n, r, n, 0, n, 0, n - r, 0, r, 0, 0], smooth=True, fill='white', outline='')
    width = max(2, round(2.6 * s))
    canvas.create_line(9 * s, 21 * s, 21 * s, 9 * s, fill=BLUE, width=width, capstyle='round')
    canvas.create_line(12 * s, 9 * s, 21 * s, 9 * s, 21 * s, 18 * s, fill=BLUE, width=width, capstyle='round', joinstyle='round')
    return canvas


def brand_mark(parent, s):
    icon = Path(sys.executable).parent / 'app.ico' if getattr(sys, 'frozen', False) else Path(str(Path(__file__).with_name('app.ico')))
    try:
        from PIL import Image
        return ctk.CTkLabel(parent, text='', image=ctk.CTkImage(light_image=Image.open(icon).convert('RGBA'), size=(34, 34)))
    except Exception:
        return logo_canvas(parent, BLUE, s)


def swap_control(parent, command, s):
    n = round(34 * s)
    canvas = tk.Canvas(parent, width=n, height=n, bg='white', highlightthickness=0, cursor='hand2')
    ring = canvas.create_oval(1, 1, n - 2, n - 2, outline=LINE, width=max(1, round(s)), fill='white')
    width = max(2, round(1.6 * s)); shape = (5 * s, 6 * s, 2.5 * s)
    canvas.create_line(n * .3, n * .4, n * .7, n * .4, fill=BLUE, width=width, arrow='last', arrowshape=shape)
    canvas.create_line(n * .7, n * .6, n * .3, n * .6, fill=BLUE, width=width, arrow='last', arrowshape=shape)
    canvas.bind('<Button-1>', lambda e: command())
    canvas.bind('<Enter>', lambda e: canvas.itemconfigure(ring, fill=SOFT, outline=SOFT_HOVER))
    canvas.bind('<Leave>', lambda e: canvas.itemconfigure(ring, fill='white', outline=LINE))
    return canvas


def field_tile(parent, title):
    tile = ctk.CTkFrame(parent, fg_color=FIELD, corner_radius=10)
    label(tile, title, size=11, color=MUTED).pack(anchor='w', padx=14, pady=(8, 0))
    return tile


def clickable_tile(tile, field, command):
    def paint(color):
        tile.configure(fg_color=color); field.configure(fg_color=color, hover_color=color)
    caption = tile.winfo_children()[0]
    for widget in (tile, caption, field):
        widget.bind('<Enter>', lambda e: paint(FIELD_HOVER), add='+')
        widget.bind('<Leave>', lambda e: paint(FIELD), add='+')
    for widget in (tile, caption):
        widget.bind('<Button-1>', lambda e: command(), add='+')
        widget.configure(cursor='hand2')


class CardCanvas(CTkCanvas):
    """A whole card drawn on one canvas, so scrolling moves one native window per card instead of dozens."""
    def __init__(self, parent, layout, on_select=None, bg=BG):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, height=120)
        self.s = scaling(parent); self.layout = layout; self.selected = False
        self.drawn_width = 0; self.button_count = 0; self.engine = DrawEngine(self)
        self.button_bindings = []
        self.bind('<Configure>', self.on_configure)
        self.resize_timer = None
        if on_select: self.bind('<Button-1>', lambda e: on_select(), add='+')

    def pack_in_list(self, gap=12):
        self.pack(fill='x', pady=(0, round(gap * self.s)), padx=(0, round(8 * self.s)))

    def on_configure(self, event):
        if event.width != self.drawn_width and self.resize_timer is None:
            self.resize_timer = self.after_idle(self.draw_current_width)

    def draw_current_width(self):
        self.resize_timer = None
        if self.winfo_width() != self.drawn_width:
            self.redraw()

    def destroy(self):
        if self.resize_timer is not None:
            self.after_cancel(self.resize_timer)
        super().destroy()

    def redraw(self, width=None):
        width = width or self.winfo_width()
        if width < 40: return
        for tag, event, binding in self.button_bindings:
            self.tag_unbind(tag, event, binding)
        self.button_bindings.clear()
        self.drawn_width = width; self.delete('all'); self.button_count = 0
        self._aa_circle_canvas_ids.clear()
        self.configure(cursor='')
        pixels = max(1, round(self.layout(self, width / self.s) * self.s))
        self.engine.draw_rounded_rect_with_border(width, pixels, round(14 * self.s), max(1, round(self.s)))
        self.itemconfig('inner_parts', fill='white', outline='white'); self.paint_border()
        self.tag_lower('inner_parts'); self.tag_lower('border_parts')
        if round(float(self.cget('height'))) != pixels: self.configure(height=pixels)

    def paint_border(self):
        color = BLUE if self.selected else LINE
        self.itemconfig('border_parts', fill=color, outline=color)

    def set_selected(self, on):
        self.selected = on; self.paint_border()

    def font(self, size, bold=False):
        return (FONT, -max(1, round(size * self.s)), 'bold' if bold else 'normal')

    def text(self, x, y, value, size=13, color=INK, bold=False, anchor='nw', wrap=0, justify='left', tags=()):
        return self.create_text(x * self.s, y * self.s, text=value, font=self.font(size, bold), fill=color, anchor=anchor,
                                width=wrap * self.s if wrap else 0, justify=justify, tags=tags)

    def box(self, item):
        x1, y1, x2, y2 = self.bbox(item)
        return x1 / self.s, y1 / self.s, x2 / self.s, y2 / self.s

    def rrect(self, x1, y1, x2, y2, radius, **kwargs):
        s = self.s; x1, y1, x2, y2 = x1 * s, y1 * s, x2 * s, y2 * s
        r = max(1, min(radius * s, (x2 - x1) / 2, (y2 - y1) / 2))
        points = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.create_polygon(points, smooth=True, splinesteps=16, **kwargs)

    def chip(self, x, y, value, color=BLUE, bg=SOFT, size=11, anchor='nw'):
        item = self.text(0, 0, value, size, color)
        x1, y1, x2, y2 = self.box(item); width, height = x2 - x1 + 16, y2 - y1 + 6
        left = x if anchor == 'nw' else x - width if anchor == 'ne' else x - width / 2
        self.coords(item, (left + 8) * self.s, (y + 3) * self.s)
        self.tag_lower(self.rrect(left, y, left + width, y + height, 6, fill=bg, outline=bg), item)
        return left, y, left + width, y + height

    def button(self, x1, y1, x2, y2, value, command, kind='secondary'):
        self.button_count += 1; tag = f'button{self.button_count}'
        fill, hover, color, outline = {'primary': (BLUE, BLUE_HOVER, 'white', BLUE), 'secondary': ('white', SOFT, BLUE, LINE),
                                       'ghost': ('white', SOFT, BLUE, 'white')}[kind]
        shape = self.rrect(x1, y1, x2, y2, 8, fill=fill, outline=outline, width=max(1, round(self.s)), tags=(tag,))
        self.text((x1 + x2) / 2, (y1 + y2) / 2, value, 13, color, bold=kind == 'primary', anchor='center', tags=(tag,))
        def enter(_):
            self.itemconfig(shape, fill=hover, outline=LINE if kind == 'secondary' else hover); self.configure(cursor='hand2')
        def leave(_):
            self.itemconfig(shape, fill=fill, outline=outline); self.configure(cursor='')
        for event, callback in (('<Enter>', enter), ('<Leave>', leave), ('<Button-1>', lambda e: self.after_idle(command))):
            self.button_bindings.append((tag, event, self.tag_bind(tag, event, callback)))


def mark_selected(item, on):
    if isinstance(item, CardCanvas): item.set_selected(on)
    else: item.configure(border_color=BLUE if on else LINE)


class Pages:
    def __init__(self, pages): self.pages = pages
    def select(self, page):
        for frame in self.pages.values(): frame.grid_remove()
        page.grid(row=0, column=0, sticky='nsew')


class FilterChips:
    def __init__(self, parent, values, command):
        self.frame = ctk.CTkFrame(parent, fg_color=TRACK, corner_radius=10)
        self.buttons = {}
        for value in values:
            chip_button = ctk.CTkButton(self.frame, text=value, width=56, height=30, corner_radius=8, font=(FONT, 12),
                                        fg_color='transparent', hover_color='#d5deea', text_color=MUTED,
                                        command=lambda v=value: command(v))
            chip_button.pack(side='left', padx=2, pady=2); self.buttons[value] = chip_button

    def set(self, value):
        for name, chip_button in self.buttons.items():
            on = name == value
            chip_button.configure(fg_color='white' if on else 'transparent', hover_color='white' if on else '#d5deea',
                                  text_color=BLUE if on else MUTED, font=(FONT, 12, 'bold' if on else 'normal'))


class RouteList:
    def __init__(self, app, parent):
        self.app = app; self.items = {}; self.selected = []
        self.data = {}; self.page = 0; self.page_size = 6; self.pending = None
        self.dragging = False
        self.journey_refresh_pending = False
        self.kind = '全部'
        pager = ctk.CTkFrame(parent, fg_color='transparent'); pager.pack(fill='x', pady=(0, 10))
        self.kinds = FilterChips(pager, ['全部', '铁路', '机票', '组合'], self.filter_kind)
        self.kinds.frame.pack(side='left'); self.kinds.set('全部')
        self.next = button(pager, '下一页', lambda: self.turn(1), width=68, height=32); self.next.pack(side='right')
        self.page_label = label(pager, '暂无方案', size=12, color=MUTED); self.page_label.pack(side='right', padx=10)
        self.previous = button(pager, '上一页', lambda: self.turn(-1), width=68, height=32); self.previous.pack(side='right')
        self.frame = DesktopScrollFrame(parent, fg_color='transparent', corner_radius=0, **LIST_SCROLL)
        self.frame.pack(fill='both', expand=True)
        self.frame.bind_thumb_drag(self.start_drag, self.end_drag)
        self.empty = label(self.frame, '选择城市和日期，查找下一程。', color=MUTED, height=160)
        self.empty.pack(fill='x')

    def get_children(self): return tuple(self.data)
    def selection(self): return tuple(self.selected)
    def selection_set(self, key):
        self.selected = [key]
        for ident, frame in self.items.items(): mark_selected(frame, ident == key)
    def bind(self, *_): pass
    def delete(self, *keys):
        for key in keys:
            self.data.pop(key, None)
            if key in self.items: self.items.pop(key).destroy()
        self.selected = []
        self.page = 0
        self.schedule()
        if not self.items and self.empty.winfo_exists(): self.empty.pack(fill='x')

    def insert(self, parent, position, iid, values):
        self.data[iid] = values
        self.schedule()

    def schedule(self):
        if self.pending is None: self.pending = self.frame.after_idle(self.render_page)

    def start_drag(self):
        self.dragging = True

    def end_drag(self):
        self.dragging = False
        if self.journey_refresh_pending:
            self.refresh_journeys()

    def refresh_journeys(self):
        if self.dragging:
            self.journey_refresh_pending = True
            return
        self.journey_refresh_pending = False
        for key, card in self.items.items():
            if key.startswith('journey:'):
                card.redraw()

    def turn(self, delta):
        self.page = max(0, min((len(self.visible_keys())-1)//self.page_size, self.page+delta))
        self.schedule()

    def filter_kind(self, kind):
        self.kinds.set(kind)
        self.kind = kind; self.page = 0; self.schedule()

    def visible_keys(self):
        return [key for key in self.data if self.kind == '全部' or
                (self.kind == '组合' if key.startswith('journey:') else self.kind != '组合' and
                 (self.kind == '机票') == (bool(self.app.rows[key].get('offers')) or self.app.rows[key].get('type') == 'flight'))]

    def render_page(self):
        self.pending = None
        for box in self.items.values(): box.destroy()
        self.items.clear()
        keys = self.visible_keys()
        total = len(keys); pages = max(1, (total+self.page_size-1)//self.page_size)
        self.page = min(self.page, pages-1)
        self.page_label.configure(text=f'第 {self.page+1} / {pages} 页 · 共 {total} 条' if total else '暂无方案')
        self.previous.configure(state='normal' if self.page else 'disabled')
        self.next.configure(state='normal' if self.page+1 < pages else 'disabled')
        for iid in keys[self.page*self.page_size:(self.page+1)*self.page_size]:
            self.render_card(iid, self.data[iid])
        self.frame._parent_canvas.yview_moveto(0)
        if not total: self.empty.pack(fill='x')

    def render_card(self, iid, values):
        self.empty.pack_forget()
        if iid.startswith('journey:'):
            self.app.render_journey_card(self.frame, iid)
            return
        row = self.app.rows[iid]
        box = CardCanvas(self.frame, lambda c, w: self.draw_route(c, w, iid, row, values), on_select=lambda: self.selection_set(iid))
        box.pack_in_list(); self.items[iid] = box

    def draw_route(self, c, w, iid, row, values):
        flight = bool(row.get('offers')); demo = row.get('simulated') is not False
        rw = 196 if w >= 560 else 150
        right = w - 20; side = right - rw; left_edge = side - 36
        title = c.text(20, 18, ('演示 · ' if demo else '') + row.get('code', row.get('flightNo', '')), 15, bold=True)
        seat = row.get('seat', row.get('cabin', ''))
        if seat: c.text(c.box(title)[2] + 8, 20, seat, 13, MUTED)
        tag = '虚构数据' if demo else row['offers'][0].get('source','机票') + ' · 税费未知' if flight else '12306 · 席别参考价'
        c.chip(left_edge, 17, tag, anchor='ne')
        top = 54
        dep = c.text(20, top, row.get('dep', ''), 24, bold=True)
        arrival = row.get('arrivalTime', '') + (' +' + str(row['arrivalDay']) + '天' if row.get('arrivalDay') else '')
        arr = c.text(left_edge, top, arrival, 24, bold=True, anchor='ne')
        mid_left, mid_right = c.box(dep)[2] + 18, c.box(arr)[0] - 18; middle = (mid_left + mid_right) / 2
        minutes = row.get('minutes', 0)
        c.text(middle, top + 1, f'{minutes//60}小时{minutes%60}分', 11, MUTED, anchor='n')
        if mid_right > mid_left: c.create_rectangle(mid_left * c.s, (top + 21) * c.s, mid_right * c.s, (top + 23) * c.s, fill='#cdd8e6', outline='')
        state_text, state_color, state_bg = availability(row)
        c.chip(middle, top + 29, state_text, state_color, state_bg, anchor='n')
        station = c.text(20, top + 38, row.get('stationA', ''), 12, MUTED)
        c.text(left_edge, top + 38, row.get('stationB', ''), 12, MUTED, anchor='ne')
        left_bottom = max(c.box(station)[3], top + 52)
        price = c.text(right, 14, values[4], 24, BLUE, bold=True, anchor='ne')
        note = c.text(right, c.box(price)[3] + 2, '演示金额，无真实扣款' if demo else '不含两端接驳 · 最终价格请到平台核对', 11, SUBTLE,
                      anchor='ne', wrap=rw, justify='right')
        y = c.box(note)[3] + 10
        def run(action): self.selection_set(iid); action()
        if demo or row.get('supportsWatch') is not False:
            c.button(side, y, right, y + 34, '模拟购买' if demo else '监测票价', lambda: run(self.app.simulate if demo else self.app.add_watch), 'primary'); y += 40
        if demo: c.button(side, y, right, y + 30, '查看详情', lambda: run(self.app.details), 'ghost')
        else:
            half = (rw - 6) / 2
            c.button(side, y, side + half, y + 30, '查看详情', lambda: run(self.app.details), 'ghost')
            c.button(side + half + 6, y, right, y + 30, '准备购票', lambda: run(self.app.prepare_purchase), 'ghost')
        bottom = max(left_bottom, y + 30) + 16
        c.create_line((side - 18) * c.s, 16 * c.s, (side - 18) * c.s, (bottom - 16) * c.s, fill=DIVIDER, width=max(1, round(c.s)))
        ref = matching_reference(row, getattr(self.app, 'last_result', {}).get('qunarReferences', []), self.app.query['date'])
        if ref:
            item = c.text(32, bottom + 6, f"去哪儿快照 ¥{ref['fareCents']/100:.2f} · 非实时订单价 · 上游 {ref.get('sourceUpdatedAt', '')}", 11, BLUE, wrap=w - 64)
            note_bottom = c.box(item)[3] + 6
            c.tag_lower(c.rrect(20, bottom, w - 20, note_bottom, 8, fill=SOFT, outline=SOFT), item)
            bottom = note_bottom + 16
        return bottom


class RecordList:
    def __init__(self, parent, headings):
        self.headings = headings; self.items = {}; self.selected = []; self.handlers = {}
        self.frame = DesktopScrollFrame(parent, fg_color='transparent', corner_radius=0, **LIST_SCROLL)
        self.frame.pack(fill='both', expand=True)
        self.empty = label(self.frame, '暂无记录', size=13, color=SUBTLE, height=120)
        self.empty.pack(fill='x')
    def get_children(self): return tuple(self.items)
    def selection(self): return tuple(self.selected)
    def selection_set(self, key):
        self.selected = [key]
        for ident, box in self.items.items(): mark_selected(box, ident == key)
    def bind(self, event, callback): self.handlers[event] = callback
    def delete(self, *keys):
        for key in keys:
            if key in self.items: self.items.pop(key).destroy()
        self.selected = []
        if not self.items: self.empty.pack(fill='x')
    def insert(self, parent, position, iid, values):
        self.empty.pack_forget()
        title = str(values[0]); body = '  ·  '.join(f'{name}：{value}' for name, value in zip(self.headings[1:], values[1:]))
        def draw(c, w):
            head = c.text(20, 14, title, 15, bold=True, wrap=w - 40)
            detail = c.text(20, c.box(head)[3] + 4, body, 12, MUTED, wrap=w - 40)
            return c.box(detail)[3] + 14
        box = CardCanvas(self.frame, draw, on_select=lambda key=iid: self.selection_set(key))
        box.bind('<Double-1>', lambda e, key=iid: (self.selection_set(key), self.handlers.get('<Double-1>', lambda _: None)(e)), add='+')
        box.pack_in_list(10); self.items[iid] = box


def page_title(page, title, description):
    label(page, title, size=22, bold=True).pack(anchor='w', pady=(4, 4))
    label(page, description, size=13, color=MUTED, justify='left').pack(anchor='w', pady=(0, 16))


def build_ui(app):
    ctk.set_appearance_mode('light'); ctk.set_default_color_theme('blue')
    app.configure(fg_color=BG)
    s = scaling(app)
    header = ctk.CTkFrame(app, fg_color=BLUE, corner_radius=0, height=60); header.pack(fill='x'); header.pack_propagate(False)
    header._canvas.configure(bg=BLUE)
    brand = ctk.CTkFrame(header, fg_color='transparent'); brand.pack(side='left', padx=(26, 26))
    brand_mark(brand, s).pack(side='left', padx=(0, 10))
    label(brand, '大肥鱼行程规划', size=17, bold=True, color='white').pack(side='left')
    label(header, '参考价 · 下单前请到平台核对', size=12, color=SHELL_TEXT).pack(side='right', padx=26)
    band = ctk.CTkFrame(app, fg_color=BLUE, corner_radius=0); band.pack(fill='x')
    band._canvas.configure(bg=BLUE)
    body = ctk.CTkFrame(app, fg_color=BG, corner_radius=0); body.pack(fill='both', expand=True, padx=26, pady=(18, 8)); body.grid_columnconfigure(0, weight=1); body.grid_rowconfigure(0, weight=1)
    app.pages = {name: ctk.CTkFrame(body, fg_color='transparent', corner_radius=0) for name in ['行程规划', '票价监测', '我的行程', '来源平台', '连接手机']}; app.tabs = Pages(app.pages)
    nav_buttons = {}
    def navigate(name):
        app.tabs.select(app.pages[name])
        if name == '行程规划': band.pack(fill='x', after=header)
        else: band.pack_forget()
        for title, nav in nav_buttons.items():
            on = title == name
            nav.configure(fg_color='white' if on else BLUE, hover_color='white' if on else SHELL_HOVER,
                          text_color=BLUE if on else SHELL_TEXT, font=(FONT, 13, 'bold' if on else 'normal'))
    app.navigate = navigate
    for title in app.pages:
        nav = ctk.CTkButton(header, text=title, command=lambda n=title: navigate(n), fg_color=BLUE, hover_color=SHELL_HOVER, text_color=SHELL_TEXT,
                            width=84, height=34, corner_radius=8, font=(FONT, 13))
        nav.pack(side='left', padx=2); nav_buttons[title] = nav

    form = card(band, border_width=0, corner_radius=16); form.pack(fill='x', padx=26, pady=(6, 24))
    app.values = {k: tk.StringVar(value=v) for k, v in [('from', '海口'), ('to', '广州'), ('date', ''), ('budget', '1500'), ('mode', '多平台实查')]}; app.city_boxes = []
    resource_root = (Path(sys._MEIPASS) / 'backend' if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]) / 'resources'
    for column, weight in [(0, 3), (2, 3), (3, 2), (4, 2), (5, 2)]:
        form.grid_columnconfigure(column, weight=weight, uniform='city' if column in (0, 2) else '')
    def city_tile(column, key, title):
        tile = field_tile(form, title); tile.grid(row=0, column=column, sticky='ew', padx=(14, 0) if column == 0 else 0, pady=14)
        command = lambda: open_picker(app, key, resource_root)
        field = ctk.CTkButton(tile, text='选择地区', command=command, fg_color=FIELD, hover_color=FIELD, text_color=INK,
                              font=(FONT, 16, 'bold'), anchor='w', height=30, width=120, corner_radius=6, border_width=0)
        field.configure(textvariable=app.values[key]); field.pack(fill='x', padx=6, pady=(0, 8))
        clickable_tile(tile, field, command)
    city_tile(0, 'from', '出发城市 · 可选县区')
    swap_control(form, app.swap, s).grid(row=0, column=1, padx=8)
    city_tile(2, 'to', '到达城市 · 可选县区')
    for column, key, title in [(3, 'date', '出发日期'), (4, 'budget', '总预算 / 元')]:
        tile = field_tile(form, title); tile.grid(row=0, column=column, sticky='ew', padx=(12, 0), pady=14)
        ctk.CTkEntry(tile, textvariable=app.values[key], fg_color=FIELD, border_width=0, text_color=INK, height=30, width=90, font=(FONT, 15)).pack(fill='x', padx=8, pady=(0, 8))
    tile = field_tile(form, '数据模式'); tile.grid(row=0, column=5, sticky='ew', padx=(12, 0), pady=14)
    mode_menu = ttk.Combobox(tile, textvariable=app.values['mode'], values=('多平台实查', '独立演示'),
                             state='readonly', width=10, font=(FONT, 14))
    mode_menu.bind('<<ComboboxSelected>>', lambda _: app.invalidate())
    mode_menu.pack(fill='x', padx=6, pady=(0, 8))
    app.search_button = button(form, '查找出行方案', app.search, primary=True, width=150, height=62, corner_radius=12, font=(FONT, 15, 'bold'))
    app.search_button.grid(row=0, column=6, padx=14, pady=14, sticky='ns'); app.search_button.configure(state='disabled')

    page = app.pages['行程规划']
    workspace = ctk.CTkFrame(page, fg_color='transparent'); workspace.pack(fill='both', expand=True)
    workspace.grid_columnconfigure(1, weight=1); workspace.grid_rowconfigure(0, weight=1)
    aside = DesktopScrollFrame(workspace, fg_color='white', corner_radius=14, border_width=1, border_color=LINE, width=196, **PANEL_SCROLL); aside.grid(row=0, column=0, sticky='ns', padx=(0, 16))
    label(aside, '排序偏好', size=15, bold=True).pack(anchor='w', padx=12, pady=(12, 2))
    label(aside, '只影响铁路方案顺序，机票参考价单独比较', size=11, color=SUBTLE, wraplength=176, justify='left').pack(anchor='w', padx=12)
    app.weight_values = [tk.DoubleVar(value=v) for v in [30, 40, 30]]
    app.sort = tk.StringVar(value='均衡')
    def preset(value):
        for var, n in zip(app.weight_values, {'均衡': [30, 40, 30], '价格优先': [70, 15, 15], '时间优先': [10, 80, 10], '舒适优先': [10, 10, 80]}[value]): var.set(n)
    sort_menu = ttk.Combobox(aside, textvariable=app.sort, values=('均衡', '价格优先', '时间优先', '舒适优先'),
                             state='readonly', width=10, font=(FONT, 12))
    sort_menu.bind('<<ComboboxSelected>>', lambda _: preset(app.sort.get()))
    sort_menu.pack(fill='x', padx=12, pady=(12, 4))
    for i, name in enumerate(['价格优先', '时间优先', '舒适优先']):
        row = ctk.CTkFrame(aside, fg_color='transparent'); row.pack(fill='x', padx=12, pady=(10, 0)); label(row, name, size=12).pack(side='left')
        value = label(row, str(int(app.weight_values[i].get())), size=12, bold=True, color=BLUE); value.pack(side='right')
        app.weight_values[i].trace_add('write', lambda *_, v=value, var=app.weight_values[i]: v.configure(text=str(round(var.get()))))
        ctk.CTkSlider(aside, from_=0, to=100, number_of_steps=100, variable=app.weight_values[i], progress_color=BLUE, button_color=BLUE, button_hover_color=BLUE_HOVER,
                      fg_color=TRACK, height=16, width=170, command=lambda n, v=value: v.configure(text=str(round(n)))).pack(fill='x', padx=6, pady=(4, 2))
    ctk.CTkFrame(aside, width=1, height=1, fg_color=DIVIDER).pack(fill='x', padx=12, pady=16)
    label(aside, '交通方式', size=15, bold=True).pack(anchor='w', padx=12, pady=(0, 6))
    app.flags = {key: tk.BooleanVar(value=value) for key, value in [('train', True), ('flight', True), ('availableFirst', True), ('onlyAvailable', False)]}
    for key, title in [('train', '包含火车'), ('flight', '包含飞机'), ('availableFirst', '铁路有票优先'), ('onlyAvailable', '仅显示有票')]:
        ctk.CTkCheckBox(aside, text=title, variable=app.flags[key], font=(FONT, 12), text_color=INK, fg_color=BLUE, hover_color=BLUE_HOVER,
                        border_color='#a9b6c8', checkbox_width=18, checkbox_height=18, border_width=2, corner_radius=5).pack(anchor='w', padx=12, pady=7)

    center = ctk.CTkFrame(workspace, fg_color='transparent'); center.grid(row=0, column=1, sticky='nsew')
    row = ctk.CTkFrame(center, fg_color='transparent'); row.pack(fill='x', pady=(0, 6)); label(row, '出行方案', size=18, bold=True).pack(side='left')
    app.cancel_button = button(row, '停止等待', app.cancel, width=84, height=32); app.cancel_button.pack(side='right'); app.cancel_button.configure(state='disabled')
    button(row, '组合走法', app.show_journeys, width=84, height=32).pack(side='right', padx=8)
    button(row, '购票清单', app.show_purchase_drafts, width=84, height=32).pack(side='right')
    app.source_summary = tk.StringVar(value='铁路 / 飞猪 / 同程 / 去哪儿快照 · 查询后显示各来源结果')
    label(center, '', textvariable=app.source_summary, size=12, color=MUTED, anchor='w', justify='left', wraplength=700).pack(fill='x', pady=(0, 10))
    app.table = RouteList(app, center)

    right = DesktopScrollFrame(workspace, fg_color='white', border_width=1, border_color=LINE, corner_radius=14, width=206, **PANEL_SCROLL); right.grid(row=0, column=2, sticky='ns', padx=(16, 0))
    label(right, '来源与价格范围', size=15, bold=True).pack(anchor='w', padx=12, pady=(12, 0))
    for title, desc in [('铁路12306', '站到站席别参考价\n未含两端接驳'), ('飞猪 FlyAI', '平台页面参考票价\n税费、行李、退改待核实'), ('去哪儿铁路', '上游网页参考快照\n不代表实时订单价')]:
        item = ctk.CTkFrame(right, fg_color='transparent'); item.pack(fill='x', padx=12, pady=(14, 0))
        label(item, title, size=13, bold=True).pack(anchor='w')
        label(item, desc, size=11, color=MUTED, justify='left').pack(anchor='w', pady=(2, 0))
    notice = ctk.CTkFrame(right, fg_color=SOFT, corner_radius=10); notice.pack(fill='x', padx=12, pady=(18, 12))
    label(notice, '下单前核对具体订单\n付款由你本人完成', size=12, color=BLUE, justify='left').pack(anchor='w', padx=12, pady=10)
    button(right, '查看参考快照', app.qunar_details).pack(fill='x', padx=12, pady=(0, 8))
    button(right, '来源平台状态', lambda: navigate('来源平台')).pack(fill='x', padx=12, pady=(0, 12))
    app.result_note = tk.StringVar(value='机票税费与接驳条件不全，分开展示；不会用演示数据替代失败来源。')
    label(page, '', size=11, color=SUBTLE, textvariable=app.result_note, wraplength=1100, justify='left', anchor='w').pack(fill='x', pady=(10, 0))

    p = app.pages['票价监测']; page_title(p, '票价监测', '手动刷新记录，没有后台轮询或站外提醒。')
    app.watch_table = app.table_widget(p, ['行程 / 日期', '车次 / 航班', '上次价 / 目标', '状态', '最后采集'], [260, 150, 150, 180, 180]); row = ctk.CTkFrame(p, fg_color='transparent'); row.pack(fill='x', pady=16)
    for title, action in [('刷新列表', app.refresh_state), ('更新选中监测', app.refresh_watch), ('删除选中监测', app.remove_watch), ('查看历史', app.watch_details)]: button(row, title, action, width=135).pack(side='left', padx=(0, 10))
    app.watch_table.bind('<Double-1>', lambda e: app.watch_details())
    p = app.pages['我的行程']; page_title(p, '我的行程', '真实查询不生成购票订单。模拟订单无真实票证、无扣款。')
    app.order_table = app.table_widget(p, ['行程 / 日期', '方案', '状态', '订单编号'], [280, 240, 180, 200]); row = ctk.CTkFrame(p, fg_color='transparent'); row.pack(fill='x', pady=16)
    button(row, '刷新行程', app.refresh_state, width=135).pack(side='left', padx=(0, 10)); button(row, '取消待确认模拟订单', app.cancel_order, width=180).pack(side='left')
    from account_channels import open_channels
    p = app.pages['来源平台']; page_title(p, '来源平台', '平台入口可打开不代表已接入报价；这里显示本次查询状态。')
    app.source_table = app.table_widget(p, ['平台', '状态', '说明'], [180, 200, 600]); app.source_table.bind('<Double-1>', lambda e: app.source_details())
    row = ctk.CTkFrame(p, fg_color='transparent'); row.pack(fill='x', pady=16)
    button(row, '打开选中平台官方入口', app.open_source, primary=True, width=200).pack(side='left', padx=(0, 10))
    button(row, '途牛 / 飞常准 · 账号授权与查询', lambda: open_channels(app), width=260).pack(side='left', padx=(0, 10))
    from channel_browser_ui import open_browser_channels
    button(row, '携程 / 去哪儿机票 / 海航 · 网页核对', lambda: open_browser_channels(app), width=290).pack(side='left')
    p = app.pages['连接手机']; page_title(p, '让安卓 App 连接这台电脑', '手机与电脑连接同一 Wi-Fi。在此开启共享，再把地址和配对码填入安卓 App。')
    app.share_button = button(p, '开启手机共享', lambda: app.command('share'), primary=True, width=180); app.share_button.pack(anchor='w'); app.share_button.configure(state='disabled')
    share_card = card(p); share_card.pack(fill='x', pady=20)
    label(share_card, '', size=16, textvariable=app.share_info, justify='left', anchor='w', wraplength=1000).pack(fill='x', padx=22, pady=20)
    row = ctk.CTkFrame(p, fg_color='transparent'); row.pack(anchor='w'); button(row, '复制连接信息', app.copy_pair, width=155).pack(side='left', padx=(0, 12)); button(row, '关闭共享', lambda: app.command('unshare'), width=155).pack(side='left')
    label(p, '查询时保持电脑 App 打开。关闭共享后原配对码立即失效。\n仅在可信局域网使用；Windows 首次询问时仅允许专用网络。\n安卓安装包位于发布目录的 android 文件夹，可用 LocalSend 或数据线传入手机。', size=13, color=MUTED, justify='left', anchor='w').pack(fill='x', pady=24)

    footer = ctk.CTkFrame(app, fg_color='white', height=32, corner_radius=0); footer.pack(fill='x', side='bottom'); footer.pack_propagate(False)
    footer._canvas.configure(bg='white')
    ctk.CTkFrame(footer, fg_color=LINE, width=1, height=1, corner_radius=0).pack(fill='x', side='top')
    dot_size = max(6, round(8 * s))
    dot = tk.Canvas(footer, width=dot_size, height=dot_size, bg='white', highlightthickness=0); dot.create_oval(0, 0, dot_size - 1, dot_size - 1, fill=BLUE, outline=''); dot.pack(side='left', padx=(26, 8))
    label(footer, '', textvariable=app.status, size=12, color=MUTED, anchor='w').pack(side='left', fill='x', expand=True)
    right.update_idletasks()
    wide_layout = None
    def responsive(event):
        nonlocal wide_layout
        if event.widget is app:
            wide = event.width / app._get_window_scaling() >= 1230
            if wide != wide_layout:
                wide_layout = wide
                if wide: right.grid()
                else: right.grid_remove()
    app.bind('<Configure>', responsive, add='+')
    navigate('行程规划')

