import sys
import os
import importlib.abc
import importlib.util
import shutil

# 1. CRITICAL: Resolve true application root (works identically for frozen .exe & source runs)
if getattr(sys, "frozen", False):
    APP_ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_ROOT = os.path.dirname(os.path.abspath(__file__))

os.environ["SCENEGIF_APP_ROOT"] = APP_ROOT
CURRENT_DIR = APP_ROOT
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

vendor_dir = os.path.join(CURRENT_DIR, "vendor")
if os.path.exists(vendor_dir) and vendor_dir not in sys.path:
    sys.path.insert(0, vendor_dir)


# 1.5 Hot-Update MetaPathFinder (overrides PyInstaller's PyiFrozenFinder for server & backend.*)
class _HotUpdateFinder(importlib.abc.MetaPathFinder):
    def __init__(self, updates_dir: str):
        self.updates_dir = updates_dir

    def find_spec(self, fullname, path=None, target=None):
        if fullname != "server" and fullname != "backend" and not fullname.startswith("backend."):
            return None
        rel = fullname.replace(".", os.sep)
        pkg_init = os.path.join(self.updates_dir, rel, "__init__.py")
        if os.path.isfile(pkg_init):
            return importlib.util.spec_from_file_location(
                fullname,
                pkg_init,
                submodule_search_locations=[os.path.join(self.updates_dir, rel)],
            )
        mod_file = os.path.join(self.updates_dir, rel + ".py")
        if os.path.isfile(mod_file):
            return importlib.util.spec_from_file_location(fullname, mod_file)
        return None


_HOT_UPDATE_FINDER = None
_UPDATES_DIR = os.path.join(APP_ROOT, "updates")
_UPDATES_PREV_DIR = os.path.join(APP_ROOT, "updates_prev")
_UPDATES_FAILED_DIR = os.path.join(APP_ROOT, "updates_failed")


def _rollback_hot_update():
    """Rollback broken hot-update directory to previous known-good state."""
    global _HOT_UPDATE_FINDER
    try:
        if _HOT_UPDATE_FINDER in sys.meta_path:
            sys.meta_path.remove(_HOT_UPDATE_FINDER)
        _HOT_UPDATE_FINDER = None
        if os.path.isdir(_UPDATES_DIR):
            if os.path.isdir(_UPDATES_FAILED_DIR):
                shutil.rmtree(_UPDATES_FAILED_DIR, ignore_errors=True)
            try:
                os.rename(_UPDATES_DIR, _UPDATES_FAILED_DIR)
            except Exception:
                shutil.rmtree(_UPDATES_DIR, ignore_errors=True)
        if os.path.isdir(_UPDATES_PREV_DIR):
            try:
                os.rename(_UPDATES_PREV_DIR, _UPDATES_DIR)
            except Exception:
                pass
        for mod_name in list(sys.modules.keys()):
            if mod_name == "server" or mod_name == "backend" or mod_name.startswith("backend."):
                sys.modules.pop(mod_name, None)
    except Exception:
        pass


def _activate_hot_update_if_present():
    global _HOT_UPDATE_FINDER
    if not os.path.isdir(_UPDATES_DIR):
        return
    if not os.path.isfile(os.path.join(_UPDATES_DIR, "server.py")) and not os.path.isdir(os.path.join(_UPDATES_DIR, "backend")):
        return
    pending_flag = os.path.join(_UPDATES_DIR, ".pending_verify")
    attempt_flag = os.path.join(_UPDATES_DIR, ".boot_attempt")
    # If a previous boot after update crashed before clearing .pending_verify, auto-rollback!
    if os.path.isfile(pending_flag) and os.path.isfile(attempt_flag):
        _rollback_hot_update()
        if not os.path.isdir(_UPDATES_DIR):
            return
    if os.path.isfile(pending_flag):
        try:
            with open(attempt_flag, "w", encoding="utf-8") as f:
                f.write("1")
        except Exception:
            pass
    _HOT_UPDATE_FINDER = _HotUpdateFinder(_UPDATES_DIR)
    sys.meta_path.insert(0, _HOT_UPDATE_FINDER)


def _mark_hot_update_verified():
    for flag_name in (".pending_verify", ".boot_attempt"):
        p = os.path.join(_UPDATES_DIR, flag_name)
        if os.path.isfile(p):
            try:
                os.remove(p)
            except Exception:
                pass


_activate_hot_update_if_present()

# 2. Add bin to PATH for FFmpeg
bin_dir = os.path.join(CURRENT_DIR, "bin")
if os.path.exists(bin_dir) and bin_dir not in os.environ.get("PATH", ""):
    os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")

# 3. Configure console encoding & Windows WebView2 runtime flags
if sys.platform == 'win32':
    # Guard windowed PyInstaller builds where stdout/stderr can be None (log to data/startup.log for diagnosis)
    _win_log_fh = None
    if sys.stdout is None or sys.stderr is None:
        try:
            _log_dir = os.path.join(APP_ROOT, "data")
            os.makedirs(_log_dir, exist_ok=True)
            _win_log_fh = open(os.path.join(_log_dir, "startup.log"), "a", encoding="utf-8", errors="replace")
        except Exception:
            try:
                _win_log_fh = open(os.devnull, "w", encoding="utf-8")
            except Exception:
                _win_log_fh = None
    if sys.stdout is None and _win_log_fh is not None:
        sys.stdout = _win_log_fh
    if sys.stderr is None and _win_log_fh is not None:
        sys.stderr = _win_log_fh
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    # Allow hover-to-play videos with audio & prevent WebView2 from freezing timers when minimized
    _wv2_args = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "")
    for _flag in (
        "--autoplay-policy=no-user-gesture-required",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
    ):
        if _flag not in _wv2_args:
            _wv2_args = f"{_wv2_args} {_flag}".strip()
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = _wv2_args

import threading
import time
import webview
try:
    from server import get_free_port, run_server
except Exception:
    # Auto-rollback if hot-updated server/backend failed to import
    _rollback_hot_update()
    from server import get_free_port, run_server

ACTIVE_SERVER_PORT = 8000

class Api:
    def __init__(self, window=None):
        self._window = window

    def set_window(self, window):
        self._window = window

    def close_window(self):
        try:
            if self._window:
                self._window.destroy()
                return
            w = webview.active_window()
            if w:
                w.destroy()
        except Exception as e:
            print(f"Error in close_window: {e}")

    def minimize_window(self):
        try:
            target = self._window or webview.active_window()
            if target:
                target.minimize()
        except Exception:
            pass

    def maximize_window(self):
        try:
            target = self._window or webview.active_window()
            if target:
                target.toggle_fullscreen()
        except Exception:
            pass

    def open_workbench_window(self, job_id, title="分镜工作台"):
        return open_native_workbench_window(job_id, title)

    def set_window_theme(self, is_dark):
        try:
            apply_native_window_theme(bool(is_dark))
        except Exception:
            pass
        return True


def _detect_initial_dark_mode():
    try:
        from backend.utils import detect_system_dark_mode
        return bool(detect_system_dark_mode())
    except Exception:
        return False


_CURRENT_WIN_DARK_MODE = _detect_initial_dark_mode()


def apply_native_window_theme(is_dark=False):
    global _CURRENT_WIN_DARK_MODE
    _CURRENT_WIN_DARK_MODE = bool(is_dark)
    if sys.platform == 'win32':
        apply_windows_titlebar_theme(_CURRENT_WIN_DARK_MODE)
    # Note: On macOS, intentionally do NOT call NSApp.setAppearance_(...) so WKWebView
    # keeps receiving live prefers-color-scheme notifications whenever macOS switches appearance!

def apply_windows_titlebar_theme(is_dark=False):
    import sys
    global _CURRENT_WIN_DARK_MODE
    _CURRENT_WIN_DARK_MODE = bool(is_dark)
    if sys.platform != 'win32':
        return
    try:
        import os
        import ctypes
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        pid = os.getpid()

        hwnds = []
        def enum_proc(h, _):
            lpdw = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(h, ctypes.byref(lpdw))
            if lpdw.value == pid and user32.IsWindowVisible(h):
                hwnds.append(h)
            return True

        cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        user32.EnumWindows(cb_type(enum_proc), 0)

        val_dark = ctypes.c_int(1 if is_dark else 0)
        # COLORREF format is 0x00BBGGRR:
        # Dark mode sidebar-bg #161618 -> 0x00181616, text #f4f4f5 -> 0x00F5F4F4
        # Light mode sidebar-bg #fafafa -> 0x00FAFAFA, text #18181b -> 0x001B1818
        caption_color = ctypes.c_int(0x00181616 if is_dark else 0x00FAFAFA)
        text_color = ctypes.c_int(0x00F5F4F4 if is_dark else 0x001B1818)

        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020

        for h in hwnds:
            h_ptr = ctypes.c_void_p(h)
            # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win10 20H1+ & Win11) and 19 (older Win10)
            dwmapi.DwmSetWindowAttribute(h_ptr, 20, ctypes.byref(val_dark), 4)
            dwmapi.DwmSetWindowAttribute(h_ptr, 19, ctypes.byref(val_dark), 4)
            # DWMWA_CAPTION_COLOR = 35, DWMWA_TEXT_COLOR = 36 (Win11+)
            dwmapi.DwmSetWindowAttribute(h_ptr, 35, ctypes.byref(caption_color), 4)
            dwmapi.DwmSetWindowAttribute(h_ptr, 36, ctypes.byref(text_color), 4)
            # Force immediate titlebar repaint
            user32.SetWindowPos(
                h_ptr, None, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
            )
    except Exception:
        pass


def _get_primary_work_area_logical(is_mac: bool):
    """Return primary display usable work area (width, height) in logical UI points/DIPs.
    Excludes macOS Menu Bar + Dock and Windows Taskbar, matching pywebview's create_window units.
    """
    if is_mac:
        try:
            from AppKit import NSScreen
            scr = NSScreen.mainScreen()
            if scr is None:
                screens = NSScreen.screens()
                scr = screens[0] if screens else None
            if scr is not None:
                vf = scr.visibleFrame()
                w, h = int(round(vf.size.width)), int(round(vf.size.height))
                if w >= 640 and h >= 480:
                    return w, h
        except Exception:
            pass
    elif sys.platform == 'win32':
        try:
            import ctypes
            from ctypes import wintypes
            SPI_GETWORKAREA = 0x0030
            LOGPIXELSX = 88
            rect = wintypes.RECT()
            user32 = ctypes.windll.user32
            if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                raw_w = int(rect.right - rect.left)
                raw_h = int(rect.bottom - rect.top)
                scale = 1.0
                hdc = None
                try:
                    hdc = user32.GetDC(0)
                    if hdc:
                        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, LOGPIXELSX)
                        if dpi and dpi > 0:
                            scale = max(1.0, min(4.0, dpi / 96.0))
                finally:
                    if hdc:
                        user32.ReleaseDC(0, hdc)
                w, h = int(round(raw_w / scale)), int(round(raw_h / scale))
                if w >= 640 and h >= 480:
                    return w, h
        except Exception:
            pass

    try:
        screens = webview.screens
        if screens:
            s = screens[0]
            w = int(round(getattr(s, 'width', 0)))
            h = int(round(getattr(s, 'height', 0))) - 64
            if w >= 640 and h >= 480:
                return w, h
    except Exception:
        pass
    return 1440, 900


def _compute_adaptive_window_size(is_mac: bool, avail_override=None):
    """Compute cross-platform 16:10 startup (width, height, min_w, min_h) in logical units.
    - 2K / 4K / 1080p@100%: 1360 x 850 (exact 16:10)
    - Standard 14"/15" laptops: 1280 x 800 (exact 16:10)
    - Compact / High-DPI Windows laptops (e.g. 1080p@125%/150%): safely clamped inside
      <= 90% work-area width & <= 91% work-area height so taskbar/Dock never overlaps.
    """
    avail_w, avail_h = avail_override if avail_override else _get_primary_work_area_logical(is_mac)
    avail_w = max(800, int(avail_w))
    avail_h = max(520, int(avail_h))

    if avail_w >= 1640 and avail_h >= 940:
        win_w, win_h = 1360, 850
    elif avail_w >= 1380 and avail_h >= 865:
        win_w, win_h = 1280, 800
    else:
        max_w = int(avail_w * 0.90)
        max_h = int(avail_h * 0.91)
        win_h = min(800, max_h)
        ideal_w = int(round(win_h * 1.6))
        if ideal_w < 1120 and max_w > ideal_w:
            # On short high-DPI screens (e.g. Win 1080p@150% -> 1280x680), gently widen
            # up to 16:9 cap (<= 1120px) so the 2-column workbench stays uncramped.
            widen_cap = min(1120, int(avail_w * 0.88), int(round(win_h * 1.78)))
            win_w = max(ideal_w, widen_cap)
        else:
            win_w = ideal_w
        if win_w > max_w:
            win_w = max_w
            win_h = min(win_h, max(500, int(round(win_w / 1.6))))

    # Even pixel dimensions avoid subpixel blur on Retina / HiDPI displays
    win_w = max(800, int(win_w) // 2 * 2)
    win_h = max(520, int(win_h) // 2 * 2)

    min_w = min(920, max(640, win_w - 80))
    min_h = min(600, max(480, win_h - 40))
    return win_w, win_h, min_w, min_h


def open_native_workbench_window(job_id, title="分镜工作台"):
    import platform
    is_mac = platform.system() == 'Darwin'
    global ACTIVE_SERVER_PORT
    url = f"http://127.0.0.1:{ACTIVE_SERVER_PORT}/?job_id={job_id}&standalone=1"
    try:
        sub_api = Api()
        win_w, win_h, min_w, min_h = _compute_adaptive_window_size(is_mac)
        w = webview.create_window(
            f"SceneGIF 工作台 · {title}",
            url,
            width=win_w,
            height=win_h,
            min_size=(min_w, min_h),
            background_color='#111113' if _CURRENT_WIN_DARK_MODE else '#ffffff',
            frameless=is_mac,
            easy_drag=False,
            transparent=False,
            js_api=sub_api
        )
        sub_api.set_window(w)
        if sys.platform == 'win32':
            def _delayed_theme():
                time.sleep(0.25)
                apply_windows_titlebar_theme(_CURRENT_WIN_DARK_MODE)
            threading.Thread(target=_delayed_theme, daemon=True).start()
        return True
    except Exception as e:
        print(f"Error opening native workbench window: {e}")
        return False

def setup_windows_icon():
    import sys
    if sys.platform != 'win32':
        return
    import os
    import ctypes
    import threading
    import time

    # 1. Set explicit AppUserModelID so Windows taskbar groups and shows custom icon
    try:
        myappid = 'antigravity.scenegif.storyboard.1.0'
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    except Exception:
        pass

    # 2. Window titlebar & Alt-Tab icon setting via Win32 API
    def apply_icon_worker():
        try:
            user32 = ctypes.windll.user32
            ico_candidates = [
                os.path.join(getattr(sys, '_MEIPASS', ''), 'SceneGIF.ico') if getattr(sys, '_MEIPASS', None) else '',
                os.path.join(os.path.dirname(sys.executable), 'SceneGIF.ico'),
                os.path.join(os.path.dirname(sys.executable), '_internal', 'SceneGIF.ico'),
                os.path.join(os.path.dirname(os.path.abspath(__file__)), 'SceneGIF.ico'),
                os.path.abspath('SceneGIF.ico'),
            ]
            ico_path = next((p for p in ico_candidates if p and os.path.exists(p)), '')
            if not ico_path:
                return

            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x00000010
            
            # Setup 64-bit types
            user32.LoadImageW.restype = ctypes.c_void_p
            user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
            user32.FindWindowW.restype = ctypes.c_void_p
            user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
            user32.SendMessageW.restype = ctypes.c_void_p
            user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]

            hicon_sm = user32.LoadImageW(None, ico_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            hicon_lg = user32.LoadImageW(None, ico_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
            
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1
            pid = os.getpid()
            
            for _ in range(40):
                time.sleep(0.2)
                # 优先根据窗口标题查找
                hwnd = user32.FindWindowW(None, "SceneGIF 智能分镜提取")
                if hwnd:
                    if hicon_sm:
                        user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_sm)
                    if hicon_lg:
                        user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_lg)
                    apply_windows_titlebar_theme(_CURRENT_WIN_DARK_MODE)
                    break

                # 备用方案：按当前进程 PID 遍历顶层可见窗口
                found = []
                def enum_proc(h, _):
                    lpdw = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(h, ctypes.byref(lpdw))
                    if lpdw.value == pid and user32.IsWindowVisible(h):
                        found.append(h)
                    return True

                try:
                    cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                    user32.EnumWindows(cb_type(enum_proc), 0)
                    if found:
                        for h in found:
                            if hicon_sm:
                                user32.SendMessageW(h, WM_SETICON, ICON_SMALL, hicon_sm)
                            if hicon_lg:
                                user32.SendMessageW(h, WM_SETICON, ICON_BIG, hicon_lg)
                        apply_windows_titlebar_theme(_CURRENT_WIN_DARK_MODE)
                        break
                except Exception:
                    pass
        except Exception:
            pass
                
    threading.Thread(target=apply_icon_worker, daemon=True).start()

def start_app():
    # Setup Windows specific taskbar and titlebar icon
    setup_windows_icon()

    # 1. Find a free port
    port = get_free_port()
    global ACTIVE_SERVER_PORT
    ACTIVE_SERVER_PORT = port

    # Register native window opener with server
    try:
        from server import register_window_opener
        register_window_opener(open_native_workbench_window)
    except Exception as e:
        pass
    
    # 2. Start the local python server in a background daemon thread
    server_thread = threading.Thread(target=run_server, args=(port,), daemon=True)
    server_thread.start()
    
    # Wait until local HTTP server is actually accepting connections (prevents cold-start white screen on Windows)
    import socket as _sock
    _deadline = time.time() + 12.0
    while time.time() < _deadline:
        try:
            with _sock.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.08)
    _mark_hot_update_verified()
    
    import platform
    is_mac = platform.system() == 'Darwin'
    
    base_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    if is_mac:
        app_resources = os.path.abspath(os.path.join(os.path.dirname(sys.executable), '..', 'Resources'))
        icns_candidates = [
            os.path.join(base_dir, 'SceneGIF.icns'),
            os.path.join(app_resources, 'SceneGIF.icns'),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), 'SceneGIF.icns'),
        ]
        png_candidates = [
            os.path.join(base_dir, 'frontend', 'icon.png'),
            os.path.join(app_resources, 'frontend', 'icon.png'),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), 'frontend', 'icon.png'),
        ]
        win_icon = next((p for p in icns_candidates + png_candidates if os.path.exists(p)), None)
    else:
        ico_path = os.path.join(base_dir, 'SceneGIF.ico')
        if not os.path.exists(ico_path):
            ico_path = os.path.abspath('SceneGIF.ico')
        win_icon = ico_path if os.path.exists(ico_path) else None

    # 3. Create the native desktop window pointing to the server (16:10 adaptive across Mac & Win)
    try:
        main_api = Api()
        win_w, win_h, min_w, min_h = _compute_adaptive_window_size(is_mac)
        window = webview.create_window(
            'SceneGIF 智能分镜提取', 
            f'http://127.0.0.1:{port}', 
            width=win_w, 
            height=win_h,
            min_size=(min_w, min_h),
            background_color='#111113' if _CURRENT_WIN_DARK_MODE else '#ffffff',
            frameless=is_mac,
            easy_drag=False,
            transparent=False,
            js_api=main_api
        )
        main_api.set_window(window)
        
        # On macOS: set custom app icon (replacing Python rocket icon in Dock & dialogs) and bring window to front
        if is_mac:
            try:
                from AppKit import NSImage, NSAlert
                if win_icon and os.path.exists(win_icon):
                    _custom_ns_img = NSImage.alloc().initWithContentsOfFile_(win_icon)
                    if _custom_ns_img:
                        _orig_run_modal = NSAlert.runModal
                        def _patched_run_modal(self):
                            try:
                                self.setIcon_(_custom_ns_img)
                            except Exception:
                                pass
                            return _orig_run_modal(self)
                        NSAlert.runModal = _patched_run_modal
            except Exception:
                pass

            def bring_to_front():
                time.sleep(0.5)
                try:
                    from AppKit import NSApp, NSApplicationActivationPolicyRegular, NSImage
                    NSApp.setActivationPolicy_(NSApplicationActivationPolicyRegular)
                    if win_icon and os.path.exists(win_icon):
                        ns_img = NSImage.alloc().initWithContentsOfFile_(win_icon)
                        if ns_img:
                            NSApp.performSelectorOnMainThread_withObject_waitUntilDone_(
                                'setApplicationIconImage:', ns_img, False
                            )
                    NSApp.activateIgnoringOtherApps_(True)
                except Exception:
                    pass
            threading.Thread(target=bring_to_front, daemon=True).start()

        # On Windows: self-healing reload guard in case WebView2 finishes initializing before page paint
        if not is_mac:
            def _win_blank_guard():
                time.sleep(2.2)
                try:
                    body_len = window.evaluate_js("(document.body && document.body.innerHTML) ? document.body.innerHTML.length : 0")
                    if not body_len or int(body_len) < 100:
                        window.load_url(f'http://127.0.0.1:{port}')
                except Exception:
                    try:
                        window.load_url(f'http://127.0.0.1:{port}')
                    except Exception:
                        pass
            threading.Thread(target=_win_blank_guard, daemon=True).start()

        # Start the webview loop (this blocks the main thread)
        _wv_storage = os.path.join(APP_ROOT, "data", "webview_cache")
        try:
            os.makedirs(_wv_storage, exist_ok=True)
        except Exception:
            _wv_storage = None
        if not is_mac:
            # Force Edge WebView2 on Windows (never silently fall back to legacy IE11 mshtml which renders white screen)
            try:
                webview.start(gui='edgechromium', debug=False, private_mode=False, storage_path=_wv_storage, icon=win_icon)
            except TypeError:
                webview.start(gui='edgechromium', debug=False, private_mode=False)
        else:
            try:
                webview.start(debug=False, private_mode=False, icon=win_icon)
            except Exception:
                webview.start(debug=False, private_mode=False)
    except Exception as e:
        print(f"\n[提示] 原生桌面窗口组件启动遇到问题: {e}")
        print(f"[*] 正在自动为您在默认浏览器中打开界面: http://127.0.0.1:{port}")
        print("[*] 您可以直接在浏览器中正常使用全部功能！(关闭本控制台窗口即可退出)\n")
        import webbrowser
        webbrowser.open(f'http://127.0.0.1:{port}')
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    
    # Gracefully stop local llama-server GPU child process before os._exit (which skips atexit)
    try:
        from backend.local_qwen35_gpu import shutdown_qwen35_gpu_engine
        shutdown_qwen35_gpu_engine()
    except Exception:
        pass

    # Force kill the app to prevent background uvicorn/server threads from hanging
    os._exit(0)

if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    start_app()
