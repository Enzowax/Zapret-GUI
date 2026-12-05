"""Страница «Авто-поиск стратегии»."""
from tkinter import ttk
import customtkinter as ctk

import zapret_core as zc
from ui.theme import FIELD_BG, FONT, MUTED


def build_auto_page(app, accent, accent_hover):
    p = app._page()
    app._title(p, "Авто-поиск стратегии",
               "Умный подбор: стратегии пробуются по приоритету — последняя "
               "рабочая, запасные из пула, похожие по типу десинка, затем "
               "остальные. В быстром режиме поиск останавливается, как только "
               "найдено несколько рабочих.")

    app._section(p, "Что проверять")
    c = app._card(p)
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=0, columnspan=3, padx=12, pady=10, sticky="w")
    app.svc_vars = {}
    for key in ("discord", "youtube", "google"):
        var = ctk.BooleanVar(value=(key != "google"))
        app.svc_vars[key] = var
        cb = ctk.CTkCheckBox(box, text=zc.AUTO_SERVICE_LABELS[key], variable=var,
                             font=(FONT, 13), fg_color=accent,
                             hover_color=accent_hover)
        cb.pack(side="left", padx=12)
        app._theme_registry.register(cb, "checkbox")
    box2 = ctk.CTkFrame(c, fg_color="transparent")
    box2.grid(row=1, column=0, columnspan=3, padx=12, pady=(0, 10), sticky="w")
    app.fast_var = ctk.BooleanVar(value=app.cfg.get("auto_fast", True))
    fast_cb = ctk.CTkCheckBox(box2, text="Быстрый режим (остановиться на первых рабочих)",
                              variable=app.fast_var, font=(FONT, 13), fg_color=accent,
                              hover_color=accent_hover, command=app._on_fast_toggle)
    fast_cb.pack(side="left", padx=12)
    app._theme_registry.register(fast_cb, "checkbox")
    ctk.CTkLabel(box2, text=f"выкл. — проверить все {len(app.presets)} и собрать полный пул",
                 font=(FONT, 11), text_color=MUTED).pack(side="left", padx=14)

    c = app._card(p)
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=0, columnspan=3, padx=12, pady=12, sticky="ew")
    app.btn_auto_start = app._btn(box, "🔍  Начать поиск", app.on_auto_start,
                                  accent=True, width=160)
    app.btn_auto_start.pack(side="left", padx=4)
    app.btn_auto_stop = app._btn(box, "■  Остановить", app.on_auto_stop, width=130)
    app.btn_auto_stop.pack(side="left", padx=4)
    app.btn_auto_stop.configure(state="disabled")
    app.auto_bar = ctk.CTkProgressBar(box, width=240, progress_color=accent,
                                      fg_color=FIELD_BG)
    app._theme_registry.register(app.auto_bar, "progress")
    app.auto_bar.pack(side="left", padx=14)
    app.auto_bar.set(0)
    app.auto_phase_lbl = ctk.CTkLabel(box, text="", font=(FONT, 12), text_color=MUTED)
    app.auto_phase_lbl.pack(side="left", padx=4)

    app._section(p, "Результаты (точная проверка кандидатов)")
    c = app._card(p)
    cols = ("strategy", "discord", "youtube", "google", "total", "ms")
    app.tree = ttk.Treeview(c, columns=cols, show="headings", height=10,
                            style="Zap.Treeview")
    heads = {"strategy": ("Стратегия", 250), "discord": ("Discord", 80),
             "youtube": ("YouTube", 80), "google": ("Google", 80),
             "total": ("Итог", 70), "ms": ("мс", 70)}
    for col in cols:
        t, w = heads[col]
        app.tree.heading(col, text=t)
        app.tree.column(col, width=w, anchor=("w" if col == "strategy" else "center"),
                        stretch=(col == "strategy"))
    app.tree.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
    c.grid_columnconfigure(0, weight=1)
    app._apply_tree_tags()

    c = app._card(p)
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=0, padx=12, pady=12, sticky="w")
    app.btn_apply_best = app._btn(box, "✔  Применить и запустить", app.on_apply_best,
                                  accent=True, width=200)
    app.btn_apply_best.pack(side="left", padx=4)
    app.btn_apply_best.configure(state="disabled")
    app.btn_install_best = app._btn(box, "Установить как службу",
                                    app.on_install_best, width=200)
    app.btn_install_best.pack(side="left", padx=4)
    app.btn_install_best.configure(state="disabled")
    return p
