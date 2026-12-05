"""Страницы настроек приложения (простой и полный режимы)."""
import customtkinter as ctk
import zapret_core as zc
from ui.theme import APPEARANCE, FONT, MUTED, THEMES


def build_simple_settings_page(app):
    p = app._page()
    app._title(p, "Настройки",
               "Оформление, запуск с Windows и обновления. Больше параметров — "
               "в полном режиме (переключатель внизу слева).")

    app._section(p, "Оформление")
    c = app._card_row(p, "🌗", "Тема", "Тёмная / светлая / системная")
    app.appearance_var = ctk.StringVar(
        value={v: k for k, v in APPEARANCE.items()}.get(
            app.cfg.get("appearance", "light"), "Тёмная"))
    app._seg(c, list(APPEARANCE.keys()), command=app._on_appearance_change,
             variable=app.appearance_var).grid(
        row=0, column=2, rowspan=2, padx=14, pady=12)

    c = app._card_row(p, "🎨", "Акцентный цвет", "Цвет кнопок и выделения")
    app.theme_var = ctk.StringVar(
        value=app.cfg.get("accent_name") if app.cfg.get("accent_name") in THEMES
        else "Синяя")
    app._menu(c, list(THEMES.keys()), app.theme_var, app._on_theme_change).grid(
        row=0, column=2, rowspan=2, padx=14, pady=12)

    app._section(p, "Запуск с Windows")
    c = app._card_row(p, "🚀", "Запускаться вместе с Windows",
                      "Приложение, обход и Telegram-прокси включатся сами "
                      "при входе в систему")
    app.full_autostart_switch = app._switch(c, app._on_full_autostart_toggle)
    app.full_autostart_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20),
                                   pady=12, sticky="e")
    app._sync_autostart_switch()

    app._section(p, "Обновления")
    c = app._card_row(p, "⬆", f"Версия {zc.APP_VERSION}",
                      "Проверить и установить новую версию с GitHub")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    app.upd_label = ctk.CTkLabel(box, text="", font=(FONT, 11), text_color=MUTED)
    app.upd_label.pack(side="left", padx=(0, 8))
    app._btn(box, "Проверить", app.on_check_update, accent=True,
             width=120).pack(side="left", padx=4)

    app._section(p, "Антивирус")
    c = app._card_row(p, "🛡", "Windows Defender",
                      "Добавить папку в исключения — меньше ложных срабатываний AV")
    app._btn(c, "Добавить в исключения", app.on_add_defender_exclusion,
             accent=True, width=200).grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    return p


def build_settings_page(app):
    p = app._page()
    app._title(p, "Настройки приложения",
               "Параметры самого приложения: обновления, оформление, трей, антивирус.")

    yield p
    yield
    app._section(p, "Обновления")
    yield
    c = app._card_row(p, "⬆", f"Версия {zc.APP_VERSION}",
                      "Проверить и установить новую версию с GitHub")
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    app.upd_label = ctk.CTkLabel(box, text="", font=(FONT, 11), text_color=MUTED)
    app.upd_label.pack(side="left", padx=(0, 8))
    app._btn(box, "Проверить", app.on_check_update, accent=True,
             width=120).pack(side="left", padx=4)

    yield
    c = app._card_row(p, "🔄", "Автопроверка обновлений",
                      "Проверять новые версии при запуске")
    app.update_switch = app._switch(c, app._on_update_toggle)
    app.update_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20), pady=12, sticky="e")
    if zc.get_update_enabled():
        app.update_switch.select()

    yield
    app._section(p, "Оформление")
    yield
    c = app._card_row(p, "🌗", "Тема", "Тёмная / светлая / системная")
    app.appearance_var = ctk.StringVar(
        value={v: k for k, v in APPEARANCE.items()}.get(
            app.cfg.get("appearance", "light"), "Тёмная"))
    app._seg(c, list(APPEARANCE.keys()), command=app._on_appearance_change,
             variable=app.appearance_var).grid(
        row=0, column=2, rowspan=2, padx=14, pady=12)

    yield
    c = app._card_row(p, "🎨", "Акцентный цвет", "Цвет кнопок и выделения")
    app.theme_var = ctk.StringVar(
        value=app.cfg.get("accent_name") if app.cfg.get("accent_name") in THEMES
        else "Синяя")
    app._menu(c, list(THEMES.keys()), app.theme_var, app._on_theme_change).grid(
        row=0, column=2, rowspan=2, padx=14, pady=12)

    yield
    app._section(p, "Поведение")
    yield
    c = app._card_row(p, "📥", "Сворачивать в трей",
                      "При закрытии окна прятать в трей (обход продолжит работать)")
    app.tray_switch = app._cfg_switch(c, "minimize_to_tray", default=True)
    app.tray_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20), pady=12, sticky="e")

    yield
    c = app._card_row(p, "🚀", "Полный автозапуск при включении ПК",
                      "Приложение, обход и Telegram-прокси стартуют при входе "
                      "в систему (свернётся в трей)")
    app.full_autostart_switch = app._switch(c, app._on_full_autostart_toggle)
    app.full_autostart_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20),
                                   pady=12, sticky="e")
    app._sync_autostart_switch()

    yield
    app._section(p, "Списки и обход")
    yield
    c = app._card_row(p, "📃", "Автообновление списков и IPSet",
                      "Раз в неделю подтягивать свежие списки сайтов и IP-набор "
                      "(ipset-all) из upstream — чтобы обход не устаревал")
    app.lists_auto_switch = app._cfg_switch(c, "lists_auto_update")
    app.lists_auto_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20), pady=12, sticky="e")

    yield
    c = app._card_row(p, "🔁", "Авто-переподбор при сбое",
                      "Если все запасные стратегии перестали работать — "
                      "автоматически запустить авто-поиск и применить лучшую")
    app.research_switch = app._cfg_switch(c, "auto_research_on_fail")
    app.research_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20), pady=12, sticky="e")

    yield
    c = app._card_row(p, "🔔", "Уведомления",
                      "Всплывающие сообщения о событиях обхода (переключение, "
                      "восстановление, обновление списков)")
    app.notif_switch = app._cfg_switch(c, "notifications", default=True)
    app.notif_switch.grid(row=0, column=2, rowspan=2, padx=(0, 20), pady=12, sticky="e")

    yield
    app._section(p, "Антивирус")
    yield
    c = app._card_row(p, "🛡", "Windows Defender",
                      "Добавить папку в исключения — меньше ложных срабатываний AV")
    app._btn(c, "Добавить в исключения", app.on_add_defender_exclusion,
             accent=True, width=200).grid(row=0, column=2, rowspan=2, padx=14, pady=12)
    return p
