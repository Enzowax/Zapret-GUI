"""Страница «Диагностика и совместимость»."""
import customtkinter as ctk
from ui.theme import FONT, MUTED


def build_diag_page(app):
    p = app._page()
    app._title(p, "Диагностика и совместимость",
               "Проверка окружения: права, драйвер WinDivert, конфликты с другими "
               "обходами и сетевым ПО, порты, DNS, доступность сайтов. Рядом с "
               "проблемой — кнопка быстрого исправления.")

    app._section(p, "Действия")
    c = app._card(p)
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.grid(row=0, column=0, columnspan=3, padx=12, pady=12, sticky="w")
    app.btn_diag_run = app._btn(box, "🔄  Проверить заново", app.on_diag_run,
                                accent=True, width=190)
    app.btn_diag_run.pack(side="left", padx=4)
    app._btn(box, "Остановить конфликты", lambda: app.on_diag_fix("stop_conflicts"),
             width=190).pack(side="left", padx=4)
    app._btn(box, "Сбросить WinDivert", lambda: app.on_diag_fix("reset_windivert"),
             width=180).pack(side="left", padx=4)
    box2 = ctk.CTkFrame(c, fg_color="transparent")
    box2.grid(row=1, column=0, columnspan=3, padx=12, pady=(0, 12), sticky="w")
    app._btn(box2, "Перезапустить обход", app.on_diag_restart, width=190).pack(
        side="left", padx=4)
    app._btn(box2, "⚠ Остановить все winws", app.on_stop_all_winws,
             width=210).pack(side="left", padx=4)
    app._btn(box2, "🧹 Кэш Discord", app.on_clear_discord_cache,
             width=155).pack(side="left", padx=4)
    app._btn(box2, "Сохранить отчёт", app.on_support_bundle, width=170).pack(
        side="left", padx=4)

    c = app._card_row(p, "▣", "Чёрный экран в Discord",
                      "Если предпросмотр виден, проверьте передачу видео со стороны отправителя.")
    app._btn(c, "Проверить Go Live", app.on_screen_share_help, width=160).grid(
        row=0, column=2, rowspan=2, padx=14, pady=12)

    app._section(p, "Результаты проверки")
    app.diag_list = ctk.CTkFrame(p, fg_color="transparent")
    app.diag_list.pack(fill="x", padx=10, pady=0)
    ctk.CTkLabel(app.diag_list, text="Нажмите «Проверить заново».",
                 font=(FONT, 12), text_color=MUTED).pack(anchor="w", padx=8, pady=8)
    return p
