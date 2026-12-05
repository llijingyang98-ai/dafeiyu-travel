"""Discard invalid pixels and erase incrementally with pure Win32 calls on reposition."""
import ctypes as c
from ctypes import wintypes as w
import os
import tkinter as tk


class WindowPos(c.Structure):
    _fields_ = [('hwnd', w.HWND), ('insert_after', w.HWND), ('x', c.c_int),
                ('y', c.c_int), ('width', c.c_int), ('height', c.c_int), ('flags', w.UINT)]


callback_type = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, c.c_size_t,
                              c.c_ssize_t, c.c_size_t, c.c_size_t)
enum_child_type = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

controls = c.windll.comctl32
controls.SetWindowSubclass.argtypes = [w.HWND, callback_type, c.c_size_t, c.c_size_t]
controls.SetWindowSubclass.restype = w.BOOL
controls.RemoveWindowSubclass.argtypes = [w.HWND, callback_type, c.c_size_t]
controls.RemoveWindowSubclass.restype = w.BOOL
controls.DefSubclassProc.argtypes = [w.HWND, w.UINT, c.c_size_t, c.c_ssize_t]
controls.DefSubclassProc.restype = c.c_ssize_t

user = c.WinDLL('user32', use_last_error=True)
user.GetWindowLongW.argtypes = [w.HWND, c.c_int]
user.GetWindowLongW.restype = w.LONG
user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user.GetWindowThreadProcessId.restype = w.DWORD
user.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
user.GetClientRect.restype = w.BOOL
user.GetUpdateRgn.argtypes = [w.HWND, w.HRGN, w.BOOL]
user.GetUpdateRgn.restype = c.c_int
user.FillRect.argtypes = [w.HDC, c.POINTER(w.RECT), w.HBRUSH]
user.FillRect.restype = c.c_int
user.RedrawWindow.argtypes = [w.HWND, c.POINTER(w.RECT), w.HRGN, w.UINT]
user.RedrawWindow.restype = w.BOOL
user.IsIconic.argtypes = [w.HWND]
user.IsIconic.restype = w.BOOL
user.IsWindowVisible.argtypes = [w.HWND]
user.IsWindowVisible.restype = w.BOOL
user.SetWindowPos.argtypes = [w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT]
user.SetWindowPos.restype = w.BOOL
user.GetWindow.argtypes = [w.HWND, c.c_uint]
user.GetWindow.restype = w.HWND
user.GetParent.argtypes = [w.HWND]
user.GetParent.restype = w.HWND
user.EnumChildWindows.argtypes = [w.HWND, enum_child_type, w.LPARAM]
user.EnumChildWindows.restype = w.BOOL
_set_class_long_ptr = getattr(user, 'SetClassLongPtrW', None) or getattr(user, 'SetClassLongW', None)
if _set_class_long_ptr is not None:
    _set_class_long_ptr.argtypes = [w.HWND, c.c_int, c.c_ssize_t]
    _set_class_long_ptr.restype = c.c_ssize_t

gdi = c.WinDLL('gdi32', use_last_error=True)
gdi.CreateSolidBrush.argtypes = [w.COLORREF]
gdi.CreateSolidBrush.restype = w.HBRUSH
gdi.CreateRectRgn.argtypes = [c.c_int, c.c_int, c.c_int, c.c_int]
gdi.CreateRectRgn.restype = w.HRGN
gdi.CombineRgn.argtypes = [w.HRGN, w.HRGN, w.HRGN, c.c_int]
gdi.CombineRgn.restype = c.c_int
gdi.DeleteObject.argtypes = [w.HGDIOBJ]
gdi.DeleteObject.restype = w.BOOL
gdi.GdiFlush.argtypes = []
gdi.GdiFlush.restype = w.BOOL

# Erase exposed regions synchronously without RDW_ALLCHILDREN.
_RDW_ERASE_SCOPED_NOW = 0x0205  # RDW_INVALIDATE | RDW_ERASE | RDW_ERASENOW

_brushes = {}
_hwnd_colors = {}
_hwnd_sizes = {}
_canvas_hwnds = set()
_full_width_bars = {}


def _get_cached_brush(colorref):
    brush = _brushes.get(colorref)
    if not brush:
        brush = gdi.CreateSolidBrush(colorref)
        if brush:
            _brushes[colorref] = brush
    return brush


def _is_own_window(hwnd):
    owner = w.DWORD()
    return bool(user.GetWindowThreadProcessId(hwnd, c.byref(owner)) and owner.value == os.getpid())


def _hwnd_key(hwnd):
    return hwnd.value if hasattr(hwnd, 'value') else int(hwnd)


def _seed_hwnd_size(hwnd):
    key = _hwnd_key(hwnd)
    if not key:
        return
    rc = w.RECT()
    if user.GetClientRect(hwnd, c.byref(rc)) and rc.right > 0 and rc.bottom > 0:
        _hwnd_sizes.setdefault(key, (rc.right, rc.bottom))


def _fill_client_background(hwnd, hdc, colorref, cached=False):
    bounds = w.RECT()
    if not user.GetClientRect(hwnd, c.byref(bounds)):
        return False
    brush = _get_cached_brush(colorref) if cached else gdi.CreateSolidBrush(colorref)
    if not brush:
        return False
    try:
        return bool(user.FillRect(hdc, c.byref(bounds), brush))
    finally:
        if not cached:
            gdi.DeleteObject(brush)


def _erase_exposed_hwnd(hwnd, force=False):
    if not user.IsWindowVisible(hwnd):
        return False
    rc = w.RECT()
    if not user.GetClientRect(hwnd, c.byref(rc)):
        return False
    cw, ch = rc.right, rc.bottom
    if cw <= 0 or ch <= 0:
        return False
    key = _hwnd_key(hwnd)
    pw, ph = _hwnd_sizes.get(key, (0, 0))
    _hwnd_sizes[key] = (cw, ch)
    if force or pw <= 0 or ph <= 0:
        user.RedrawWindow(hwnd, None, None, _RDW_ERASE_SCOPED_NOW)
        return True

    rgn_acc = gdi.CreateRectRgn(0, 0, 0, 0)
    if not rgn_acc:
        return False
    try:
        utype = user.GetUpdateRgn(hwnd, rgn_acc, False)
        has_rgn = utype not in (0, 1)  # ERROR=0, NULLREGION=1
        if cw > pw:
            rt = gdi.CreateRectRgn(pw, 0, cw, ch)
            if rt:
                if has_rgn:
                    gdi.CombineRgn(rgn_acc, rgn_acc, rt, 2)  # RGN_OR
                    gdi.DeleteObject(rt)
                else:
                    gdi.DeleteObject(rgn_acc)
                    rgn_acc = rt
                    has_rgn = True
        if ch > ph:
            rb = gdi.CreateRectRgn(0, ph, cw, ch)
            if rb:
                if has_rgn:
                    gdi.CombineRgn(rgn_acc, rgn_acc, rb, 2)  # RGN_OR
                    gdi.DeleteObject(rb)
                else:
                    gdi.DeleteObject(rgn_acc)
                    rgn_acc = rb
                    has_rgn = True

        if has_rgn and rgn_acc:
            user.RedrawWindow(hwnd, None, rgn_acc, _RDW_ERASE_SCOPED_NOW)
            return True
        return False
    finally:
        if rgn_acc:
            gdi.DeleteObject(rgn_acc)


def _erase_exposed_children(frame_hwnd, force=False):
    @enum_child_type
    def _visit(child_hwnd, _):
        if _is_own_window(child_hwnd):
            _erase_exposed_hwnd(child_hwnd, force=force)
        return True

    user.EnumChildWindows(frame_hwnd, _visit, 0)


def _sync_full_width_bars(frame_hwnd):
    frame_rc = w.RECT()
    if not user.GetClientRect(frame_hwnd, c.byref(frame_rc)) or frame_rc.right <= 0 or frame_rc.bottom <= 0:
        return
    cw, ch = frame_rc.right, frame_rc.bottom
    # Resize WS_CLIPCHILDREN client container first so children are not clipped to the old width.
    client = user.GetWindow(frame_hwnd, 5)  # GW_CHILD
    if client:
        client_rc = w.RECT()
        if user.GetClientRect(client, c.byref(client_rc)) and (client_rc.right != cw or client_rc.bottom != ch):
            user.SetWindowPos(client, None, 0, 0, cw, ch, 0x0016)  # NOMOVE | NOZORDER | NOACTIVATE
    bars = _full_width_bars.get(_hwnd_key(frame_hwnd), ())
    for entry in bars:
        bar_hwnd, margin = entry if isinstance(entry, tuple) else (entry, 0)
        bar_ref = w.HWND(bar_hwnd)
        if not user.IsWindowVisible(bar_ref):
            continue
        target_w = max(1, cw - margin)
        bar_rc = w.RECT()
        if user.GetClientRect(bar_ref, c.byref(bar_rc)) and bar_rc.bottom > 0 and bar_rc.right != target_w:
            user.SetWindowPos(bar_ref, None, 0, 0, target_w, bar_rc.bottom, 0x0016)


@callback_type
def _paint_position(hwnd, message, wparam, lparam, subclass_id, background):
    """Pure Win32 subclass callback: never re-enters Tcl/Tk from inside WndProc."""
    if message == 0x0014 and wparam:  # WM_ERASEBKGND
        if subclass_id == 2:
            # Tk services its geometry/event queue in the original procedure.
            result = controls.DefSubclassProc(hwnd, message, wparam, lparam)
            if _fill_client_background(hwnd, wparam, background, cached=False):
                return 1
            return result
        if subclass_id == 3:
            if _fill_client_background(hwnd, wparam, background, cached=True):
                return 1
    # Scroll children discard copied pixels; the top-level keeps valid content.
    if message == 0x0046 and lparam and subclass_id == 1:  # WM_WINDOWPOSCHANGING
        position = WindowPos.from_address(lparam)
        if position.flags & 3 != 3:  # SWP_NOSIZE | SWP_NOMOVE
            position.flags |= 0x0100  # SWP_NOCOPYBITS
    elif message == 0x0047 and subclass_id in (2, 3):  # WM_WINDOWPOSCHANGED
        if subclass_id == 2 and not user.IsIconic(hwnd):
            # Sync client/bars & erase exposed surfaces before DefSubclassProc runs Tk's Tcl_ServiceAll().
            orig_flags = WindowPos.from_address(lparam).flags if lparam else 3
            force = (orig_flags & 3) == 0  # Move + resize (maximize/restore) clears child GetUpdateRgn early.
            _sync_full_width_bars(hwnd)
            _erase_exposed_hwnd(hwnd, force=force)
            _erase_exposed_children(hwnd, force=force)
            gdi.GdiFlush()
            return controls.DefSubclassProc(hwnd, message, wparam, lparam)
        result = controls.DefSubclassProc(hwnd, message, wparam, lparam)
        if subclass_id == 3 and not user.IsIconic(hwnd):
            if _erase_exposed_hwnd(hwnd, force=False):
                gdi.GdiFlush()
        return result
    elif message == 0x0210 and subclass_id in (2, 3):  # WM_PARENTNOTIFY
        if (wparam & 0xFFFF) == 1 and lparam:  # WM_CREATE
            child = w.HWND(lparam)
            if _is_own_window(child):
                color = _hwnd_colors.get(_hwnd_key(hwnd), background)
                _hwnd_colors[int(lparam)] = color
                controls.SetWindowSubclass(child, _paint_position, 3, color)
    elif message == 0x0082:  # WM_NCDESTROY
        key = _hwnd_key(hwnd)
        _hwnd_sizes.pop(key, None)
        if subclass_id == 2:
            _full_width_bars.pop(key, None)
        if subclass_id in (2, 3):
            _hwnd_colors.pop(key, None)
            _canvas_hwnds.discard(key)
        controls.RemoveWindowSubclass(hwnd, _paint_position, subclass_id)
    return controls.DefSubclassProc(hwnd, message, wparam, lparam)


def _resolve_colorref(widget, inherited):
    fg = getattr(widget, '__dict__', {}).get('_fg_color')
    if isinstance(fg, (list, tuple)):
        fg = fg[0] if fg else None
    if isinstance(fg, str) and fg != 'transparent':
        try:
            red, green, blue = (value // 257 for value in widget.winfo_rgb(fg))
            return red | (green << 8) | (blue << 16)
        except Exception:
            pass
    for key in ('-background', '-bg'):
        try:
            color = widget.tk.call(widget._w, 'cget', key)
            if color:
                red, green, blue = (value // 257 for value in widget.winfo_rgb(color))
                return red | (green << 8) | (blue << 16)
        except Exception:
            pass
    return inherited


def _collect_widget_colors(widget, inherited, out):
    color = _resolve_colorref(widget, inherited)
    try:
        hid = int(widget.winfo_id())
    except Exception:
        return
    if isinstance(widget, tk.Canvas):
        _canvas_hwnds.add(hid)
        # CTkFrame / CTkButton internal _canvas fills the shape with its master's fg_color.
        if getattr(getattr(widget, 'master', None), '_canvas', None) is widget:
            color = inherited
    out[hid] = color
    try:
        children = tk.Misc.winfo_children(widget)
    except Exception:
        children = ()
    for child in children:
        _collect_widget_colors(child, color, out)


def _apply_child_subclasses(frame_hwnd, default_color):
    @enum_child_type
    def _visit(child_hwnd, _):
        if _is_own_window(child_hwnd):
            key = _hwnd_key(child_hwnd)
            if key not in _hwnd_colors:
                parent = user.GetParent(child_hwnd)
                _hwnd_colors[key] = _hwnd_colors.get(int(parent) if parent else 0, default_color)
            _seed_hwnd_size(child_hwnd)
            controls.SetWindowSubclass(child_hwnd, _paint_position, 3, _hwnd_colors[key])
        return True

    user.EnumChildWindows(frame_hwnd, _visit, 0)


def _parse_padx(val):
    if isinstance(val, (tuple, list)):
        return sum(int(float(x)) for x in val)
    parts = str(val).strip().split()
    if len(parts) >= 2:
        return int(float(parts[0])) + int(float(parts[1]))
    return 2 * int(float(parts[0])) if parts else 0


def _collect_full_width_bars(app):
    bars = []
    try:
        children = tk.Misc.winfo_children(app)
    except Exception:
        return bars
    for child in children:
        try:
            info = child.pack_info()
            if info.get('side') in ('top', 'bottom') and info.get('fill') == 'x':
                margin = _parse_padx(info.get('padx', 0))
                bars.append((int(child.winfo_id()), margin))
                cv = getattr(child, '_canvas', None)
                if cv is not None:
                    bars.append((int(cv.winfo_id()), margin))
                for sub in tk.Misc.winfo_children(child):
                    try:
                        sinfo = sub.pack_info()
                        if sinfo.get('fill') == 'x':
                            smargin = margin + _parse_padx(sinfo.get('padx', 0))
                            bars.append((int(sub.winfo_id()), smargin))
                            scv = getattr(sub, '_canvas', None)
                            if scv is not None:
                                bars.append((int(scv.winfo_id()), smargin))
                    except Exception:
                        pass
        except Exception:
            pass
    return bars


def configure_widget_tree_paint(app, frame_hwnd=None, default_color=0xF7F2EE):
    """Subclass all child HWNDs (including hidden CTk _canvas layers) and set class brushes."""
    if not hasattr(app, 'winfo_id') or not hasattr(app, 'tk'):
        return
    if frame_hwnd is None:
        try:
            frame_hwnd = int(str(app.tk.call('wm', 'frame', app._w)), 0)
        except Exception:
            return
    if user.GetWindowLongW(w.HWND(frame_hwnd), -16) & 0x40000000:  # WS_CHILD: unmapped wrapper
        return
    if _set_class_long_ptr is not None and hasattr(user, 'SetClassLongPtrW'):
        bg_brush = _get_cached_brush(default_color)
        if bg_brush:
            brush_val = int(bg_brush) if isinstance(bg_brush, int) else c.cast(bg_brush, c.c_void_p).value
            # Only set the top-level TkTopLevel class brush; TkChild is shared across Buttons/Labels.
            _set_class_long_ptr(w.HWND(frame_hwnd), -10, brush_val)
    _hwnd_colors[int(frame_hwnd)] = default_color
    _seed_hwnd_size(w.HWND(frame_hwnd))
    _collect_widget_colors(app, default_color, _hwnd_colors)
    _apply_child_subclasses(frame_hwnd, default_color)
    _full_width_bars[int(frame_hwnd)] = _collect_full_width_bars(app)


def repaint_on_move(hwnd, background=None, *, scroll_background=None):
    if background is not None:
        if not _is_own_window(hwnd):
            raise ValueError('Only the planner process may configure its own frame background')
        if user.GetWindowLongW(hwnd, -16) & 0x40000000:  # WS_CHILD: wrapper not ready yet
            return False
        _hwnd_colors[int(hwnd)] = background
    # Disable the DWM minimize/maximize/restore transition for this window: the
    # shell otherwise scales the *previous* window surface to the new geometry,
    # which is exactly the "old route text painted at the wrong position" the
    # planner shows while Windows animates a maximize/restore. Without the
    # transition the window jumps to its new geometry and Tk repaints it at once.
    try:
        value = c.c_int(1)  # TRUE
        c.windll.dwmapi.DwmSetWindowAttribute(
            c.c_void_p(hwnd), 3, c.byref(value), c.sizeof(value))  # DWMWA_TRANSITIONS_FORCEDISABLED
    except OSError:
        pass
    subclass_id = 1 if background is None else 2
    if not controls.SetWindowSubclass(hwnd, _paint_position, subclass_id, background or 0):
        raise OSError('Could not configure the planner window for repaint on move')
    if background is None and scroll_background is not None:
        _hwnd_colors[int(hwnd)] = scroll_background
        controls.SetWindowSubclass(hwnd, _paint_position, 3, scroll_background)
    return True
