"""Windows notification-area integration. Callbacks never touch Tk widgets."""
import threading


class SystemTray:
    def __init__(self, send, title='视频文稿提取', name='video-transcript'):
        self.send = send
        self.title = title
        self.name = name
        self.icon = None
        self.thread = None
        self.stopping = threading.Event()

    def start(self):
        self.thread = threading.Thread(target=self._run, name='notification-area', daemon=True)
        self.thread.start()

    def _run(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
            image = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle((3, 3, 60, 60), radius=13, fill=(35, 115, 184, 255))
            draw.rounded_rectangle((14, 12, 50, 52), radius=4, fill='white')
            for y, end in ((23, 43), (31, 43), (39, 37)):
                draw.rounded_rectangle((20, y, end, y + 3), radius=1, fill=(35, 115, 184, 255))
            menu = pystray.Menu(
                pystray.MenuItem('打开窗口', lambda icon, item: self.send('tray_show'), default=True),
                pystray.MenuItem('退出程序', lambda icon, item: self.send('tray_exit')))
            self.icon = pystray.Icon(self.name, image, self.title, menu)
            def setup(icon):
                try:
                    if self.stopping.is_set():
                        icon.stop()
                        return
                    icon.visible = True
                    self._verify_windows_icon(icon)
                    self.send('tray_ready')
                except Exception as exc:
                    self.send('tray_error', str(exc))
                    icon.stop()
            self.icon.run(setup=setup)
            if not self.stopping.is_set():
                self.send('tray_error', '通知区域图标已停止运行')
        except Exception as exc:
            self.send('tray_error', str(exc))

    @staticmethod
    def _verify_windows_icon(icon):
        # pystray's Windows backend does not check Shell_NotifyIcon's result.
        # Refuse to hide the only window if Explorer did not register the icon.
        import ctypes
        from ctypes import wintypes
        class Identifier(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND),
                        ('uID', wintypes.UINT), ('guidItem', ctypes.c_byte * 16)]
        get_rect = ctypes.windll.shell32.Shell_NotifyIconGetRect
        get_rect.argtypes = [ctypes.POINTER(Identifier), ctypes.POINTER(wintypes.RECT)]
        get_rect.restype = ctypes.c_long
        identifier = Identifier()
        identifier.cbSize = ctypes.sizeof(Identifier)
        identifier.hWnd = icon._hwnd
        rect = wintypes.RECT()
        # pystray 0.19.5 uses ID 0; allow other backend versions that use id(icon).
        for uid in (0, id(icon) & 0xffffffff):
            identifier.uID = uid
            if get_rect(ctypes.byref(identifier), ctypes.byref(rect)) >= 0:
                return
        raise RuntimeError('Windows 未确认托盘图标，无法安全隐藏窗口')

    def notify(self, text):
        def invoke():
            try:
                if self.icon and not self.stopping.is_set():
                    self.icon.notify(text, self.title)
            except Exception:
                pass
        threading.Thread(target=invoke, daemon=True).start()

    def stop(self):
        self.stopping.set()
        if self.icon:
            self.icon.stop()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=3)
