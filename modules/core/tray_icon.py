# -*- coding: utf-8 -*-
"""
================================================================================
🖥️ WIN32 SYSTEM TRAY ICON — Icon Khay Hệ Thống Siêu Nhẹ (0 Dependency, 0% CPU)
  - Dùng thuần Win32 `Shell_NotifyIconW` (không cần pystray/PyQt).
  - Click đúp chuột trái -> Hiện / Ẩn Con Mèo (Ctrl+Alt+H).
  - Click chuột phải -> Menu gọn 2 mục:
      + Hiện / Ẩn Con Mèo (Ctrl+Alt+H)
      + Thoát ứng dụng
================================================================================
"""

import ctypes
import sys
import threading

if sys.platform == "win32":
    from ctypes import wintypes
else:
    wintypes = None


WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

MF_STRING = 0x00000000
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
IDI_APPLICATION = 32512

ID_TOGGLE_CAT = 1001
ID_QUIT_APP = 1002

LRESULT = ctypes.c_ssize_t

if sys.platform == "win32":
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


    class _WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HICON),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]


    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
        ]


    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class Win32TrayIcon:
    """Icon khay hệ thống thuần Win32 giúp bật lại Con Mèo dễ dàng khi đang ở chế độ Ẩn Mèo nhẹ máy."""

    def __init__(self, on_toggle_hide=None, on_quit=None, tooltip="Con Mèo Assist (Ctrl+Alt+H)"):
        self.on_toggle_hide = on_toggle_hide
        self.on_quit = on_quit
        self.tooltip = str(tooltip)[:120]
        self._hwnd = 0
        self._thread = None
        self._ready = threading.Event()
        self._stop_flag = False
        self._wndproc_ref = None

    def start(self):
        if sys.platform != "win32":
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop_flag = False
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="MeoWin32TrayIcon")
        self._thread.start()
        self._ready.wait(timeout=1.5)
        return bool(self._hwnd)

    def _run_loop(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        shell32 = ctypes.windll.shell32

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
        user32.RegisterClassW.restype = wintypes.ATOM
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL

        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"MeoAssistTrayClass_{id(self)}"
        hicon = user32.LoadIconW(None, ctypes.cast(IDI_APPLICATION, wintypes.LPCWSTR))

        def _show_menu(hwnd):
            hmenu = user32.CreatePopupMenu()
            if not hmenu:
                return
            try:
                user32.AppendMenuW(hmenu, MF_STRING, ID_TOGGLE_CAT, "Hiện / Ẩn Con Mèo (Ctrl+Alt+H)")
                user32.AppendMenuW(hmenu, MF_STRING, ID_QUIT_APP, "Thoát ứng dụng")
                pt = _POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.SetForegroundWindow(hwnd)
                cmd = user32.TrackPopupMenu(hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD, pt.x, pt.y, 0, hwnd, None)
                if cmd == ID_TOGGLE_CAT and callable(self.on_toggle_hide):
                    self.on_toggle_hide()
                elif cmd == ID_QUIT_APP and callable(self.on_quit):
                    self.on_quit()
            finally:
                user32.DestroyMenu(hmenu)

        def _wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAYICON:
                ev = lparam & 0xFFFF
                if ev == WM_LBUTTONDBLCLK:
                    if callable(self.on_toggle_hide):
                        self.on_toggle_hide()
                    return 0
                if ev == WM_RBUTTONUP:
                    _show_menu(hwnd)
                    return 0
            elif msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(_wnd_proc)
        wc = _WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.hIcon = hicon
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, "MeoTray", 0, 0, 0, 0, 0, None, None, hinst, None)
        self._hwnd = int(hwnd) if hwnd else 0
        if not self._hwnd:
            self._ready.set()
            return

        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = hicon
        nid.szTip = self.tooltip
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        self._ready.set()

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
            try:
                user32.UnregisterClassW(cls_name, hinst)
            except Exception:
                pass
            self._hwnd = 0

    def stop(self):
        self._stop_flag = True
        hwnd = self._hwnd
        if hwnd:
            try:
                ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive():
            try:
                t.join(timeout=0.6)
            except Exception:
                pass
