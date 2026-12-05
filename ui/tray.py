"""Контроллер системного трея с кэшированием иконок и неблокирующим меню."""
import threading

from ui.theme import GREEN, MUTED, pick_color

try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_AVAILABLE = True
except Exception:
    pystray = None
    Image = None
    ImageDraw = None
    TRAY_AVAILABLE = False


def make_tray_image(asset_path, accent, running):
    try:
        base = Image.open(asset_path).convert("RGBA").resize((64, 64))
    except Exception:
        base = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(base)
        d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=accent)
        d.polygon([(34, 11), (19, 38), (30, 38), (27, 53), (45, 25), (33, 25)],
                  fill="#ffffff")
    img = base.copy()
    d = ImageDraw.Draw(img)
    dot = pick_color(GREEN if running else MUTED)
    d.ellipse([44, 44, 60, 60], fill=dot, outline="#15161c", width=2)
    return img


class TrayController:
    """Управляет значком трея, кэширует 2 состояния иконки и не блокирует меню."""

    def __init__(self, *, asset_path, get_accent, is_running, on_show, on_toggle, on_quit, on_error):
        self._asset_path = asset_path
        self._get_accent = get_accent
        self._is_running = is_running
        self._on_show = on_show
        self._on_toggle = on_toggle
        self._on_quit = on_quit
        self._on_error = on_error
        self.icon = None
        self._images = None
        self._last_running = None

    def _get_image(self, running):
        if not self._images:
            accent = self._get_accent()
            self._images = {
                False: make_tray_image(self._asset_path, accent, False),
                True: make_tray_image(self._asset_path, accent, True),
            }
        return self._images[bool(running)]

    def start(self):
        if not TRAY_AVAILABLE:
            return None
        menu = pystray.Menu(
            pystray.MenuItem("Показать", lambda: self._on_show(), default=True),
            pystray.MenuItem(
                lambda _i: "Остановить обход" if self._is_running() else "Запустить обход",
                lambda: self._on_toggle(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", lambda: self._on_quit()),
        )
        try:
            self.icon = pystray.Icon("ZapretGUI", self._get_image(False), "Zapret GUI", menu)
            self._last_running = False
            threading.Thread(target=self.icon.run, daemon=True).start()
        except Exception as exc:
            self.icon = None
            self._on_error(f"[трей] недоступен: {exc}")
        return self.icon

    def set_running(self, running):
        if self.icon is None or self._last_running is bool(running):
            return
        try:
            self.icon.icon = self._get_image(running)
            self._last_running = bool(running)
        except Exception:
            pass

    def invalidate_theme(self):
        self._images = None
        if self.icon is not None and self._last_running is not None:
            current = self._last_running
            self._last_running = None
            self.set_running(current)

    def notify(self, message, title):
        if self.icon is None:
            return
        try:
            self.icon.notify(message, title)
        except Exception:
            pass

    def stop(self):
        if self.icon is not None:
            self.icon.stop()
