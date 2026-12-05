"""Страница «Telegram-прокси»."""
import customtkinter as ctk
import zapret_core as zc
from ui.theme import BORDER, FIELD_BG, FONT, MUTED, TEXT


def build_tgws_page(app):
    p = app._page()
    app._title(p, "Telegram-прокси",
               "Встроенный MTProto-прокси для Telegram (WebSocket-мост). "
               "Отдельная программа не нужна — всё работает внутри приложения. "
               "Запустите прокси и добавьте ссылку в Telegram.")
    yield p
    yield
    app._section(p, "Статус")
    c = app._card(p)
    app.tg_dot = ctk.CTkLabel(c, text="●", font=(FONT, 24), text_color=MUTED)
    app.tg_dot.grid(row=0, column=0, rowspan=2, padx=(16, 12), pady=14)
    app.tg_title = ctk.CTkLabel(c, text="Проверка…", font=(FONT, 14, "bold"),
                                text_color=TEXT, anchor="w")
    app.tg_title.grid(row=0, column=1, sticky="sw", pady=(14, 0))
    app.tg_sub = ctk.CTkLabel(c, text="", font=(FONT, 11), text_color=MUTED, anchor="w")
    app.tg_sub.grid(row=1, column=1, sticky="nw", pady=(0, 14))

    yield
    app._section(p, "Управление")
    yield
    c = app._card_row(p, "✈", "Встроенный прокси",
                      f"Слушает {zc.TG_DEFAULT_HOST}:{zc.tg_get_port()}")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    app.btn_tg_start = app._btn(box, "▶  Запустить", app.on_tg_start, accent=True)
    app.btn_tg_start.pack(side="left", padx=4)
    app.btn_tg_stop = app._btn(box, "■  Остановить", app.on_tg_stop)
    app.btn_tg_stop.pack(side="left", padx=4)

    yield
    app._section(p, "Ссылка для Telegram")
    c = app._card(p)
    app.tg_link_var = ctk.StringVar(value=zc.tg_proxy_url())
    tg_link_entry = ctk.CTkEntry(c, textvariable=app.tg_link_var, font=(FONT, 12),
                                 height=36, fg_color=FIELD_BG, text_color=TEXT,
                                 border_width=0)
    tg_link_entry.grid(row=0, column=0, sticky="ew", padx=(12, 8), pady=12)
    app._enable_clipboard(tg_link_entry)
    c.grid_columnconfigure(0, weight=1)
    app._btn(c, "Скопировать", app.on_tg_copy, width=130).grid(
        row=0, column=1, padx=4, pady=12)
    app._btn(c, "Открыть в Telegram", app.on_tg_open, accent=True, width=180).grid(
        row=0, column=2, padx=(4, 12), pady=12)

    ctk.CTkLabel(
        p, wraplength=720, justify="left", font=(FONT, 11), text_color=MUTED,
        text=("Как подключить: «Открыть в Telegram» добавит прокси автоматически, "
              "либо вручную — Telegram → Настройки → Данные и память → Прокси → "
              "Добавить прокси → MTProto, и включите его.")
    ).pack(anchor="w", padx=12, pady=(6, 4))

    yield
    app._section(p, "Настройки прокси")
    yield
    c = app._card_row(p, "⚙", "Порт и секрет",
                      "Порт локального прокси и MTProto-секрет")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    app.tg_port_var = ctk.StringVar(value=str(zc.tg_get_port()))
    tg_port_entry = ctk.CTkEntry(box, textvariable=app.tg_port_var, width=80,
                                 height=36, font=(FONT, 13), justify="center",
                                 fg_color=FIELD_BG, text_color=TEXT,
                                 border_color=BORDER, border_width=1)
    tg_port_entry.pack(side="left", padx=4)
    app._enable_clipboard(tg_port_entry)
    app._btn(box, "Применить", app.on_tg_apply_port, width=110).pack(side="left", padx=4)
    app._btn(box, "Сменить секрет", app.on_tg_regen, width=150).pack(side="left", padx=4)

    yield
    c = app._card_row(p, "☁", "Запасной Cloudflare-прокси",
                      "Резерв через публичные Cloudflare-воркеры. Их общий пул "
                      "часто отдаёт 429 и вызывает обрывы — если Telegram и так "
                      "работает, выключите, чтобы убрать моргание.")
    app.cfproxy_switch = app._switch(c, app._on_cfproxy_toggle)
    app.cfproxy_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20), pady=12, sticky="e")
    if zc.tg_get_cfproxy():
        app.cfproxy_switch.select()

    yield
    app._section(p, "Статистика")
    c = app._card(p)
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=0, columnspan=3, padx=16, pady=14, sticky="w")
    app.pstat_conn = ctk.CTkLabel(box, text="Соединения: —", font=(FONT, 13),
                                  text_color=TEXT, anchor="w")
    app.pstat_conn.pack(anchor="w")
    app.pstat_traffic = ctk.CTkLabel(box, text="Трафик: —", font=(FONT, 13),
                                     text_color=MUTED, anchor="w")
    app.pstat_traffic.pack(anchor="w", pady=(2, 0))
    app._btn(c, "Обновить", app._refresh_proxy_stats, width=110).grid(
        row=0, column=3, padx=14, pady=12)

    yield
    app._section(p, "Диагностика прокси")
    yield
    c = app._card_row(p, "📜", "Лог прокси",
                      "Журнал соединений прокси — для разбора обрывов и сбросов")
    app._btn(c, "Открыть лог", app.on_open_proxy_log, width=140).grid(
        row=0, column=2, rowspan=2, padx=14, pady=12)
    return p
