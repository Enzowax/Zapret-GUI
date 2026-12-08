# Zapret GUI 2.48.0

Крупное обновление движка и функциональности по актуальным версиям `bol-van/zapret-win-bundle`, `Flowseal/zapret-discord-youtube` (2.0.0) и `Flowseal/tg-ws-proxy` (v1.12.0).

### Движок zapret2 v1.0.8 (bol-van)
- Обновлены `bin/winws2.exe`, `lua/zapret-lib.lua` и `lua/zapret-antidpi.lua` до **zapret2 v1.0.8** (`93fbe9af`): исправлен редкий баг подсчёта L4/UDP-чексумм (исключена нулевая UDP-чексумма — важно для Discord Voice и QUIC), исправлен пересчёт длин фрагментированных пакетов и работа `ipcache-hostname`.

### Возможности и диагностика Flowseal 2.0
- **Переключатель режима IPSet-фильтра** на вкладке «Управление»: `Список` (`loaded`), `Выкл` (`none`), `Все` (`any`) с безопасным резервным копированием (`ipset-all.txt.backup`). Исправлен баг, при котором обновление IPSet из режима `none`/`any` перезаписывало бэкап пустой заглушкой.
- **Активные UDP-фейки (`Replace Active Fakes`)**: замена `ACTIVE_DISCORD_UDP.bin` и `ACTIVE_GAME_UDP.bin` на любой `.bin`-фейк из папки `bin/` прямо из интерфейса; `verify_runtime()` больше не сбрасывает выбранный пользователем фейк при перезапуске.
- **Очистка кэша Discord**: кнопка «🧹 Кэш Discord» в «Диагностике» закрывает клиенты Discord (Stable / PTB / Canary / Development) и очищает `Cache`, `Code Cache`, `GPUCache`.
- **Расширенная диагностика**: проверка системного прокси Windows (реестр), папки OneDrive, записей `youtube.com`/`youtu.be` в `hosts`, сервиса `AdguardSvc.exe` (конфликт с Discord), а также Check Point (`TracSrvWrapper`, `EPWD`), `Intel Connectivity Network Service` и `HappService`. Исправлена устойчивость пакетного опроса служб Win32 SCM при `ERROR_ACCESS_DENIED` на одной защищённой службе.

### Telegram-прокси (`tg-ws-proxy` v1.12.0)
- Добавлен тумблер **«Мультиплексирование медиа (HTTP/2)»** (`tg_h2_media`) — отключение помогает при частых ошибках `h2_err`.
- Добавлена настройка **своих доменов CF Proxy**, **Cloudflare Workers** и таблицы **DC → IP** (в том числе рекомендация `4:149.154.167.220` для загрузки медиа без Premium).
- Ошибки привязки порта (`WSAEADDRINUSE`, `WSAEACCES`, `WSAEADDRNOTAVAIL`) выводятся с понятными русскими подсказками вместо сырого `OSError`.

### Надёжность проверок
- HTTP-проверка стратегий отклоняет оборванные ответы и неполные заголовки (`d1741d2`) и корректно отрабатывает первый сброс `wssize_first_retry`.
