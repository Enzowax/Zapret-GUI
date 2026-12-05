"""Страница «Свои сайты» и карточка исключений Steam / Dota 2."""
import customtkinter as ctk
import zapret_core as zc
from ui.theme import FONT, LOG_BG, LOG_FG, MUTED


def add_games_excl_card(app, parent):
    """Карточка «Не трогать Steam / Dota 2» с тумблером."""
    c = app._card_row(parent, "🎮", "Не трогать Steam / Dota 2",
                      "Включите, если при обходе в Dota 2 не грузятся гайды/"
                      "сборки/гильдия (контент Steam идёт через те же сети, "
                      "что и обход). Касается и других игр Steam.")
    app.games_excl_switch = app._switch(c, app._on_games_excl_toggle)
    app.games_excl_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20),
                               pady=12, sticky="e")
    if zc.game_exclusions_present():
        app.games_excl_switch.select()


def add_sites_editor(app, parent, height=300):
    """Редактор пользовательских доменов."""
    c = app._card(parent)
    app.sites_box = ctk.CTkTextbox(c, height=height, font=("Consolas", 13),
                                   fg_color=LOG_BG, text_color=LOG_FG,
                                   border_width=0, wrap="none")
    app.sites_box.pack(fill="both", expand=True, padx=12, pady=(12, 6))
    app._enable_clipboard(app.sites_box)
    ctk.CTkLabel(c, text="По одному сайту в строке (например, rutracker.org). "
                 "Можно вставлять и ссылки целиком — лишнее уберётся, www. и "
                 "дубли отбросятся.", font=(FONT, 11), text_color=MUTED,
                 anchor="w", justify="left", wraplength=720).pack(
        fill="x", padx=14, pady=(0, 8))

    c = app._card(parent)
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=0, columnspan=3, padx=12, pady=12, sticky="w")
    app._btn(box, "💾  Сохранить и применить", app.on_sites_save,
             accent=True, width=220).pack(side="left", padx=4)
    app._btn(box, "Сбросить изменения", app._sites_load, width=170).pack(
        side="left", padx=4)
    app.sites_count = ctk.CTkLabel(box, text="", font=(FONT, 12), text_color=MUTED)
    app.sites_count.pack(side="left", padx=14)
    draft = getattr(app, "_sites_draft", None)
    if draft is not None:
        app._sites_draft = None
        app.sites_box.delete("1.0", "end")
        app.sites_box.insert("1.0", draft)
        saved_count = len(zc.read_user_domains())
        app.sites_count.configure(text=f"сейчас сохранено: {saved_count} (есть несохранённые правки)")
    else:
        app._sites_load()


def build_sites_page(app):
    p = app._page()
    app._title(p, "Свои сайты для обхода",
               "Добавьте сюда домены сайтов, которые нужно пробивать (например, "
               "rutracker.org). Они дополняют встроенные списки. По одному домену "
               "в строке — подпапки и поддомены учитываются автоматически.")
    app._section(p, "Список доменов")
    add_sites_editor(app, p, height=300)
    app._section(p, "Исключения из обхода")
    add_games_excl_card(app, p)
    return p
