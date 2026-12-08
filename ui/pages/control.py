"""Страницы «Управление Zapret» (полный режим) и «Главная» (простой режим),
плюс общий дашборд состояния и доступности сервисов."""
import customtkinter as ctk

import zapret_core as zc
from ui.theme import BORDER, FIELD_BG, FONT, FONT_DISPLAY, MUTED, TEXT


def build_dashboard(app, p, big=False):
    card = app._card(p)
    card.grid_columnconfigure(0, weight=1)
    card.grid_columnconfigure(1, weight=0)
    top = ctk.CTkFrame(card, fg_color="transparent")
    top.grid(row=0, column=0, sticky="ew", padx=24, pady=(24, 20))
    top.grid_columnconfigure(1, weight=1)
    app.ctl_dot = ctk.CTkLabel(top, text="●", width=48, height=48,
                               corner_radius=12, fg_color=FIELD_BG,
                               font=(FONT, 26), text_color=MUTED)
    app.ctl_dot.grid(row=0, column=0, rowspan=2, padx=(0, 16))
    app.ctl_status_title = ctk.CTkLabel(top, text="Проверка подключения…",
                                        font=(FONT_DISPLAY, 24), text_color=TEXT,
                                        anchor="w")
    app.ctl_status_title.grid(row=0, column=1, sticky="w")
    app.ctl_status_sub = ctk.CTkLabel(top, text="", font=(FONT, 12),
                                      text_color=MUTED, anchor="w", justify="left",
                                      wraplength=500)
    app.ctl_status_sub.grid(row=1, column=1, sticky="w", pady=(5, 0))
    actions = ctk.CTkFrame(card, fg_color="transparent")
    actions.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 24))
    app.btn_start = app._btn(actions, "Запустить обход", app.on_start,
                             accent=True, width=180)
    app.btn_start.configure(height=42)
    app.btn_start.pack(side="left")
    app.btn_stop = app._btn(actions, "Остановить", app.on_stop, width=130)
    app.btn_stop.configure(height=42)
    app.btn_stop.pack(side="left", padx=10)
    app.health_summary_lbl = ctk.CTkLabel(actions, text=app._health_summary,
                                          font=(FONT, 11), text_color=MUTED, anchor="e")
    app.health_summary_lbl.pack(side="right")
    app.btn_health_check = app._btn(actions, "Проверить связь", app.on_health_check, width=140)
    app.btn_health_check.pack(side="right", padx=(0, 12))
    ctk.CTkFrame(card, height=1, fg_color=BORDER).grid(row=2, column=0, sticky="ew")
    health = ctk.CTkFrame(card, fg_color="transparent")
    health.grid(row=3, column=0, sticky="ew", padx=16, pady=16)
    health.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="health")
    app.health_widgets = {}
    for col, (key, label) in enumerate((("discord", "Discord"), ("youtube", "YouTube"),
                                        ("google", "Google"), ("telegram", "Telegram"))):
        cell = ctk.CTkFrame(health, fg_color=FIELD_BG, corner_radius=8)
        cell.grid(row=0, column=col, sticky="nsew", padx=4)
        ctk.CTkLabel(cell, text=label, font=(FONT, 12), text_color=MUTED,
                     anchor="w").pack(fill="x", padx=12, pady=(10, 2))
        values = ctk.CTkFrame(cell, fg_color="transparent")
        values.pack(fill="x", padx=12, pady=(0, 10))
        dot = ctk.CTkLabel(values, text="●", font=(FONT, 12), width=14, text_color=MUTED)
        dot.pack(side="left", padx=(0, 5))
        value = ctk.CTkLabel(values, text="Не проверено", font=(FONT_DISPLAY, 13), text_color=TEXT)
        value.pack(side="left")
        if key == "telegram":
            app.dash_proxy_dot, app.dash_proxy_lbl = dot, value
        else:
            app.health_widgets[key] = (dot, value, label)
    app._render_health()
    ctk.CTkLabel(card, text="Время TLS-подключения к сайту. Голос и демонстрация Discord проверяются в звонке.",
                 font=(FONT, 11), text_color=MUTED).grid(row=4, column=0, sticky="w", padx=24, pady=(0, 12))


def build_simple_page(app):
    p = app._page()
    app._title(p, "Главная", "Подключение, доступность сервисов и быстрые действия.")
    app._init_strategy_var()
    app._build_dashboard(p, big=True)
    app._section(p, "Быстрые действия")
    c = app._card(p)
    c.grid_columnconfigure(0, weight=1)
    c.grid_columnconfigure(1, weight=0)
    ctk.CTkLabel(c, text="Telegram", font=(FONT_DISPLAY, 17), text_color=TEXT,
                 anchor="w").grid(row=0, column=0, sticky="w", padx=24, pady=(20, 4))
    ctk.CTkLabel(c, text="Подключите встроенный прокси для сообщений, фото и видео.",
                 font=(FONT, 12), text_color=MUTED, anchor="w", justify="left",
                 wraplength=520).grid(row=1, column=0, sticky="w", padx=24)
    actions = ctk.CTkFrame(c, fg_color="transparent")
    actions.grid(row=2, column=0, sticky="w", padx=24, pady=(16, 20))
    app._btn(actions, "Открыть прокси в Telegram", app.on_tg_open, accent=True,
             width=190).pack(side="left")
    app._btn(actions, "Скопировать ссылку", app.on_tg_copy, width=180).pack(side="left", padx=10)
    c = app._card(p)
    c.grid_columnconfigure(0, weight=1)
    c.grid_columnconfigure(1, weight=0)
    ctk.CTkLabel(c, text="Не получается подключиться?", font=(FONT_DISPLAY, 17),
                 text_color=TEXT, anchor="w").grid(row=0, column=0, sticky="w",
                                                   padx=24, pady=(20, 4))
    ctk.CTkLabel(c, text="Авто-поиск проверит стратегии и включит лучшую из найденных.",
                 font=(FONT, 12), text_color=MUTED, anchor="w", justify="left",
                 wraplength=520).grid(row=1, column=0, sticky="w", padx=24)
    actions = ctk.CTkFrame(c, fg_color="transparent")
    actions.grid(row=2, column=0, sticky="ew", padx=24, pady=(16, 20))
    app.simple_fix_btn = app._btn(actions, "Подобрать настройку", app.on_simple_fix, width=190)
    app.simple_fix_btn.pack(side="left")
    app._btn(actions, "Отчёт для поддержки", app.on_support_bundle, width=180).pack(side="left", padx=10)
    app.simple_fix_lbl = ctk.CTkLabel(c, text="", font=(FONT, 12), text_color=MUTED,
                                      anchor="w", wraplength=520)
    app.simple_fix_lbl.grid(row=3, column=0, sticky="w", padx=24, pady=(0, 8))
    return p


def build_control_page(app):
    p = app._page()
    app._title(p, "Управление Zapret",
               "Выберите пресет и запустите обход. Пресеты хранятся в "
               "presets.json. Тонкая настройка — в разделе «Настройки».")

    # --- плитка-дашборд: статус + здоровье + Старт/Стоп (сигнатура) ---
    app._section(p, "Состояние")
    app._build_dashboard(p)

    app._section(p, "Пресет обхода блокировок")
    c = app._card_row(p, "⭐", "Текущий пресет", "Выберите стратегию обхода")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    names = app._init_strategy_var()
    app.strategy_menu = app._menu(box, names or ["—"], app.strategy_var,
                                  app._on_strategy_pick, width=290)
    app.strategy_menu.pack(side="left", padx=4)
    app._btn(box, "Аргументы", app.show_args, width=110).pack(side="left", padx=4)
    app.preset_hint = ctk.CTkLabel(c, text="", font=(FONT, 11), text_color=MUTED,
                                   anchor="w")
    app.preset_hint.grid(row=2, column=1, sticky="w", padx=(20, 16), pady=(0, 14))
    app._update_preset_hint()

    app._section(p, "Автозапуск при старте Windows (служба)")
    c = app._card_row(p, "🔁", "Служба zapret",
                      "Обход стартует автоматически при включении ПК")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    app.svc_label = ctk.CTkLabel(box, text="…", font=(FONT, 12), text_color=MUTED)
    app.svc_label.pack(side="left", padx=(0, 10))
    app.btn_svc_install = app._btn(box, "Установить", app.on_install_service, accent=True,
                                   width=120)
    app.btn_svc_install.pack(side="left", padx=4)
    app.btn_svc_remove = app._btn(box, "Удалить", app.on_remove_service, width=110)
    app.btn_svc_remove.pack(side="left", padx=4)

    app._section(p, "Параметры обхода")
    c = app._card_row(p, "▶", "YouTube WS",
                      "Профиль загрузки видео. Применяется при следующем запуске пресета.")
    app.youtube_ws_var = ctk.StringVar(value=app.cfg.get("youtube_ws", "ws-disorder"))
    app._menu(c, list(zc.YOUTUBE_WS), app.youtube_ws_var, app._on_youtube_ws).grid(
        row=0, column=2, rowspan=2, padx=14, pady=12)
    c = app._card_row(p, "🎮", "Игровой фильтр", "Расширяет диапазон портов для игр")
    app.game_seg = app._seg(c, ["Выкл", "TCP+UDP", "TCP", "UDP"],
                            command=app._on_game_seg)
    app.game_seg.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    app.game_seg.set({"off": "Выкл", "all": "TCP+UDP", "tcp": "TCP",
                      "udp": "UDP"}[zc.get_game_mode()])

    c = app._card_row(p, "🔢", "Порты игрового фильтра",
                      "TCP и UDP порты через запятую, например 1024-1934,1936-65535")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    gf_tcp, gf_udp = zc.get_game_ranges()
    app.game_tcp_var = ctk.StringVar(value=gf_tcp)
    app.game_udp_var = ctk.StringVar(value=gf_udp)
    for label, var in (("TCP", app.game_tcp_var), ("UDP", app.game_udp_var)):
        ctk.CTkLabel(box, text=label, font=(FONT, 12), text_color=MUTED).pack(side="left", padx=(4, 2))
        entry = ctk.CTkEntry(box, textvariable=var, width=130, height=36, font=(FONT, 13),
                             justify="center", fg_color=FIELD_BG, text_color=TEXT,
                             border_color=BORDER, border_width=1)
        entry.pack(side="left", padx=4)
        app._enable_clipboard(entry)
    app._btn(box, "Применить", app._on_game_ports_apply, width=110).pack(side="left", padx=4)

    fake_files = zc.list_active_fake_candidates()
    if fake_files:
        cur_fakes = zc.get_active_fakes()
        c = app._card_row(p, "🎭", "Активные UDP-фейки",
                          "Замена пакетов-приманок для Discord Voice и GameFilter UDP (Flowseal 2.0)")
        box = ctk.CTkFrame(c, fg_color="transparent")
        box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
        app.fake_discord_var = ctk.StringVar(
            value=cur_fakes.get("discord") if cur_fakes.get("discord") in fake_files else fake_files[0])
        app.fake_game_var = ctk.StringVar(
            value=cur_fakes.get("game") if cur_fakes.get("game") in fake_files else fake_files[0])
        ctk.CTkLabel(box, text="Discord", font=(FONT, 11), text_color=MUTED).pack(side="left", padx=(2, 4))
        app._menu(box, fake_files, app.fake_discord_var,
                  lambda v: app._on_fake_change("discord", v), width=175).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(box, text="Игры", font=(FONT, 11), text_color=MUTED).pack(side="left", padx=(2, 4))
        app._menu(box, fake_files, app.fake_game_var,
                  lambda v: app._on_fake_change("game", v), width=175).pack(side="left")

    c = app._card_row(p, "🚀", "Автозапуск обхода",
                      "Запускать обход при старте приложения")
    app.autostart_switch = app._cfg_switch(
        c, "autostart_bypass",
        on_msg="Автозапуск обхода: включён", off_msg="Автозапуск обхода: выключен")
    app.autostart_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20), pady=12, sticky="e")

    c = app._card_row(p, "🩺", "Авто-восстановление",
                      "Перезапускать обход, если он упал или перестал работать")
    app.recovery_switch = app._cfg_switch(
        c, "auto_recovery",
        on_msg="Авто-восстановление: включено", off_msg="Авто-восстановление: выключено")
    app.recovery_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20), pady=12, sticky="e")

    c = app._card_row(p, "🔒", "Шифрованный DNS (DoH)",
                      "Системный DNS через DoH (часть блокировок — по DNS)")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    _doh = zc.doh_status()
    app.doh_provider = ctk.StringVar(
        value={"cloudflare": "Cloudflare", "google": "Google"}.get(_doh["provider"], "Cloudflare"))
    app._seg(box, ["Cloudflare", "Google"], command=app._on_doh_provider_change,
             variable=app.doh_provider).pack(side="left", padx=6)
    app.doh_switch = app._switch(box, app._on_doh_toggle)
    app.doh_switch.pack(side="left", padx=10)
    if _doh["enabled"]:
        app.doh_switch.select()

    c = app._card_row(p, "🌐", "IPSet-фильтр",
                      "Список IP для обхода: Список (loaded), Выкл (none) или Все (any)")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    app.ipset_label = ctk.CTkLabel(box, text="…", font=(FONT, 11), text_color=MUTED)
    app.ipset_label.pack(side="left", padx=(0, 8))
    app.ipset_seg = app._seg(box, ["Список", "Выкл", "Все"], command=app._on_ipset_seg)
    app.ipset_seg.pack(side="left", padx=(0, 8))
    app.ipset_seg.set({"loaded": "Список", "none": "Выкл", "any": "Все"}.get(
        zc.get_ipset_mode(), "Список"))
    app._btn(box, "Обновить", app.on_update_ipset, width=105).pack(side="left")

    c = app._card_row(p, "📃", "Списки доменов",
                      "Встроенные списки сайтов (Discord, YouTube и др.)")
    app.lists_label = ctk.CTkLabel(c, text="", font=(FONT, 12), text_color=MUTED)
    app.lists_label.grid(row=0, column=2, rowspan=2, padx=(0, 8), pady=12, sticky="e")
    app._btn(c, "Обновить", app.on_update_lists, width=110).grid(
        row=0, column=3, rowspan=2, padx=14, pady=12)
    app._refresh_lists_label()

    app._section(p, "Инструменты")
    c = app._card(p)
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=0, columnspan=3, padx=12, pady=12, sticky="w")
    app._btn(box, "Диагностика", app.on_diagnostics).pack(side="left", padx=4)
    app._btn(box, "Тест соединения", app.on_test).pack(side="left", padx=4)
    app._btn(box, "Сохранить отчёт", app.on_support_bundle, width=160).pack(
        side="left", padx=4)
    app._btn(box, "Папка логов", app.on_open_logs, width=130).pack(side="left", padx=4)
    app._btn(box, "Вернуть последнюю рабочую", app.on_restore_last_working,
             width=210).pack(side="left", padx=4)
    box2 = ctk.CTkFrame(c, fg_color="transparent")
    box2.grid(row=1, column=0, columnspan=3, padx=12, pady=(0, 12), sticky="w")
    app._btn(box2, "Экспорт настроек", app.on_export_settings, width=160).pack(
        side="left", padx=4)
    app._btn(box2, "Импорт настроек", app.on_import_settings, width=160).pack(
        side="left", padx=4)
    return p
