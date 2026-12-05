"""Страница «Журнал»."""
import customtkinter as ctk
from ui.theme import BORDER, FIELD_BG, FONT, FONT_DISPLAY, FONT_MONO, LOG_BG, LOG_FG, MUTED, TEXT, WIN_BG


def build_log_page(app):
    p = ctk.CTkFrame(app.container, fg_color=WIN_BG)
    p.grid_rowconfigure(2, weight=1)
    p.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(p, text="Журнал", font=(FONT_DISPLAY, 25), text_color=TEXT,
                 anchor="w").grid(row=0, column=0, sticky="w", padx=16, pady=(12, 6))

    bar = ctk.CTkFrame(p, fg_color="transparent")
    bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 6))
    bar.grid_columnconfigure(0, weight=1)
    app.log_filter_var = ctk.StringVar()
    app.log_filter_var.trace_add("write", lambda *a: app._render_log())
    log_filter_entry = ctk.CTkEntry(bar, textvariable=app.log_filter_var, height=34,
                                    font=(FONT, 12), placeholder_text="Фильтр по тексту…",
                                    fg_color=FIELD_BG, text_color=TEXT,
                                    border_color=BORDER, border_width=1)
    log_filter_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
    app._enable_clipboard(log_filter_entry)
    app.log_count_lbl = ctk.CTkLabel(bar, text="", font=(FONT, 11), text_color=MUTED)
    app.log_count_lbl.grid(row=0, column=1, padx=(0, 8))
    app._btn(bar, "Копировать", app.on_copy_log, width=120).grid(row=0, column=2, padx=4)
    app._btn(bar, "Очистить", app.clear_log, width=110).grid(row=0, column=3, padx=(4, 0))

    app.logbox = ctk.CTkTextbox(p, font=(FONT_MONO, 12), fg_color=LOG_BG,
                                text_color=LOG_FG, wrap="none")
    app.logbox.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 12))
    app.logbox.configure(state="disabled")
    app.log_msg("Готово. Выберите пресет и нажмите «Запустить».")
    return p
