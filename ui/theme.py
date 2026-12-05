"""Палитра оформления, вычисление акцентов и живое обновление темы без пересоздания UI."""
import customtkinter as ctk


WIN_BG = ("#f3f3f3", "#202020")
SIDEBAR_BG = ("#eeeeee", "#191919")
CARD_BG = ("#ffffff", "#2b2b2b")
CARD_HOVER = ("#f5f5f5", "#333333")
BTN_HOVER = ("#eaeaea", "#3b3b3b")
BORDER = ("#e5e5e5", "#383838")
SWITCH_OFF = ("#8a8a8a", "#646464")
SWITCH_KNOB = ("#ffffff", "#ffffff")
SWITCH_KNOB_HOVER = ("#f5f5f5", "#eeeeee")
SWITCH_BORDER = ("#8a8a8a", "#646464")
FIELD_BG = ("#fafafa", "#242424")
LOG_BG = ("#ffffff", "#242424")
LOG_FG = ("#252525", "#ededed")
TEXT = ("#202020", "#f5f5f5")
MUTED = ("#626262", "#b4b4b4")
MENU_BTN_LIGHT = "#f0f0f0"
MENU_BTN_HOVER_LIGHT = "#e6e6e6"

ON_ACCENT = "#ffffff"

THEMES = {
    "Сигнальная": (("#0f766e", "#0c5f58"), ("#0e7c75", "#0b645e")),
    "Синяя":      (("#005fb8", "#00549f"), ("#005fb8", "#006acb")),
    "Индиго":     (("#4f46e5", "#4338ca"), ("#5a5cf0", "#4a4cdb")),
    "Зелёная":    (("#15803d", "#166534"), ("#1f9e57", "#1a8849")),
    "Янтарная":   (("#b45309", "#92400e"), ("#c98a14", "#b0780f")),
    "Розовая":    (("#be185d", "#9d174d"), ("#d94f8f", "#c2417e")),
}
APPEARANCE = {"Тёмная": "dark", "Светлая": "light", "Системная": "system"}

GREEN = ("#107c10", "#6ccb5f")
RED = ("#c42b1c", "#ff99a4")
YELLOW = ("#8a5200", "#fce100")
FONT = "Segoe UI"
FONT_DISPLAY = "Segoe UI Semibold"
FONT_MONO = "Consolas"


def pick_color(c):
    """Вернуть одиночный цвет из пары (светлая, тёмная) по текущему режиму ctk."""
    if isinstance(c, (tuple, list)):
        return c[1] if ctk.get_appearance_mode() == "Dark" else c[0]
    return c


def lighten(hexc, amt):
    """Смешать цвет с белым на долю amt (0..1) — для светлого оттенка акцента."""
    h = hexc.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    r = int(r + (255 - r) * amt)
    g = int(g + (255 - g) * amt)
    b = int(b + (255 - b) * amt)
    return f"#{r:02x}{g:02x}{b:02x}"


def compute_accent_colors(name):
    """Вычислить (accent, accent_hover, seg_sel, seg_sel_hover) под текущий режим."""
    light_pair, dark_pair = THEMES.get(name, THEMES["Сигнальная"])
    light_mode = ctk.get_appearance_mode() == "Light"
    accent, accent_hover = light_pair if light_mode else dark_pair
    if light_mode:
        seg_sel = lighten(accent, 0.74)
        seg_sel_hover = lighten(accent, 0.64)
    else:
        seg_sel, seg_sel_hover = accent, accent_hover
    return accent, accent_hover, seg_sel, seg_sel_hover


class AccentRegistry:
    """Реестр акцентных виджетов для мгновенного обновления темы/акцента без destroy()."""

    def __init__(self):
        self._entries = []

    def clear(self):
        self._entries.clear()

    def register(self, widget, kind):
        self._entries.append((widget, kind))
        return widget

    def apply(self, accent, accent_hover, seg_sel, seg_sel_hover):
        alive = []
        for widget, kind in self._entries:
            exists = getattr(widget, "winfo_exists", None)
            if callable(exists):
                try:
                    res = exists()
                    if res is False or res == 0:
                        continue
                except Exception:
                    continue
            try:
                if kind == "accent_btn":
                    widget.configure(fg_color=accent, hover_color=accent_hover)
                elif kind == "switch":
                    widget.configure(progress_color=accent)
                elif kind == "seg":
                    widget.configure(selected_color=seg_sel, selected_hover_color=seg_sel_hover)
                elif kind == "menu":
                    widget.configure(
                        button_color=(MENU_BTN_LIGHT, accent),
                        button_hover_color=(MENU_BTN_HOVER_LIGHT, accent_hover),
                    )
                elif kind == "checkbox":
                    widget.configure(fg_color=accent, hover_color=accent_hover)
                elif kind == "progress":
                    widget.configure(progress_color=accent)
                elif kind == "accent_text":
                    widget.configure(text_color=accent)
                alive.append((widget, kind))
            except Exception:
                continue
        self._entries = alive
