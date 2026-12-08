# -*- coding: utf-8 -*-
"""
zapret_core — вся логика обхода без GUI: пути, пресеты (как данные), разбор
аргументов, управление процессом/службой, настройки, асинхронные проверки
соединения, контроль целостности и TgWsProxy.

Работает и как обычный скрипт, и внутри собранного PyInstaller .exe.

Фаза 1: стратегии хранятся декларативно в presets.json (а не парсятся из .bat
на лету); встроенные бинарники проверяются по SHA-256 при запуске .exe.
"""

import os
import re
import sys
import ssl
import json
import time
import codecs
import shutil
import socket
import ctypes
from zapret_network import network_identity
import hashlib
import zipfile
import asyncio
import threading
import subprocess
import urllib.request
import tempfile
import ipaddress

from core import config as _core_config
from core import doh as _core_doh
from core import updater as _core_updater
from core import windows as _core_windows


# --------------------------------------------------------------------------- #
#  Базовые пути (с учётом запуска из .exe)
# --------------------------------------------------------------------------- #
def _writable_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        test = os.path.join(path, ".write_test.tmp")
        with open(test, "w") as f:
            f.write("x")
        os.remove(test)
        return True
    except Exception:
        return False


def _compute_base():
    """Рабочая папка: рядом со скриптом, а для .exe — рядом с exe
    (или %LOCALAPPDATA%\\ZapretControl, если рядом с exe писать нельзя)."""
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        if _writable_dir(exe_dir):
            return exe_dir
        return os.path.join(
            os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "ZapretControl")
    return os.path.dirname(os.path.abspath(__file__))


BASE = _compute_base()

BIN = os.path.join(BASE, "bin") + os.sep
LISTS = os.path.join(BASE, "lists") + os.sep
UTILS = os.path.join(BASE, "utils")
LOGS = os.path.join(BASE, "logs")
WINWS = os.path.join(BIN, "winws2.exe")
LEGACY_WINWS = os.path.join(BIN, "winws.exe")

GAME_FLAG = os.path.join(UTILS, "game_filter.enabled")
UPDATE_FLAG = os.path.join(UTILS, "check_updates.enabled")
IPSET_FILE = os.path.join(LISTS, "ipset-all.txt")
CONFIG_FILE = os.path.join(UTILS, "app_config.json")
PRESETS_JSON = os.path.join(BASE, "presets.json")

SERVICE_NAME = "zapret"
IPSET_URL = ("https://raw.githubusercontent.com/Flowseal/zapret-discord-youtube/"
             "refs/heads/main/.service/ipset-service.txt")

# Пользовательский список доменов для обхода (уже подключён во всех стратегиях
# как --hostlist=...list-general-user.txt). Сюда пишем сайты, добавленные
# пользователем (например, rutracker.org).
USER_LIST_FILE = os.path.join(LISTS, "list-general-user.txt")

# Автообновление дефолтных списков доменов из upstream (Flowseal).
LIST_RAW_BASE = ("https://raw.githubusercontent.com/Flowseal/"
                 "zapret-discord-youtube/refs/heads/main/lists/")
LIST_UPDATE_FILES = ("list-general.txt", "list-exclude.txt", "list-google.txt")
LISTS_UPDATE_INTERVAL_DAYS = 7

# Файл пользовательских исключений IP для winws (уже подключён во всех стратегиях
# как --ipset-exclude=...ipset-exclude-user.txt).
IPSET_EXCLUDE_USER_FILE = os.path.join(LISTS, "ipset-exclude-user.txt")
# Лог встроенного Telegram-прокси.
TG_PROXY_LOG = os.path.join(LOGS, "tg_proxy.log")
# Официальные диапазоны Telegram (core.telegram.org/resources/cidr.txt, IPv4).
# Исключаются из DPI-десинка winws: Telegram обслуживает встроенный прокси,
# обходу (Discord/YouTube) трогать его соединения незачем — это вызывает обрывы.
TELEGRAM_IP_RANGES = [
    "91.105.192.0/23", "91.108.4.0/22", "91.108.8.0/22", "91.108.12.0/22",
    "91.108.16.0/22", "91.108.20.0/22", "91.108.56.0/22",
    "95.161.64.0/20", "149.154.160.0/20", "185.76.151.0/24",
]

# --- версия приложения и источник обновлений (GitHub) ---
APP_VERSION = "2.48.0"
GITHUB_OWNER = "Enzowax"
GITHUB_REPO = "Zapret-GUI"
GITHUB_API_LATEST = (f"https://api.github.com/repos/{GITHUB_OWNER}/"
                     f"{GITHUB_REPO}/releases/latest")
GITHUB_RELEASES_PAGE = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"

CREATE_NO_WINDOW = 0x08000000
CONFLICTING_SERVICES = ["GoodbyeDPI", "discordfix_zapret", "winws1", "winws2"]
# Сторонние DPI-обходы (процессы), которые мешают нашему winws/WinDivert.
# winws.exe и ZapretControl.exe сюда НЕ входят — это мы сами.
DPI_CONFLICT_PROCS = ["goodbyedpi.exe", "byedpi.exe", "ciadpi.exe",
                      "spoofdpi.exe", "zapret.exe"]
# Сетевые «оптимизаторы»/драйверы, известные конфликтами с WinDivert (Flowseal 2.0).
NIC_CONFLICT = {
    "SmartByteNetworkService": "SmartByte (Dell)",
    "KillerNetworkService": "Killer Networking",
    "Killer Analytics Service": "Killer Analytics",
    "RivetNetworking": "Rivet/Killer",
    "cFosSpeed": "cFosSpeed",
    "ICNS": "Intel Connectivity Network Service",
    "Intel(R) Connectivity Network Service": "Intel Connectivity Network Service",
    "TracSrvWrapper": "Check Point VPN",
    "EPWD": "Check Point Endpoint",
    "HappService": "Happ VPN",
}
ACTIVE_FAKE_TARGETS = {
    "discord": "ACTIVE_DISCORD_UDP.bin",
    "game": "ACTIVE_GAME_UDP.bin",
}
TG_DEFAULT_DC_IP = ["2:149.154.167.220", "4:149.154.167.220"]

# Цели авто-поиска. Проверяется TLS-рукопожатие с нужным SNI.
AUTO_TARGETS = {
    "discord": ["discord.com", "gateway.discord.gg", "cdn.discordapp.com"],
    "youtube": ["www.youtube.com", "i.ytimg.com", "redirector.googlevideo.com"],
    "google":  ["www.google.com", "www.gstatic.com"],
}
AUTO_QUICK_HOST = {"discord": "discord.com", "youtube": "www.youtube.com",
                   "google": "www.google.com"}
AUTO_SERVICE_LABELS = {"discord": "Discord", "youtube": "YouTube", "google": "Google"}

QUICK_WAIT = 2.0
QUICK_TIMEOUT = 2.0
FULL_WAIT = 3.5
FULL_TIMEOUT = 3.0

# авто-восстановление (watchdog)
WATCHDOG_INTERVAL = 45          # сек между проверками
RECOVERY_COOLDOWN = 10 * 60     # повторная проверка неудачной стратегии
WATCHDOG_FAIL_THRESHOLD = 2     # подряд неудачных проверок до перезапуска

# встроенный Telegram-прокси (вшитый пакет tgproxy)
TG_DEFAULT_HOST = "127.0.0.1"
TG_DEFAULT_PORT = 1443

# подпапки и файлы, которые разворачиваются из .exe рядом с ним при первом запуске
RUNTIME_SUBDIRS = ("bin", "lua", "lists", "utils")
RUNTIME_ROOT_FILES = ("presets.json",)
# файлы, чья целостность критична (проверяются по SHA-256)
INTEGRITY_SUBDIRS = ("bin", "lua")
# апстрим-дефолты (списки/утилиты), которые ДОСЫЛАЮТСЯ при обновлении сборки:
# при смене версии один раз перезаписываются свежими из .exe. Пользовательские
# *-user.txt и управляемый через тумблер ipset-all.txt здесь НЕ перечислены —
# их трогать нельзя.
REFRESH_DEFAULT_FILES = (
    os.path.join("lists", "list-general.txt"),
    os.path.join("lists", "list-google.txt"),
    os.path.join("lists", "list-exclude.txt"),
    os.path.join("lists", "ipset-exclude.txt"),
)


# --------------------------------------------------------------------------- #
#  Развёртывание и контроль целостности встроенных файлов (для .exe)
# --------------------------------------------------------------------------- #
def _meipass():
    return getattr(sys, "_MEIPASS", None) if getattr(sys, "frozen", False) else None


def ensure_runtime():
    """Однократно распаковать встроенные bin/lists/utils, presets.json,
    пресеты *.bat и TgWsProxy рядом с exe. Существующее не перезаписывается."""
    src = _meipass()
    if not src or not os.path.isdir(src):
        return []
    copied = []

    def copy_if_absent(sp, dp):
        if os.path.isfile(sp) and not os.path.exists(dp):
            try:
                os.makedirs(os.path.dirname(dp), exist_ok=True)
                shutil.copy2(sp, dp)
                copied.append(dp)
            except Exception:
                pass

    os.makedirs(BASE, exist_ok=True)
    for sub in RUNTIME_SUBDIRS:
        s = os.path.join(src, sub)
        if os.path.isdir(s):
            for name in os.listdir(s):
                copy_if_absent(os.path.join(s, name), os.path.join(BASE, sub, name))
    for name in os.listdir(src):
        if name.lower().endswith(".bat"):
            copy_if_absent(os.path.join(src, name), os.path.join(BASE, name))
    for name in RUNTIME_ROOT_FILES:
        copy_if_absent(os.path.join(src, name), os.path.join(BASE, name))
    return copied


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


_runtime_verify_errors = []


def runtime_verify_errors():
    """Список (путь, ошибка) файлов, которые не удалось обновить при verify_runtime()."""
    return list(_runtime_verify_errors)


def verify_runtime():
    """Сверить критичные бинарники на диске со встроенными в .exe и
    перезаписать повреждённые/изменённые. Возвращает список исправленных."""
    global _runtime_verify_errors
    _runtime_verify_errors = []
    src = _meipass()
    if not src or not os.path.isdir(src):
        return []
    fixed = []
    try:
        custom_fakes = load_config().get("custom_fakes") or {}
    except Exception:
        custom_fakes = {}
    protected_fakes = {
        ACTIVE_FAKE_TARGETS[k].lower()
        for k, v in custom_fakes.items()
        if k in ACTIVE_FAKE_TARGETS and isinstance(v, str) and v.strip()
    }
    for sub in INTEGRITY_SUBDIRS:
        s = os.path.join(src, sub)
        d = os.path.join(BASE, sub)
        if not os.path.isdir(s):
            continue
        for name in os.listdir(s):
            sp, dp = os.path.join(s, name), os.path.join(d, name)
            if not os.path.isfile(sp):
                continue
            if sub == "bin" and name.lower() in protected_fakes and os.path.isfile(dp):
                continue
            try:
                if (not os.path.isfile(dp)) or _sha256(sp) != _sha256(dp):
                    os.makedirs(d, exist_ok=True)
                    shutil.copy2(sp, dp)
                    fixed.append(dp)
            except Exception as exc:
                _runtime_verify_errors.append((dp, str(exc)))
    return fixed


def refresh_defaults():
    """Досылает обновлённые апстрим-дефолты (домен-списки/утилиты) из встроенных
    в .exe на уже существующую установку при обновлении версии.

    В отличие от bin это не «целостность», а «свежие апстрим-данные»: перезапись
    выполняется один раз на новую версию (метка defaults_version в конфиге),
    чтобы не затирать ручные правки пользователя при каждом запуске. Файл
    обновляется только если действительно отличается. Пользовательские
    *-user.txt и управляемый тумблером ipset-all.txt не затрагиваются."""
    src = _meipass()
    if not src or not os.path.isdir(src):
        return []
    cfg = load_config()
    if cfg.get("defaults_version") == APP_VERSION:
        return []
    refreshed = []
    complete = True
    presets_src = os.path.join(src, "presets.json")
    if os.path.isfile(presets_src):
        try:
            with open(presets_src, encoding="utf-8") as f:
                incoming = json.load(f)
            names = {p["name"] for p in incoming["presets"]}
            ids = {p["id"] for p in incoming["presets"] if isinstance(p.get("id"), str)}
            for p in load_presets():
                if p["name"] in names:
                    continue
                row = dict(p)
                if isinstance(row.get("id"), str) and row["id"] in ids:
                    base_id = _preset_id(row["name"])
                    cand, idx = base_id, 2
                    while cand in ids:
                        cand = f"{base_id}_{idx}"
                        idx += 1
                    row["id"] = cand
                if isinstance(row.get("id"), str):
                    ids.add(row["id"])
                incoming["presets"].append(row)
            validate_presets(incoming)
            if os.path.isfile(PRESETS_JSON):
                shutil.copy2(PRESETS_JSON, PRESETS_JSON + ".backup")
            _atomic_write(PRESETS_JSON, json.dumps(incoming, ensure_ascii=False,
                                                  indent=2).encode("utf-8"))
            refreshed.append(PRESETS_JSON)
        except Exception:
            complete = False
    for rel in REFRESH_DEFAULT_FILES:
        sp, dp = os.path.join(src, rel), os.path.join(BASE, rel)
        if not os.path.isfile(sp):
            continue
        try:
            if (not os.path.isfile(dp)) or _sha256(sp) != _sha256(dp):
                os.makedirs(os.path.dirname(dp), exist_ok=True)
                shutil.copy2(sp, dp)
                refreshed.append(dp)
        except Exception:
            complete = False
    if complete:
        update_config({"defaults_version": APP_VERSION})
    return refreshed


# --------------------------------------------------------------------------- #
#  Скрытый запуск команд
# --------------------------------------------------------------------------- #
# Консольные утилиты Windows (sc, net, netsh, tasklist…) пишут в OEM-кодировке
# (cp866 на русской системе) — декодируем ею, иначе их русский вывод в журнале
# превращается в кракозябры. На не-Windows кодека "oem" нет — берём utf-8.
try:
    codecs.lookup("oem")
    CONSOLE_ENCODING = "oem"
except LookupError:
    CONSOLE_ENCODING = "utf-8"


def _startupinfo():
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return si


def run_hidden(cmd, shell=False, timeout=30):
    return subprocess.run(
        cmd, shell=shell, capture_output=True, text=True,
        startupinfo=_startupinfo(), creationflags=CREATE_NO_WINDOW,
        timeout=timeout, encoding=CONSOLE_ENCODING, errors="replace",
    )


def is_admin():
    return _core_windows.is_admin()


def relaunch_as_admin():
    return _core_windows.relaunch_as_admin(BASE, ctypes_mod=ctypes, sys_mod=sys)


# --------------------------------------------------------------------------- #
#  Разбор стратегий (.bat -> аргументы) и пресеты как данные
# --------------------------------------------------------------------------- #
def natural_key(name):
    return [int(t) if t.isdigit() else t.lower()
            for t in re.split(r"(\d+)", name)]


def list_strategies():
    """Список .bat-стратегий (для импорта/конвертации в presets.json)."""
    result = []
    try:
        names = os.listdir(BASE)
    except Exception:
        return result
    for name in names:
        if not name.lower().endswith(".bat"):
            continue
        if name.lower().startswith("service"):
            continue
        try:
            with open(os.path.join(BASE, name), encoding="utf-8", errors="replace") as f:
                if not re.search(r'winws2?\.exe', f.read(), re.I):
                    continue
        except Exception:
            continue
        result.append(name)
    result.sort(key=natural_key)
    return result


def extract_winws_argstring(bat_path):
    with open(bat_path, encoding="utf-8", errors="replace") as f:
        raw = f.read().splitlines()
    start_i = None
    for i, ln in enumerate(raw):
        if re.search(r'winws2?\.exe', ln, re.I):
            start_i = i
            break
    if start_i is None:
        return None
    parts = []
    i = start_i
    while i < len(raw):
        ln = raw[i].rstrip()
        if not ln:
            i += 1
            continue
        cont = ln.endswith("^")
        if cont:
            ln = ln[:-1]
        parts.append(ln)
        if not cont:
            break
        i += 1
    full = " ".join(parts)
    after = full[re.search(r'winws2?\.exe', full, re.I).end():].lstrip()
    if after.startswith('"'):
        after = after[1:]
    return after.strip()


GAME_DEFAULT_RANGE = "1024-65535"
YOUTUBE_WS = {
    "disabled": "",
    "ws-disorder": "--lua-desync=multidisorder:pos=1,midsld-1:ip_id=zero",
    "ws-disorder2": "--lua-desync=multidisorder:pos=1,sld+2,midsld+2,endhost-3:ip_id=zero",
    "ws-fake": "--lua-desync=fake:blob=gz:tcp_seq=-10000:tcp_ack=-66000:ip_id=zero:repeats=5 --lua-desync=multidisorder:pos=1,midsld:ip_id=zero",
}


def game_filter_values(mode, tcp_range=GAME_DEFAULT_RANGE, udp_range=GAME_DEFAULT_RANGE):
    return {
        "off": ("12", "12"),
        "all": (tcp_range, udp_range),
        "tcp": (tcp_range, "12"),
        "udp": ("12", udp_range),
    }.get(mode, ("12", "12"))


def substitute(argstr, gf_tcp, gf_udp):
    s = argstr
    if "%YoutubeWS" in s:
        mode = load_config().get("youtube_ws", "ws-disorder")
        actions = YOUTUBE_WS.get(mode, YOUTUBE_WS["ws-disorder"])
        opts = ('--wf-tcp-empty=1 --ipcache-hostname=1 --lua-init=@"%LUA%wssize-compensate.lua" '
                '--lua-init=@"%LUA%wssize-retry.lua"')
        if mode == "ws-fake":
            opts += " --blob=gz:0x00000000"
        profile = ("--name=GooglevideoWS --filter-tcp=443 --hostlist-domains=googlevideo.com,ytimg.com "
                   "--payload=all --in-range=-s1 --lua-desync=wssize_first_retry --lua-desync=wssize_compensate "
                   "--in-range=x --lua-desync=wssize:wsize=1:scale=1 --payload=tls_client_hello " + actions + " --new")
        s = s.replace("%YoutubeWSOptions%", opts if actions else "").replace("%YoutubeWSProfile%", profile if actions else "")
    s = s.replace("%LUA%", os.path.join(BASE, "lua") + os.sep)
    s = s.replace("%BIN%", BIN).replace("%LISTS%", LISTS)
    s = s.replace("%GameFilterTCP%", gf_tcp).replace("%GameFilterUDP%", gf_udp)
    s = s.replace("%GameFilter%", gf_tcp)
    return s


def tokenize(s):
    tokens, cur, in_q = [], "", False
    for ch in s:
        if ch == '"':
            in_q = not in_q
        elif ch.isspace() and not in_q:
            if cur:
                tokens.append(cur)
                cur = ""
        else:
            cur += ch
    if cur:
        tokens.append(cur)
    return tokens


def build_args_str(argstr, mode, ranges=None):
    """Из строки аргументов с плейсхолдерами -> список аргументов winws.exe.
    ranges — (tcp, udp) диапазоны игрового фильтра; None — из настроек."""
    if not argstr:
        return None
    gf_tcp, gf_udp = game_filter_values(mode, *(ranges or get_game_ranges()))
    args = tokenize(substitute(argstr, gf_tcp, gf_udp))
    blocks = [[]]
    for arg in args:
        if arg == "--new":
            blocks.append([])
        else:
            blocks[-1].append(arg)
    exclude = "--hostlist-exclude=" + os.path.join(LISTS, "list-exclude-user.txt")
    for block in blocks:
        if any(x.startswith(("--hostlist=", "--hostlist-auto=")) for x in block):
            if exclude not in block and "--import=h" not in block:
                block.append(exclude)
    return [arg for i, block in enumerate(blocks) for arg in ((["--new"] if i else []) + block)]


def build_args(bat_path, mode):
    """Совместимость: список аргументов из .bat-файла."""
    return build_args_str(extract_winws_argstring(bat_path), mode)


def strategy_signature(argstr):
    """Набор признаков стратегии (тип десинка и т.п.) для оценки «похожести».
    Похожие по сигнатуре стратегии чаще работают/ломаются вместе при смене DPI."""
    s = (argstr or "").lower()
    feats = set()
    for m in re.findall(r"--(?:dpi|lua)-desync=([a-z0-9_,]+)", s):
        for part in m.split(","):
            if part:
                feats.add("d:" + part)
    for m in re.findall(r"--dpi-desync-fooling=([a-z0-9,]+)", s):
        feats.add("f:" + m)
    if "--dpi-desync-split-seqovl" in s:
        feats.add("seqovl")
    if "--dpi-desync-fake-quic" in s or "quic" in s:
        feats.add("quic")
    if "--ip-id=" in s:
        feats.add("ipid")
    return feats


def preset_tags(preset):
    """Короткие метки стратегии для выбора в GUI, без разбора BAT-файлов."""
    name = str((preset or {}).get("name", ""))
    args = str((preset or {}).get("args", "")).lower()
    tags = []
    if "--filter-tcp" in args:
        tags.append("TCP")
    if "--filter-udp" in args:
        tags.append("UDP")
    if "quic" in args:
        tags.append("QUIC")
    if "--dpi-desync" in args or "--lua-desync" in args:
        tags.append("desync")
    if "(exp)" in name.lower():
        tags.append("экспериментальный")
    return tags or ["универсальный"]


def prioritize_presets(presets, last_name=None, pool=None):
    """Упорядочить пресеты для авто-поиска по приоритету: последний рабочий →
    запасной пул (recovery_pool) → похожие по сигнатуре десинка → остальные.
    Стабильная сортировка сохраняет исходный порядок при равных рангах."""
    pool = list(pool or [])
    by_name = {p["name"]: p for p in presets}
    last = by_name.get(last_name)
    last_sig = strategy_signature(last["args"]) if last else set()

    def rank(p):
        name = p["name"]
        if last_name and name == last_name:
            return (0, 0)
        if name in pool:
            return (1, pool.index(name))
        overlap = len(strategy_signature(p["args"]) & last_sig) if last_sig else 0
        return (2, -overlap)

    return sorted(presets, key=rank)


def select_candidates(phase1, full_score, max_cand=6):
    """Отобрать кандидатов фазы 2 из результатов быстрого отсева фазы 1.

    phase1 — список кортежей (name, score, avg_lat); score — сколько целей
    пробилось в быстрой проверке, avg_lat — средняя задержка (или None).
    Приоритет: сперва пресеты с ПОЛНЫМ score (по возрастанию задержки), а если
    полностью рабочих нет — частично рабочие (по убыванию score, затем задержке).
    Возвращает список имён (не более max_cand). Логика вынесена из GUI-потока
    сюда, чтобы её можно было проверить тестами."""
    def lat(x):
        # ВАЖНО: отличать None (нет данных -> в конец) от 0.0 (мгновенно).
        # Прежний `x[2] or 9e9` ошибочно считал 0.0 за «нет данных».
        return 9e9 if x[2] is None else x[2]

    scored = list(phase1)
    scored.sort(key=lambda x: (-x[1], lat(x)))
    return [p[0] for p in scored[:max_cand]]


def result_is_better(new, cur):
    """Сравнить два результата точной проверки: (name, total, avg_lat) или None.
    Лучше — большее покрытие (total); при равном — меньшая задержка.
    -> True, если new строго лучше cur (или cur ещё нет)."""
    if new is None or new[1] <= 0:
        return False
    if cur is None:
        return True
    new_lat = 1e9 if new[2] is None else new[2]   # None != 0.0 (см. select_candidates)
    cur_lat = 1e9 if cur[2] is None else cur[2]
    return (new[1], -new_lat) > (cur[1], -cur_lat)


def _preset_id(name):
    return re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_") or "preset"


def _presets_from_bats():
    """Собрать список пресетов из .bat-стратегий (общий код для генерации
    presets.json и фолбэка load_presets, когда файла ещё нет)."""
    presets = []
    for fname in list_strategies():
        argstr = extract_winws_argstring(os.path.join(BASE, fname))
        if not argstr:
            continue
        base = os.path.splitext(fname)[0]
        presets.append({
            "id": _preset_id(base), "name": base, "source_bat": fname,
            "description": "",
            "label": "recommended" if fname == "general.bat" else None,
            "engine": "winws2" if "--lua-init" in argstr else "winws1", "args": argstr,
        })
    presets.sort(key=lambda p: (p["name"] != "general", natural_key(p["name"])))
    return presets


def generate_presets_json(force=False):
    """Сконвертировать .bat-стратегии в декларативный presets.json (однократно)."""
    if os.path.exists(PRESETS_JSON) and not force:
        return False
    try:
        with open(PRESETS_JSON, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "presets": _presets_from_bats()}, f,
                      ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def load_presets():
    """Список пресетов: из presets.json, иначе — построить из .bat в памяти."""
    try:
        with open(PRESETS_JSON, encoding="utf-8") as f:
            presets = validate_presets(json.load(f))
        if presets:
            return presets
    except Exception:
        pass
    return _presets_from_bats()


# --------------------------------------------------------------------------- #
#  Настройки
# --------------------------------------------------------------------------- #
def normalize_port_ranges(raw):
    """Проверить список портов/диапазонов игрового фильтра, как service.bat:
    «1024-1934,1936-65535». Пробелы убираются. -> строка или None."""
    s = (raw or "").replace(" ", "")
    if not s:
        return None
    for item in s.split(","):
        m = re.fullmatch(r"([1-9][0-9]{0,4})(?:-([1-9][0-9]{0,4}))?", item)
        if not m:
            return None
        start, end = int(m.group(1)), int(m.group(2) or m.group(1))
        if end > 65535 or start > end:
            return None
    return s


def _read_game_filter():
    """Разобрать utils/game_filter.enabled -> (mode, tcp_range, udp_range).
    Понимает старый формат (одно слово all/tcp/udp) и формат service.bat
    1.10.3+ (строки mode=..., tcp=<порты>, udp=<порты>)."""
    mode, tcp, udp = "off", GAME_DEFAULT_RANGE, GAME_DEFAULT_RANGE
    if not os.path.exists(GAME_FLAG):
        return mode, tcp, udp
    try:
        with open(GAME_FLAG, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except Exception:
        return mode, tcp, udp
    for line in lines:
        key, _, value = line.strip().partition("=")
        key, value = key.strip().lower(), value.strip()
        if key == "mode":
            mode = value.lower()
        elif key == "all":
            mode = "all"
        elif key in ("tcp", "udp"):
            if not value:
                mode = key
            elif normalize_port_ranges(value):
                if key == "tcp":
                    tcp = normalize_port_ranges(value)
                else:
                    udp = normalize_port_ranges(value)
    if mode not in ("all", "tcp", "udp"):
        mode = "off"
    return mode, tcp, udp


def get_game_mode():
    return _read_game_filter()[0]


def get_game_ranges():
    """Диапазоны портов игрового фильтра -> (tcp, udp)."""
    return _read_game_filter()[1:]


def set_game_mode(mode, tcp_range=None, udp_range=None):
    """Сохранить режим и (опционально) диапазоны портов в формате service.bat,
    чтобы файл одинаково понимали GUI и батники upstream."""
    _, cur_tcp, cur_udp = _read_game_filter()
    tcp = normalize_port_ranges(tcp_range) if tcp_range is not None else cur_tcp
    udp = normalize_port_ranges(udp_range) if udp_range is not None else cur_udp
    if tcp is None or udp is None:
        raise ValueError("Неверные порты: нужны числа или диапазоны 1-65535 через запятую")
    os.makedirs(UTILS, exist_ok=True)
    if mode not in ("all", "tcp", "udp"):
        if tcp == GAME_DEFAULT_RANGE and udp == GAME_DEFAULT_RANGE:
            if os.path.exists(GAME_FLAG):
                os.remove(GAME_FLAG)
            return
        mode = "disabled"
    with open(GAME_FLAG, "w", encoding="utf-8") as f:
        f.write(f"mode={mode}\ntcp={tcp}\nudp={udp}\n")


def get_update_enabled():
    return os.path.exists(UPDATE_FLAG)


def set_update_enabled(enabled):
    os.makedirs(UTILS, exist_ok=True)
    if enabled:
        with open(UPDATE_FLAG, "w", encoding="utf-8") as f:
            f.write("ENABLED")
    elif os.path.exists(UPDATE_FLAG):
        os.remove(UPDATE_FLAG)


def get_ipset_mode():
    """Текущий режим IPSet-фильтра (совместимо с Flowseal service.bat):
    'loaded' | 'none' | 'any'."""
    try:
        with open(IPSET_FILE, encoding="utf-8", errors="replace") as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    except FileNotFoundError:
        return "none"
    if not lines:
        return "any"
    if len(lines) == 1 and lines[0] == "203.0.113.113/32":
        return "none"
    return "loaded"


def get_ipset_status():
    try:
        with open(IPSET_FILE, encoding="utf-8", errors="replace") as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
    except FileNotFoundError:
        return "нет файла"
    if not lines:
        return "any (все IP)"
    if len(lines) == 1 and lines[0].strip() == "203.0.113.113/32":
        return "none (выкл.)"
    return f"loaded ({len(lines)} строк)"


def set_ipset_mode(mode):
    """Переключить режим IPSet-фильтра: 'loaded', 'none' или 'any'.
    При переходе из 'loaded' сохраняет ipset-all.txt.backup. -> (ok, msg)."""
    if mode not in ("loaded", "none", "any"):
        raise ValueError(f"Неизвестный режим IPSet: {mode}")
    cur = get_ipset_mode()
    backup = IPSET_FILE + ".backup"
    os.makedirs(LISTS, exist_ok=True)
    if mode == cur and os.path.exists(IPSET_FILE):
        return True, f"IPSet уже в режиме {mode}."
    if cur == "loaded" and os.path.isfile(IPSET_FILE):
        shutil.copy2(IPSET_FILE, backup)
    if mode == "none":
        _atomic_write(IPSET_FILE, b"203.0.113.113/32\n")
        return True, "IPSet-фильтр: выключен (none). Перезапустите обход, чтобы применить."
    if mode == "any":
        _atomic_write(IPSET_FILE, b"")
        return True, "IPSet-фильтр: все IP (any). Перезапустите обход, чтобы применить."
    # mode == "loaded"
    if os.path.isfile(backup):
        with open(backup, "rb") as f:
            raw = f.read()
        lines = [ln.strip() for ln in raw.decode("utf-8", errors="replace").splitlines() if ln.strip()]
        if lines and not (len(lines) == 1 and lines[0] == "203.0.113.113/32"):
            _atomic_write(IPSET_FILE, raw)
            return True, f"IPSet-фильтр: список восстановлен ({len(lines)} строк). Перезапустите обход."
    return False, "Нет резервной копии списка IPSet — нажмите «Обновить»."


def list_active_fake_candidates():
    """Список доступных .bin-фейков в bin/ (кроме ACTIVE_*.bin)."""
    if not os.path.isdir(BIN):
        return []
    return sorted(
        name for name in os.listdir(BIN)
        if name.lower().endswith(".bin") and not name.upper().startswith("ACTIVE_")
        and os.path.isfile(os.path.join(BIN, name))
    )


def get_active_fakes():
    """Определить, какие .bin-фейки сейчас активны для Discord UDP и GameFilter UDP."""
    candidates = list_active_fake_candidates()
    by_hash = {}
    for name in candidates:
        try:
            by_hash.setdefault(_sha256(os.path.join(BIN, name)), name)
        except Exception:
            pass
    out = {}
    for kind, target in ACTIVE_FAKE_TARGETS.items():
        path = os.path.join(BIN, target)
        if not os.path.isfile(path):
            out[kind] = ""
            continue
        try:
            out[kind] = by_hash.get(_sha256(path), "(свой файл)")
        except Exception:
            out[kind] = ""
    return out


def replace_active_fake(kind, filename):
    """Заменить ACTIVE_DISCORD_UDP.bin или ACTIVE_GAME_UDP.bin выбранным фейком из bin/."""
    if kind not in ACTIVE_FAKE_TARGETS:
        raise ValueError(f"Неизвестный тип фейка: {kind}")
    if (not isinstance(filename, str) or os.path.basename(filename) != filename
            or not filename.lower().endswith(".bin") or filename.upper().startswith("ACTIVE_")):
        raise ValueError("Недопустимое имя файла фейка")
    src = os.path.join(BIN, filename)
    if not os.path.isfile(src):
        raise FileNotFoundError(f"Файл фейка не найден: {filename}")
    dst = os.path.join(BIN, ACTIVE_FAKE_TARGETS[kind])
    with open(src, "rb") as f:
        data = f.read()
    _atomic_write(dst, data)
    custom = dict(load_config().get("custom_fakes") or {})
    custom[kind] = filename
    update_config({"custom_fakes": custom})
    return True, f"Фейк {kind.upper()} заменён на {filename}. Перезапустите обход, чтобы применить."


def ipset_enabled():
    """IPSet-фильтр в рабочем состоянии (не заглушка 'none (выкл.)').
    Используется, чтобы плановое автообновление не включало то, что выключено."""
    return not get_ipset_status().startswith("none")


_config_store = _core_config.ConfigStore()
_cfg_write_lock = _config_store.lock


def _retry_locked(action, attempts=20, delay=0.05):
    """Повторить файловую операцию, пока файл кратко занят (Windows: AV/индексатор)."""
    return _core_config.retry_locked(action, attempts=attempts, delay=delay, sleep_fn=time.sleep)


def load_config():
    return _config_store.load(CONFIG_FILE, retry_fn=_retry_locked, replace_fn=os.replace)


def _atomic_write(path, data):
    """Сначала записать новый файл целиком, затем заменить старый."""
    return _core_config.atomic_write(path, data, replace_fn=os.replace, retry_fn=_retry_locked)


def save_config(cfg):
    """Полная замена при импорте. Для изменения отдельных полей — update_config."""
    _config_store.save(CONFIG_FILE, cfg, write_fn=_atomic_write)


def update_config(changes, remove=()):
    """Менять только указанные поля, сохраняя изменения других потоков."""
    return _config_store.update(CONFIG_FILE, changes, remove, load_fn=load_config, save_fn=save_config)


def export_settings(path):
    """Сохранить конфиг и пресеты в один файл (бэкап/перенос)."""
    data = {"app": "ZapretGUI", "version": APP_VERSION, "config": load_config()}
    try:
        with open(PRESETS_JSON, encoding="utf-8") as f:
            data["presets"] = json.load(f)
    except Exception:
        pass
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return True


def validate_presets(data):
    if not isinstance(data, dict) or data.get("version", 1) != 1:
        raise ValueError("Неподдерживаемый формат пресетов")
    presets = data.get("presets")
    if not isinstance(presets, list) or not presets:
        raise ValueError("Пустой или неверный список пресетов")
    names, ids = set(), set()
    for p in presets:
        if not isinstance(p, dict) or any(not isinstance(p.get(k), str) or not p[k].strip()
                                         for k in ("name", "args")):
            raise ValueError("Пресету необходимы имя и строка аргументов")
        if p["name"] in names:
            raise ValueError("Повторяющееся имя пресета")
        names.add(p["name"])
        if "id" in p:
            if not isinstance(p["id"], str) or not p["id"] or p["id"] in ids:
                raise ValueError("Неверный или повторяющийся id пресета")
            ids.add(p["id"])
    return presets


def _write_transaction(files):
    """Rollback a failed multi-file replacement; retain backups if rollback fails."""
    _core_config.write_transaction(files, write_fn=_atomic_write)
    if CONFIG_FILE in files:
        _config_store.invalidate()


def _validate_config(cfg):
    if not isinstance(cfg, dict):
        raise ValueError("Настройки должны быть объектом")
    current = load_config()
    for key, value in cfg.items():
        expected = current.get(key)
        if expected is not None and type(value) is not type(expected):
            raise ValueError(f"Неверный тип настройки: {key}")
    for key in ("strategy", "appearance", "ui_mode", "tg_secret", "doh_provider", "youtube_ws"):
        if key in cfg and not isinstance(cfg[key], str):
            raise ValueError(f"Неверный тип настройки: {key}")
    for key in ("auto_fast", "auto_recovery", "auto_research_on_fail", "autostart_bypass",
                "first_run_done", "minimize_to_tray", "notifications", "svc_stopped_for_search",
                "doh_enabled", "doh_pending", "lists_auto_update", "tg_cfproxy", "tg_h2_media",
                "autostart_proxy"):
        if key in cfg and type(cfg[key]) is not bool:
            raise ValueError(f"Настройка {key} должна быть логической")
    for key in ("tg_cfproxy_domains", "tg_cfproxy_workers", "tg_dc_ip"):
        if key in cfg and (not isinstance(cfg[key], list) or not all(isinstance(x, str) for x in cfg[key])):
            raise ValueError(f"Настройка {key} должна быть списком строк")
    if "custom_fakes" in cfg and (
            not isinstance(cfg["custom_fakes"], dict)
            or any(k not in ACTIVE_FAKE_TARGETS or not isinstance(v, str)
                   for k, v in cfg["custom_fakes"].items())):
        raise ValueError("Неверный формат custom_fakes")
    for key in ("accent_name", "last_working_strategy", "defaults_version", "resume_after_update"):
        if key in cfg and not isinstance(cfg[key], str):
            raise ValueError(f"Неверный тип настройки: {key}")
    for key, choices in (("youtube_ws", YOUTUBE_WS), ("appearance", ("light", "dark", "system")),
                         ("ui_mode", ("simple", "advanced"))):
        if key in cfg and cfg[key] not in choices:
            raise ValueError(f"Неизвестное значение настройки: {key}")
    if "tg_port" in cfg and (type(cfg["tg_port"]) is not int or not 1 <= cfg["tg_port"] <= 65535):
        raise ValueError("Недопустимый порт Telegram")
    if "recovery_services" in cfg and (not isinstance(cfg["recovery_services"], list)
            or not cfg["recovery_services"] or any(s not in AUTO_TARGETS for s in cfg["recovery_services"])):
        raise ValueError("Неверные сервисы восстановления")
    if "recovery_pool" in cfg and (not isinstance(cfg["recovery_pool"], list)
                                   or not all(isinstance(x, str) for x in cfg["recovery_pool"])):
        raise ValueError("Неверный пул восстановления")


def import_settings(path):
    """Восстановить конфиг и пресеты из файла. Возвращает (ok, сообщение)."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        return False, "неверный формат файла"
    try:
        with _cfg_write_lock:
            files = {}
            if "config" in data:
                _validate_config(data["config"])
                files[CONFIG_FILE] = json.dumps(data["config"], ensure_ascii=False, indent=2).encode("utf-8")
            if "presets" in data:
                rows = validate_presets(data["presets"])
                # Imported v2 arguments can contain executable Lua. Accept the
                # bundled strategies, including a user's renamed copy of one.
                with open(os.path.join(_meipass() or os.path.dirname(__file__), "upstream-versions.json"), encoding="utf-8") as src:
                    trusted = set(json.load(src)["zapret"]["preset_sha256"])
                for row in rows:
                    raw = row["args"]
                    if engine_for_args(build_args_str(raw, "off")) == WINWS and hashlib.sha256(raw.encode()).hexdigest() not in trusted:
                        raise ValueError("Импорт zapret2 поддерживает только стратегии из поставки приложения")
                files[PRESETS_JSON] = json.dumps(data["presets"], ensure_ascii=False, indent=2).encode("utf-8")
            if not files:
                return False, "в файле нет настроек/пресетов"
            _write_transaction(files)
        return True, "настройки импортированы"
    except (ValueError, OSError, RuntimeError) as exc:
        return False, str(exc)


# --------------------------------------------------------------------------- #
#  Процесс / служба
# --------------------------------------------------------------------------- #
def running_engines():
    result = run_hidden(["tasklist", "/FI", "IMAGENAME eq winws*", "/FO", "CSV", "/NH"])
    if result.returncode:
        raise OSError("Windows не предоставила список процессов")
    return sorted(set(re.findall(r'^"(winws2?\.exe)",', result.stdout.lower(), re.M)))


def winws_running():
    return bool(running_engines())


def service_installed():
    try:
        return run_hidden(["sc", "query", SERVICE_NAME]).returncode == 0
    except Exception:
        return False


def service_running():
    try:
        return "RUNNING" in run_hidden(["sc", "query", SERVICE_NAME]).stdout.upper()
    except Exception:
        return False


def set_service_running(running):
    if service_running() == running:
        return
    result = run_hidden(["net", "start" if running else "stop", SERVICE_NAME])
    for _ in range(20):
        if service_running() == running:
            return
        time.sleep(0.25)
    raise RuntimeError((result.stderr or result.stdout or "Состояние службы не изменилось").strip())


def recovery_context(presets, services):
    mode = get_game_mode()
    files = {name: _sha256(os.path.join(LISTS, name)) for name in sorted(os.listdir(LISTS))
             if name.endswith(".txt")}
    return {"version": 1, "services": sorted(services), "mode": mode,
            "arguments": {p["name"]: hashlib.sha256(json.dumps(build_args_str(p["args"], mode)).encode()).hexdigest()
                          for p in presets}, "lists": files, "engine": _sha256(WINWS),
            "network": network_identity(), "checked_at": int(time.time())}


def tcp_timestamps_enabled():
    """Включены ли TCP timestamps (RFC 1323). Локаленезависимо: метка строки в
    netsh переведена (рус. «Метки времени RFC 1323»), но число «1323» и значение
    enabled/disabled — нет. -> True/False, или None если строку не нашли."""
    try:
        out = run_hidden(["netsh", "interface", "tcp", "show", "global"]).stdout
    except Exception:
        return None
    for ln in out.splitlines():
        low = ln.lower()
        if "1323" in low and ":" in low:
            return "enabled" in low.split(":", 1)[1]
    return None


def enable_tcp_timestamps():
    try:
        if tcp_timestamps_enabled():
            return
        run_hidden(["netsh", "interface", "tcp", "set", "global", "timestamps=enabled"])
    except Exception:
        pass


def remove_windivert():
    """Аварийный сброс драйвера после явной команды из диагностики.

    Обычная остановка Zapret сюда не должна попадать: WinDivert может
    использовать другая программа пользователя.
    """
    run_hidden(["net", "stop", "WinDivert"])
    run_hidden(["sc", "delete", "WinDivert"])
    run_hidden(["net", "stop", "WinDivert14"])
    run_hidden(["sc", "delete", "WinDivert14"])


def stop_all_winws():
    """Принудительно остановить все процессы winws.exe на компьютере.

    Это аварийная операция для диагностики: в отличие от ``stop_process`` она
    не ограничивается дочерним процессом текущего GUI. После taskkill ожидаем
    исчезновения процесса из списка, чтобы не сообщать об успехе раньше времени.
    """
    if not winws_running():
        return "Процессы winws.exe и winws2.exe не найдены."
    result = run_hidden(["taskkill", "/IM", "winws.exe", "/IM", "winws2.exe", "/F"])
    for _ in range(20):
        if not winws_running():
            return "Все процессы winws.exe и winws2.exe остановлены."
        time.sleep(0.25)
    detail = (result.stderr or result.stdout or "Процессы winws.exe продолжают работать.").strip()
    raise RuntimeError(detail)


def kill_winws_only():
    """Совместимое имя аварийной остановки всех процессов winws.exe."""
    return stop_all_winws()


def engine_for_args(args):
    # Older custom presets use the first-generation filter and desync syntax.
    return WINWS if any(a.startswith(("--wf-tcp-out=", "--wf-udp-out=", "--lua-")) for a in args) else LEGACY_WINWS


def start_winws_silent(args):
    return subprocess.Popen(
        [engine_for_args(args)] + args, cwd=BIN,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        startupinfo=_startupinfo(), creationflags=CREATE_NO_WINDOW,
    )


def start_winws_logged(args):
    return subprocess.Popen(
        [engine_for_args(args)] + args, cwd=BIN,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
        startupinfo=_startupinfo(), creationflags=CREATE_NO_WINDOW, bufsize=1,
    )


def stop_process(proc, timeout=5):
    """Остановить только процесс, запущенный этим экземпляром приложения."""
    if proc is None or proc.poll() is not None:
        return False
    try:
        proc.terminate()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=timeout)
    except OSError as exc:
        if proc.poll() is not None:
            return False
        raise RuntimeError(f"Не удалось остановить процесс: {exc}") from exc
    return True


def install_service(display_name, argstr, mode, cancelled=lambda: False):
    """Создать службу автозапуска из строки аргументов. -> (ok, log)."""
    args = build_args_str(argstr, mode)
    if not args:
        return False, "Не удалось разобрать аргументы пресета."
    logs = []
    if cancelled():
        return False, "Установка отменена"
    was_installed = service_installed()
    was_running = False
    if was_installed:
        was_running = service_running()
        try:
            set_service_running(False)
        except RuntimeError as exc:
            return False, str(exc)

    def _restore_if_stopped():
        if was_running:
            try:
                set_service_running(True)
            except Exception:
                pass

    enable_tcp_timestamps()

    binpath = subprocess.list2cmdline([engine_for_args(args)] + args)
    if cancelled():
        _restore_if_stopped()
        return False, "Установка отменена"
    res = run_hidden(["sc", "config" if was_installed else "create", SERVICE_NAME, "binPath=", binpath,
                      "DisplayName=", "zapret", "start=", "auto"])
    logs.append((res.stdout or res.stderr).strip())
    if res.returncode:
        _restore_if_stopped()
        return False, "\n".join(logs)
    run_hidden(["sc", "description", SERVICE_NAME, "Zapret DPI bypass software"])
    if cancelled():
        _restore_if_stopped()
        return False, "Установка отменена"
    try:
        set_service_running(True)
    except RuntimeError as exc:
        return False, "\n".join([*logs, str(exc)])
    if cancelled():
        return False, "Установка отменена"

    run_hidden(["reg", "add", r"HKLM\System\CurrentControlSet\Services\zapret",
                "/v", "zapret-discord-youtube", "/t", "REG_SZ", "/d", display_name, "/f"])
    return True, "\n".join(x for x in logs if x)


def remove_service():
    set_service_running(False)
    result = run_hidden(["sc", "delete", SERVICE_NAME])
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout or "Не удалось удалить службу")


def update_ipset():
    try:
        req = urllib.request.Request(IPSET_URL, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(16 * 1024 * 1024 + 1)
        if len(data) > 16 * 1024 * 1024:
            raise ValueError("получен слишком большой IPSet (>16 МБ)")
        entries = [x.strip() for x in data.decode("utf-8-sig").splitlines()
                   if x.strip() and not x.lstrip().startswith("#")]
        if not entries:
            raise ValueError("получен пустой IPSet")
        for entry in entries:
            ipaddress.ip_network(entry, strict=False)
        if os.path.exists(IPSET_FILE) and get_ipset_mode() == "loaded":
            shutil.copy2(IPSET_FILE, IPSET_FILE + ".backup")
        _atomic_write(IPSET_FILE, data)
        n = len(entries)
        return True, f"IPSet обновлён: {n} строк."
    except Exception as e:
        return False, f"Ошибка обновления IPSet: {e}"


# --------------------------------------------------------------------------- #
#  Свои домены для обхода (list-general-user.txt) и автообновление списков
# --------------------------------------------------------------------------- #
def normalize_domain(raw):
    """Привести введённую строку к голому домену: убрать схему, путь, порт,
    www., привести к нижнему регистру. Вернёт '' если это не похоже на домен."""
    s = (raw or "").strip().lower()
    if not s or s[0] in "#;":
        return ""
    if "://" in s:
        s = s.split("://", 1)[1]
    s = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    s = s.split("@")[-1].split(":", 1)[0].strip().strip(".")
    if s.startswith("www."):
        s = s[4:]
    if not s or "." not in s or " " in s:
        return ""
    try:
        s = s.encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    if len(s) > 253 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                           for label in s.split(".")):
        return ""
    return s


def read_user_domains():
    """Список доменов из list-general-user.txt (без комментариев/пустых строк)."""
    try:
        with open(USER_LIST_FILE, encoding="utf-8", errors="replace") as f:
            raw = f.read().splitlines()
    except FileNotFoundError:
        return []
    except Exception:
        return []
    out = []
    for ln in raw:
        d = ln.strip()
        if d and not d.startswith("#"):
            out.append(d)
    return out


def write_user_domains(domains):
    """Нормализовать, убрать дубли и записать пользовательские домены.
    Возвращает итоговый отсортированный список того, что записано."""
    seen, clean = set(), []
    for d in domains:
        nd = normalize_domain(d)
        if nd and nd not in seen:
            seen.add(nd)
            clean.append(nd)
    clean.sort()
    os.makedirs(LISTS, exist_ok=True)
    _atomic_write(USER_LIST_FILE, (("\n".join(clean) + "\n") if clean else "").encode("utf-8"))
    return clean


def update_lists():
    """Скачать свежие дефолтные списки доменов из upstream (Flowseal).
    Пользовательские *-user.txt и ipset не трогаются. -> (ok_any, сообщение)."""
    parts, files = [], {}
    for name in LIST_UPDATE_FILES:
        try:
            req = urllib.request.Request(
                LIST_RAW_BASE + name,
                headers={"Cache-Control": "no-cache", "User-Agent": "ZapretGUI"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = r.read(8 * 1024 * 1024 + 1)
            n = validate_hostlist(data)
            files[os.path.join(LISTS, name)] = data
            parts.append(f"{name.replace('list-', '').replace('.txt', '')}: {n}")
        except Exception as e:
            return False, f"Списки не обновлены: {name}: {e}"
    try:
        with _cfg_write_lock:
            cfg = load_config()
            cfg["lists_last_update"] = int(time.time())
            files[CONFIG_FILE] = json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8")
            _write_transaction(files)
        return True, "Списки обновлены — " + "; ".join(parts)
    except Exception as exc:
        return False, f"Ошибка обновления списков: {exc}"


def validate_hostlist(data):
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Слишком большой список")
    lines = [line.strip() for line in data.decode("utf-8-sig").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        raise ValueError("Пустой список")
    for line in lines:
        domain = line.removeprefix("^")
        labels = domain.rstrip(".").split(".")
        if len(labels) < 2 or len(domain) > 253 or any(
                not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9])?", x)
                for x in labels):
            raise ValueError(f"Недопустимая строка списка: {line[:80]}")
    return len(lines)


def lists_last_update_ts():
    try:
        return int(load_config().get("lists_last_update", 0))
    except Exception:
        return 0


def lists_update_due():
    """True, если включено автообновление и прошёл интервал."""
    cfg = load_config()
    if not cfg.get("lists_auto_update"):
        return False
    last = lists_last_update_ts()
    return (time.time() - last) >= LISTS_UPDATE_INTERVAL_DAYS * 86400


def ensure_telegram_bypass_exclude():
    """Добавить диапазоны Telegram в ipset-exclude-user.txt, чтобы winws не
    десинкал соединения встроенного Telegram-прокси. Идемпотентно.
    -> True, если файл был изменён (значит обход стоит перезапустить)."""
    try:
        existing = []
        if os.path.exists(IPSET_EXCLUDE_USER_FILE):
            with open(IPSET_EXCLUDE_USER_FILE, encoding="utf-8", errors="replace") as f:
                existing = [ln.strip() for ln in f if ln.strip()]
        have = set(existing)
        added = [r for r in TELEGRAM_IP_RANGES if r not in have]
        if not added:
            return False
        os.makedirs(LISTS, exist_ok=True)
        _atomic_write(IPSET_EXCLUDE_USER_FILE, ("\n".join(existing + added) + "\n").encode("utf-8"))
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
#  Расширенная диагностика и авто-починка (Фаза 7)
# --------------------------------------------------------------------------- #
def _port_in_use(port):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", int(port)))
        return False
    except OSError:
        return True
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def diagnose():
    """Полная диагностика среды. -> список словарей:
    {title, status: ok|warn|bad, detail, fix: ключ для apply_fix() или None}."""
    items = []

    def add(title, status, detail="", fix=None):
        items.append({"title": title, "status": status, "detail": detail, "fix": fix})

    admin = is_admin()
    add("Права администратора", "ok" if admin else "bad",
        "есть" if admin else "winws не сможет работать — запустите от администратора",
        None if admin else "relaunch_admin")

    svc_names = ["BFE", "WinDivert", *CONFLICTING_SERVICES, *NIC_CONFLICT.keys()]
    scm_states = _core_windows.query_services_win32(svc_names)

    def _svc_exists(name):
        if scm_states is not None and name in scm_states:
            return scm_states[name] != "absent"
        return run_hidden(["sc", "query", name]).returncode == 0

    def _svc_running(name):
        if scm_states is not None and name in scm_states:
            return scm_states[name] == "running"
        return "RUNNING" in run_hidden(["sc", "query", name]).stdout.upper()

    bfe = _svc_running("BFE")
    add("Base Filtering Engine (BFE)", "ok" if bfe else "bad",
        "служба запущена" if bfe else "нужна для WinDivert — запустите службу",
        None if bfe else "start_bfe")

    sys_ok = os.path.exists(os.path.join(BIN, "WinDivert64.sys"))
    dll_ok = os.path.exists(os.path.join(BIN, "WinDivert.dll"))
    add("Файлы WinDivert", "ok" if (sys_ok and dll_ok) else "bad",
        "WinDivert64.sys и WinDivert.dll на месте" if (sys_ok and dll_ok)
        else "в bin\\ не хватает файлов драйвера")

    wd_exists = _svc_exists("WinDivert")
    try:
        engines = running_engines()
    except (OSError, subprocess.SubprocessError):
        engines = None
    if engines == ["winws.exe"]:
        add("Процессы zapret", "warn", "Работает winws.exe первого поколения. Если используете службу "
            "с новым встроенным пресетом, выберите его в «Управлении» и нажмите «Служба zapret → Установить».")
    else:
        add("Процессы zapret", "warn" if engines is None or len(engines) > 1 else "ok",
            "Не удалось прочитать список процессов" if engines is None else
            ", ".join(engines) if engines else "Движок остановлен")
    if engines is None:
        add("Драйвер WinDivert", "warn", "Не удалось определить, используется ли драйвер")
    elif wd_exists and not engines:
        add("Драйвер WinDivert", "warn",
            "Драйвер установлен, процессы zapret не обнаружены. WinDivert может использовать другая программа.")
    else:
        add("Драйвер WinDivert", "ok",
            "Служба драйвера установлена" if wd_exists
            else "не загружен (норма, когда обход выключен)")

    ts = tcp_timestamps_enabled()
    add("TCP timestamps", "ok" if ts else "warn",
        "включены" if ts else ("выключены — нужны некоторым стратегиям"
                               if ts is False else "не удалось определить"),
        None if ts else "enable_ts")

    found_svc = [s for s in CONFLICTING_SERVICES if _svc_exists(s)]
    add("Конфликтующие службы обхода", "ok" if not found_svc else "warn",
        "не найдено" if not found_svc else "найдено: " + ", ".join(found_svc),
        None if not found_svc else "stop_conflicts")

    tl_res = run_hidden(["tasklist", "/FO", "CSV", "/NH"])
    running_names = set(re.findall(r'^"([^"]+)",', tl_res.stdout.lower(), re.M))
    found_proc = sorted(p for p in DPI_CONFLICT_PROCS if p in running_names)
    add("Сторонние DPI-программы", "ok" if not found_proc else "warn",
        "не запущены" if not found_proc else "запущены: " + ", ".join(found_proc),
        None if not found_proc else "stop_conflicts")

    if "adguardsvc.exe" in running_names:
        add("AdGuard (AdguardSvc.exe)", "warn",
            "Запущен сервис AdGuard — известен конфликтами с Discord (Flowseal #417). "
            "Добавьте Discord и winws2.exe в исключения AdGuard.")

    proxy_on, proxy_srv = _core_windows.get_system_proxy()
    if proxy_on:
        add("Системный прокси Windows", "warn",
            f"Включён системный прокси ({proxy_srv or 'без адреса'}) — может мешать обходу, "
            "Discord/YouTube и обновлению списков.")

    if not BASE.isascii():
        add("Путь к папке программы", "warn",
            "Путь содержит кириллицу — winws2 (Cygwin) и служба Windows могут работать нестабильно. "
            "Рекомендуется перенести папку в путь из латиницы (например, C:\\Zapret).")

    if _core_windows.is_onedrive_path(BASE):
        add("Папка OneDrive", "warn",
            "Программа запущена из папки OneDrive — синхронизация блокирует файлы и мешает winws2. "
            "Перенесите папку в локальный каталог (например, C:\\Zapret).")

    try:
        if os.path.isfile(HOSTS_FILE):
            with open(HOSTS_FILE, encoding="utf-8", errors="replace") as hf:
                yt_hosts = any(
                    ("youtube.com" in ln.lower() or "youtu.be" in ln.lower())
                    for ln in hf.read().splitlines()
                    if ln.strip() and not ln.lstrip().startswith("#")
                )
            if yt_hosts:
                add("Файл hosts (YouTube)", "warn",
                    "В системном hosts найдены записи для youtube.com / youtu.be — они могут ломать YouTube.")
    except Exception:
        pass

    nic = [label for svc, label in NIC_CONFLICT.items() if _svc_exists(svc)]
    add("Сетевые оптимизаторы", "ok" if not nic else "warn",
        "не обнаружены" if not nic
        else "обнаружено: " + ", ".join(nic) + " — могут мешать WinDivert")

    port = tg_get_port()
    if tg_proxy_running():
        add(f"Порт Telegram-прокси ({port})", "ok", "занят нашим прокси")
    elif _port_in_use(port):
        add(f"Порт Telegram-прокси ({port})", "warn",
            "занят другим процессом — смените порт в разделе «Telegram»")
    else:
        add(f"Порт Telegram-прокси ({port})", "ok", "свободен")

    d = doh_status()
    add("Шифрованный DNS (DoH)", "ok" if d.get("enabled") else "warn",
        f"включён ({d.get('provider')})" if d.get("enabled")
        else "выключен — можно включить на «Управлении»")

    try:
        hosts = AUTO_TARGETS["discord"] + ["www.youtube.com", "i.ytimg.com"]
        res = check_hosts(hosts, 3.0, attempts=1)
        failed = [h for h in hosts if not res[h][0]]
        add("TLS-соединения Discord и YouTube", "bad" if len(failed) == len(hosts) else "warn" if failed else "ok",
            "Недоступны: " + ", ".join(failed) if failed
            else "Сайт, шлюз и CDN Discord, а также YouTube и превью (ytimg) доступны")
    except Exception as exc:
        add("TLS-соединения Discord и YouTube", "warn", f"Ошибка проверки: {exc}")

    return items


def stop_conflicts():
    """Остановить конфликтующие службы и процессы сторонних обходов."""
    stopped = []
    for s in CONFLICTING_SERVICES:
        if run_hidden(["sc", "query", s]).returncode == 0:
            run_hidden(["net", "stop", s])
            run_hidden(["sc", "stop", s])
            stopped.append(s)
    for p in DPI_CONFLICT_PROCS:
        if run_hidden(["taskkill", "/IM", p, "/F"]).returncode == 0:
            stopped.append(p)
    return ("Остановлено: " + ", ".join(sorted(set(stopped)))) if stopped \
        else "Конфликтующих служб и процессов не найдено."


def apply_fix(key):
    """Выполнить авто-починку и ПРОВЕРИТЬ результат. Возвращает честное
    сообщение об успехе либо о реальной причине неудачи (обычно нет прав)."""
    if not is_admin():
        return "Нужны права администратора — перезапустите приложение от админа."

    if key == "start_bfe":
        run_hidden(["sc", "config", "BFE", "start=", "auto"])
        run_hidden(["net", "start", "BFE"])
        ok = "RUNNING" in run_hidden(["sc", "query", "BFE"]).stdout.upper()
        return "BFE запущена." if ok else "Не удалось запустить BFE."

    if key == "reset_windivert":
        if winws_running():
            return "Драйвер занят — сначала остановите обход, затем сбросьте."
        remove_windivert()
        still = run_hidden(["sc", "query", "WinDivert"]).returncode == 0
        return "Драйвер WinDivert сброшен." if not still \
            else "Не удалось удалить службу WinDivert."

    if key == "enable_ts":
        before = tcp_timestamps_enabled()
        if before:
            return "TCP timestamps уже включены."
        run_hidden(["netsh", "interface", "tcp", "set", "global", "timestamps=enabled"])
        return "TCP timestamps включены." if tcp_timestamps_enabled() \
            else "Не удалось включить TCP timestamps."

    if key == "stop_conflicts":
        return stop_conflicts()
    if key == "stop_all_winws":
        return stop_all_winws()
    return ""


def clear_discord_cache(appdata_dir=None):
    """Закрыть клиенты Discord и очистить их кэш (Cache, Code Cache, GPUCache),
    как в Flowseal service.bat. Возвращает (ok, сообщение)."""
    base = appdata_dir or os.environ.get("APPDATA", "")
    if not base or not os.path.isdir(base):
        return False, "Не найдена папка %APPDATA%."
    clients = (
        ("Discord.exe", "Discord", "discord"),
        ("DiscordPTB.exe", "Discord PTB", "discordptb"),
        ("DiscordCanary.exe", "Discord Canary", "discordcanary"),
        ("DiscordDevelopment.exe", "Discord Development", "discorddevelopment"),
    )
    found = []
    cleared = 0
    errors = []
    for proc_name, label, folder in clients:
        cdir = os.path.join(base, folder)
        if not os.path.isdir(cdir):
            continue
        found.append(label)
        if appdata_dir is None:
            run_hidden(["taskkill", "/IM", proc_name, "/F"])
        for sub in ("Cache", "Code Cache", "GPUCache"):
            target = os.path.join(cdir, sub)
            if os.path.isdir(target):
                try:
                    shutil.rmtree(target)
                    cleared += 1
                except Exception as exc:
                    errors.append(f"{label}/{sub}: {exc}")
    if not found:
        return False, "Установки Discord в %APPDATA% не найдены."
    if errors:
        return False, f"Очищено папок: {cleared}, ошибки: {'; '.join(errors[:3])}"
    return True, f"Кэш очищен для {', '.join(found)} (удалено папок: {cleared}). Запустите Discord снова."


# --------------------------------------------------------------------------- #
#  Самообновление через GitHub Releases (реализация в core/updater.py)
# --------------------------------------------------------------------------- #
def _version_tuple(v):
    return _core_updater.version_tuple(v)


def check_update(timeout=10):
    """Проверить последний релиз на GitHub.
    -> {available, current, latest, url, notes} или {error}."""
    return _core_updater.check_update(
        api_url=GITHUB_API_LATEST, owner=GITHUB_OWNER, repo=GITHUB_REPO,
        current_version=APP_VERSION, timeout=timeout, urlopen_fn=urllib.request.urlopen,
    )


def download_update(url, dest, progress_cb=None, timeout=180, expected_size=0,
                    expected_digest=""):
    """Скачать архив обновления с проверкой целостности по размеру и SHA-256."""
    return _core_updater.download_update(
        url, dest, progress_cb=progress_cb, timeout=timeout,
        expected_size=expected_size, expected_digest=expected_digest,
        urlopen_fn=urllib.request.urlopen, sha256_fn=_sha256,
    )


def apply_update(zip_path, expected_digest=""):
    """Подготовить onedir-обновление; отдельный PowerShell ждёт выхода GUI."""
    return _core_updater.apply_update(
        zip_path, expected_digest=expected_digest, sys_mod=sys,
        mkdtemp_fn=tempfile.mkdtemp, popen_fn=subprocess.Popen,
        creationflags=CREATE_NO_WINDOW, startupinfo_fn=_startupinfo,
    )


# --------------------------------------------------------------------------- #
#  Асинхронные проверки соединения (TLS-рукопожатие к хостам)
# --------------------------------------------------------------------------- #
def _verify_tls_context():
    """SSL-контекст с ОБЯЗАТЕЛЬНОЙ проверкой сертификата и имени хоста.

    Критично для честности авто-поиска: если проверку отключить (CERT_NONE),
    то соединение, которое DPI-цензор заворачивает на свою локальную заглушку,
    всё равно «успешно» завершает рукопожатие — и стратегия ложно считается
    рабочей. Хуже того, заглушка отвечает с минимальной задержкой, поэтому
    такая «стратегия» ещё и занимает первое место как «лучшая» (наблюдалось
    на general (ALT)). С проверкой сертификата заглушка не пройдёт: валидный
    сертификат для discord.com должен пройти проверку доверия и имени хоста."""
    return ssl.create_default_context()


async def _check_host(host, timeout, attempts, context=None):
    from zapret_measurements import probe
    result = await probe(host, timeout, attempts, context or _verify_tls_context())
    return result.reliable, result.latency_ms


async def _check_many(hosts, timeout, attempts):
    context = _verify_tls_context()
    return await asyncio.gather(*[_check_host(h, timeout, attempts, context) for h in hosts])


def measure_hosts(hosts, timeout=3, samples=1, cancelled=lambda: False):
    from zapret_measurements import measure_hosts as measure
    return measure(hosts, timeout, samples, cancelled, _verify_tls_context)


def check_hosts(hosts, timeout, attempts=1):
    return {host: (result.reliable, result.latency_ms)
            for host, result in measure_hosts(hosts, timeout, attempts).items()}



# --------------------------------------------------------------------------- #
#  Встроенный Telegram-прокси (вшитый пакет tgproxy, MIT, Flowseal/tg-ws-proxy)
# --------------------------------------------------------------------------- #
_tg_thread = None          # поток с asyncio-циклом прокси
_tg_async = None           # (loop, stop_event)
_tg_error = ""             # последняя ошибка запуска
_tg_lock = threading.Lock()
_tg_state_lock = threading.Lock()


def tg_get_secret():
    """32-символьный hex-секрет (стабильный, хранится в конфиге)."""
    with _cfg_write_lock:
        sec = load_config().get("tg_secret")
        if not isinstance(sec, str) or not re.fullmatch(r"[0-9a-fA-F]{32}", sec):
            sec = tg_regenerate_secret()
        return sec


def tg_get_port():
    try:
        port = int(load_config().get("tg_port", TG_DEFAULT_PORT))
        return port if 1 <= port <= 65535 else TG_DEFAULT_PORT
    except Exception:
        return TG_DEFAULT_PORT


def set_tg_port(port):
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError("Порт должен быть числом 1–65535")
    update_config({"tg_port": port})


def tg_get_cfproxy():
    return bool(load_config().get("tg_cfproxy", True))


def tg_set_cfproxy(on):
    update_config({"tg_cfproxy": bool(on)})


def tg_get_h2_media():
    return bool(load_config().get("tg_h2_media", True))


def tg_set_h2_media(on):
    update_config({"tg_h2_media": bool(on)})


def tg_get_cfproxy_domains():
    raw = load_config().get("tg_cfproxy_domains")
    return [x.strip() for x in raw if isinstance(x, str) and x.strip()] if isinstance(raw, list) else []


def tg_set_cfproxy_domains(raw):
    from tgproxy.config import coerce_domain_list
    domains = coerce_domain_list(raw)
    update_config({"tg_cfproxy_domains": domains})
    return domains


def tg_get_cfproxy_workers():
    raw = load_config().get("tg_cfproxy_workers")
    return [x.strip() for x in raw if isinstance(x, str) and x.strip()] if isinstance(raw, list) else []


def tg_set_cfproxy_workers(raw):
    from tgproxy.config import coerce_domain_list
    domains = coerce_domain_list(raw)
    update_config({"tg_cfproxy_workers": domains})
    return domains


def tg_get_dc_ip():
    raw = load_config().get("tg_dc_ip")
    if isinstance(raw, list) and all(isinstance(x, str) for x in raw) and raw:
        return list(raw)
    return list(TG_DEFAULT_DC_IP)


def tg_set_dc_ip(raw):
    from tgproxy.config import parse_dc_ip_list
    items = [s.strip() for s in (raw.replace(",", " ").replace(";", " ").split()
                                 if isinstance(raw, str) else raw) if str(s).strip()]
    if not items:
        items = list(TG_DEFAULT_DC_IP)
    parse_dc_ip_list(items)
    update_config({"tg_dc_ip": items})
    return items


def _format_tg_start_error(exc):
    """Понятная русская диагностика ошибок bind сокета (из Flowseal/tg-ws-proxy)."""
    if isinstance(exc, OSError):
        winerr = getattr(exc, "winerror", None)
        err = getattr(exc, "errno", None)
        if winerr == 10048 or err in (98, 48):
            return f"Порт {tg_get_port()} уже занят другим процессом — укажите свободный порт."
        if winerr == 10013 or err == 13:
            return f"Нет прав на открытие порта {tg_get_port()} (занят системой/Hyper-V) — выберите другой порт."
        if winerr in (10014, 10049) or err in (99, 14):
            return "Не удалось привязать адрес 127.0.0.1 — проверьте сетевой стек (netsh winsock reset)."
    return repr(exc)


def tg_regenerate_secret():
    return update_config({"tg_secret": os.urandom(16).hex()})["tg_secret"]


def tg_proxy_url():
    return (f"tg://proxy?server={TG_DEFAULT_HOST}&port={tg_get_port()}"
            f"&secret=dd{tg_get_secret()}")


def tg_proxy_running():
    return bool(_tg_thread and _tg_thread.is_alive())


def tg_last_error():
    return _tg_error


def install_crash_logging():
    """Писать необработанные исключения (главный поток + воркеры) в
    logs/crash.log — в оконном .pyw они иначе исчезают бесследно. Идемпотентно."""
    import traceback as _tb

    def _write(exc_type, exc, tb, where):
        try:
            os.makedirs(LOGS, exist_ok=True)
            with open(os.path.join(LOGS, "crash.log"), "a", encoding="utf-8") as f:
                f.write("\n===== %s | %s | v%s =====\n"
                        % (time.strftime("%Y-%m-%d %H:%M:%S"), where, APP_VERSION))
                _tb.print_exception(exc_type, exc, tb, file=f)
        except Exception:
            pass

    _prev = sys.excepthook

    def _hook(t, e, tb):
        _write(t, e, tb, "main")
        try:
            _prev(t, e, tb)
        except Exception:
            pass

    sys.excepthook = _hook
    try:                                  # перехват и из фоновых потоков (3.8+)
        def _thook(args):
            _write(args.exc_type, args.exc_value, args.exc_traceback,
                   "thread:%s" % getattr(args.thread, "name", "?"))
        threading.excepthook = _thook
    except Exception:
        pass


def tg_proxy_log_path():
    return TG_PROXY_LOG


def _parse_proxy_stats_line(summary):
    out = {}
    for tok in summary.replace("|", " ").split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out or None


def tg_proxy_stats():
    """Статистика встроенного прокси (ws/cf/tcp/up/down…).
    Когда прокси работает в этом процессе, читает счётчики напрямую из памяти
    без чтения лог-файла; иначе парсит хвост logs/tg_proxy.log."""
    if tg_proxy_running():
        try:
            from tgproxy.stats import stats as _live_stats
            return _parse_proxy_stats_line(_live_stats.summary())
        except Exception:
            pass
    if not os.path.exists(TG_PROXY_LOG):
        return None
    last = None
    try:
        with open(TG_PROXY_LOG, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 65536))
            chunk = f.read().decode("utf-8", errors="replace")
        for ln in chunk.splitlines():
            if "stats:" in ln:
                last = ln
    except Exception:
        return None
    if not last:
        return None
    return _parse_proxy_stats_line(last.split("stats:", 1)[1])


def _setup_proxy_logging():
    """Перехватить внутренний логгер прокси в файл logs/tg_proxy.log
    (приложение оконное — иначе логи прокси теряются). Идемпотентно."""
    import logging
    import logging.handlers
    lg = logging.getLogger("tg-mtproto-proxy")
    lg.setLevel(logging.INFO)
    if any(getattr(h, "_zapret", False) for h in lg.handlers):
        return
    try:
        os.makedirs(LOGS, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(
            TG_PROXY_LOG, maxBytes=512 * 1024, backupCount=2, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-5s  %(message)s"))
        from tgproxy.utils import DomainCensorFilter
        h.addFilter(DomainCensorFilter())
        h._zapret = True
        lg.addHandler(h)
        lg.propagate = False
    except Exception:
        pass


def tg_proxy_start():
    with _tg_lock:
        _tg_proxy_start_locked()


def _tg_proxy_start_locked():
    """Запустить встроенный MTProto-WS-прокси в фоновом потоке."""
    global _tg_thread, _tg_async, _tg_error
    if tg_proxy_running():
        return
    _tg_error = ""
    _setup_proxy_logging()
    from tgproxy.tg_ws_proxy import _run
    from tgproxy.config import proxy_config, parse_dc_ip_list
    cfg = load_config()
    proxy_config.host = TG_DEFAULT_HOST
    proxy_config.port = tg_get_port()
    proxy_config.secret = tg_get_secret()
    # Полная синхронизация параметров tg-ws-proxy v1.12.0 из конфига приложения.
    proxy_config.fallback_cfproxy = bool(cfg.get("tg_cfproxy", True))
    proxy_config.cfproxy_h2_media = bool(cfg.get("tg_h2_media", True))
    proxy_config.cfproxy_user_domains = tg_get_cfproxy_domains()
    proxy_config.cfproxy_worker_domains = tg_get_cfproxy_workers()
    try:
        proxy_config.dc_redirects = parse_dc_ip_list(tg_get_dc_ip())
    except ValueError:
        proxy_config.dc_redirects = parse_dc_ip_list(TG_DEFAULT_DC_IP)
    loop = asyncio.new_event_loop()
    ev = asyncio.Event()
    pair = (loop, ev)
    with _tg_state_lock:
        _tg_async = pair  # остановка возможна сразу после запуска потока

    def runner():
        global _tg_async, _tg_error
        try:
            with asyncio.Runner(loop_factory=lambda: loop) as async_runner:
                asyncio.set_event_loop(loop)
                async_runner.run(_run(stop_event=ev))
        except Exception as exc:
            _tg_error = _format_tg_start_error(exc)
        finally:
            from tgproxy.config import _refresh_stop
            _refresh_stop.set()
            with _tg_state_lock:
                if _tg_async is pair:
                    _tg_async = None

    _tg_thread = threading.Thread(target=runner, daemon=True, name="tg-proxy")
    _tg_thread.start()


def tg_proxy_stop():
    global _tg_thread, _tg_async
    with _tg_lock:
        with _tg_state_lock:
            pair = _tg_async
        if pair:
            loop, ev = pair
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass
        if _tg_thread:
            _tg_thread.join(timeout=5)
            if _tg_thread.is_alive():
                raise RuntimeError("Прокси ещё останавливается. Повторите через несколько секунд.")
        _tg_thread = None


# --------------------------------------------------------------------------- #
#  Логи, single-instance, отчёт поддержки (Фаза 3)
# --------------------------------------------------------------------------- #
def current_log_path():
    os.makedirs(LOGS, exist_ok=True)
    return os.path.join(LOGS, f"zapret_{time.strftime('%Y-%m-%d')}.txt")


def acquire_single_instance(name="ZapretGUI_singleton_mutex"):
    """Создать именованный мьютекс. None — если копия уже запущена."""
    return _core_windows.acquire_single_instance(name)


def make_support_bundle():
    """Собрать zip с диагностикой и логами для поддержки. -> путь."""
    os.makedirs(LOGS, exist_ok=True)
    path = os.path.join(LOGS, f"support_{time.strftime('%Y%m%d_%H%M%S')}.zip")
    diag = [
        f"app_version = {APP_VERSION}",
        f"frozen      = {getattr(sys, 'frozen', False)}",
        "base        = [hidden]",
        f"admin       = {is_admin()}",
        f"service     = installed={service_installed()} running={service_running()}",
        f"tgws_run    = {tg_proxy_running()}",
        "",
        "diagnostics:",
    ]
    try:
        mark = {"ok": "  [OK]  ", "warn": "  [!]   ", "bad": "  [BAD] "}
        for it in diagnose():
            diag.append(mark.get(it["status"], "  [?]   ")
                        + f"{it['title']}: {it['detail']}")
    except Exception as e:
        diag.append(f"  diagnostics error: {e}")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("diagnostics.txt", "\n".join(diag))
        if os.path.isdir(LOGS):
            for name in os.listdir(LOGS):
                if name.endswith(".txt") or name.endswith(".log"):
                    try:
                        with open(os.path.join(LOGS, name), encoding="utf-8", errors="replace") as f:
                            z.writestr(f"logs/{name}", _redact_secrets(f.read()))
                    except Exception:
                        pass
        try:
            cfg = load_config()
            cfg.pop("tg_secret", None)
            cfg.pop("doh_prev", None)
            cfg.pop("doh_snapshot", None)
            z.writestr("app_config.json", json.dumps(cfg, ensure_ascii=False, indent=2))
        except Exception:
            pass
    return path


def _redact_secrets(text):
    return re.sub(r"(?i)(secret[=:]\s*)(?:dd|ee)?[0-9a-f]{32,}",
                  r"\1[REDACTED]", text)


# --------------------------------------------------------------------------- #
#  Шифрованный DNS (DoH) — реализация в core/doh.py
# --------------------------------------------------------------------------- #
DOH_PROVIDERS = _core_doh.DOH_PROVIDERS
_doh_lock = _core_doh.doh_lock


def _ps(script, timeout=40):
    return run_hidden(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                       "-Command", script], timeout=timeout)


def doh_status():
    cfg = load_config()
    return {"enabled": bool(cfg.get("doh_enabled")),
            "provider": cfg.get("doh_provider", "cloudflare")}


def _doh_previous(value):
    return _core_doh.doh_previous(value)


def _ps_checked(script, action):
    res = _ps(script)
    if res.returncode:
        detail = (res.stderr or res.stdout or "неизвестная ошибка Windows").strip()
        raise RuntimeError(f"{action}: {detail}")
    return res


def _doh_register_script(ips, tmpl):
    return _core_doh.doh_register_script(ips, tmpl)


def _validate_dns_snapshot(data):
    return _core_doh.validate_dns_snapshot(data)


def _dns_snapshot():
    return _core_doh.dns_snapshot(_ps_checked)


def _dns_apply(snapshot, ips=None):
    return _core_doh.dns_apply(snapshot, ips, _ps_checked)


def doh_enable(provider="cloudflare"):
    return _core_doh.doh_enable(
        provider, load_config=load_config, update_config=update_config,
        snapshot_fn=_dns_snapshot, ps_checked_fn=_ps_checked, apply_fn=_dns_apply,
    )


def doh_disable(legacy_mode=None):
    return _core_doh.doh_disable(
        legacy_mode, load_config=load_config, update_config=update_config,
        snapshot_fn=_dns_snapshot, apply_fn=_dns_apply,
    )


# --------------------------------------------------------------------------- #
#  Откат прежнего Xbox-фикса (удалён — ломал Microsoft Store)
# --------------------------------------------------------------------------- #
LIST_EXCLUDE_USER = os.path.join(LISTS, "list-exclude-user.txt")
HOSTS_FILE = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "drivers", "etc", "hosts")
HOSTS_BEGIN = "# >>> ZapretGUI Xbox fix >>>"
HOSTS_END = "# <<< ZapretGUI Xbox fix <<<"
_XBOX_LEGACY_DOMAINS = [
    "microsoft.com", "microsoftonline.com", "live.com",
    "xboxlive.com", "xbox.com", "skype.com",
    "minecraft.net", "minecraftservices.com",
]
_EXCLUDE_PLACEHOLDER = "domain.example.abc"


def cleanup_xbox_legacy():
    """Откатить прежний Xbox-фикс: убрать блок из hosts и домены из
    list-exclude-user.txt. Вызывается один раз при старте."""
    if not load_config().get("xbox_fix"):
        return
    # 1) убрать блок из hosts
    try:
        with open(HOSTS_FILE, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if HOSTS_BEGIN in text:
            pat = re.escape(HOSTS_BEGIN) + r".*?" + re.escape(HOSTS_END) + r"\r?\n?"
            with open(HOSTS_FILE, "w", encoding="utf-8") as f:
                f.write(re.sub(pat, "", text, flags=re.S))
            run_hidden(["ipconfig", "/flushdns"])
    except Exception:
        pass
    # 2) убрать наши домены из list-exclude-user.txt
    try:
        if os.path.exists(LIST_EXCLUDE_USER):
            with open(LIST_EXCLUDE_USER, encoding="utf-8", errors="replace") as _f:
                existing = [ln.strip() for ln in _f.read().splitlines()]
            others = [ln for ln in existing if ln and ln not in _XBOX_LEGACY_DOMAINS]
            if not others:
                others = [_EXCLUDE_PLACEHOLDER]
            _atomic_write(LIST_EXCLUDE_USER, ("\n".join(others) + "\n").encode("utf-8"))
    except Exception:
        pass
    # 3) очистить флаг в конфиге
    try:
        update_config({}, remove=("xbox_fix",))
    except Exception:
        pass


# --------------------------------------------------------------------------- #
#  Исключение игр (Steam/Dota 2) из обхода
# --------------------------------------------------------------------------- #
# Контент гайдов/гильдии/Workshop в Dota 2 грузится со Steam через Cloudflare,
# Akamai и Valve-серверы, чьи IP попадают в ipset-all.txt — поэтому обход
# (профиль --ipset=ipset-all --filter-tcp=80,443,8443) их десинкает и ломает.
# В этом профиле есть --hostlist-exclude=list-exclude-user.txt, поэтому winws
# пропустит десинк для соединений с этими SNI, даже если IP в ipset.
GAME_EXCLUDE_DOMAINS = [
    "steampowered.com", "steamcommunity.com", "steamstatic.com",
    "steamusercontent.com", "steamcontent.com", "steamserver.net",
    "steamgames.com", "dota2.com", "valvesoftware.com",
]


def _read_exclude_user():
    if not os.path.exists(LIST_EXCLUDE_USER):
        return []
    try:
        with open(LIST_EXCLUDE_USER, encoding="utf-8", errors="replace") as f:
            return [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    except Exception:
        return []


def _write_exclude_user(lines):
    lines = [ln for ln in lines if ln and ln != _EXCLUDE_PLACEHOLDER]
    os.makedirs(LISTS, exist_ok=True)
    _atomic_write(LIST_EXCLUDE_USER, ("\n".join(lines or [_EXCLUDE_PLACEHOLDER]) + "\n").encode("utf-8"))


def game_exclusions_present():
    have = set(_read_exclude_user())
    return all(d in have for d in GAME_EXCLUDE_DOMAINS)


def set_game_exclusions(on):
    """Добавить/убрать домены Steam/Dota 2 в list-exclude-user.txt, чтобы обход
    не ломал загрузку гайдов/контента. -> True если файл изменился."""
    try:
        existing = _read_exclude_user()
        have = set(existing)
        if on:
            added = [d for d in GAME_EXCLUDE_DOMAINS if d not in have]
            if not added:
                return False
            _write_exclude_user(existing + added)
        else:
            kept = [ln for ln in existing if ln not in GAME_EXCLUDE_DOMAINS]
            if len(kept) == len(existing):
                return False
            _write_exclude_user(kept)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
#  Антивирус (исключения Windows Defender) и перезапуск — Фаза 5
# --------------------------------------------------------------------------- #
def defender_exclusion_exists(path=None):
    path = (path or BASE).replace("'", "''")
    try:
        out = _ps(f"if((Get-MpPreference).ExclusionPath -contains '{path}')"
                  "{'YES'}else{'NO'}").stdout.strip()
        return out == "YES"
    except Exception:
        return False


def add_defender_exclusion(path=None):
    """Добавить папку, winws2.exe и winws.exe в исключения Windows Defender (-> (ok, msg))."""
    path = (path or BASE).replace("'", "''")
    try:
        out = _ps(
            "try{"
            f"Add-MpPreference -ExclusionPath '{path}' -ErrorAction Stop;"
            "Add-MpPreference -ExclusionProcess 'winws2.exe' -ErrorAction SilentlyContinue;"
            "Add-MpPreference -ExclusionProcess 'winws.exe' -ErrorAction SilentlyContinue;"
            "'OK'}catch{'FAIL:'+$_.Exception.Message}").stdout.strip()
        if out.startswith("OK"):
            return True, "папка, winws2.exe и winws.exe добавлены в исключения Defender"
        return False, out.replace("FAIL:", "") or "не удалось (Defender отключён?)"
    except Exception as e:
        return False, str(e)


def remove_defender_exclusion(path=None):
    path = (path or BASE).replace("'", "''")
    try:
        _ps(f"Remove-MpPreference -ExclusionPath '{path}' -ErrorAction SilentlyContinue;"
            "Remove-MpPreference -ExclusionProcess 'winws2.exe' -ErrorAction SilentlyContinue;"
            "Remove-MpPreference -ExclusionProcess 'winws.exe' -ErrorAction SilentlyContinue")
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
#  Полный автозапуск при входе в систему (задача планировщика) — Фаза 5
# --------------------------------------------------------------------------- #
AUTOSTART_TASK = "ZapretGUI_Autostart"


def autostart_enabled():
    """Существует ли задача автозапуска."""
    try:
        out = _ps(f"if(Get-ScheduledTask -TaskName '{AUTOSTART_TASK}' "
                  "-ErrorAction SilentlyContinue){'Y'}else{'N'}").stdout.strip()
        return out == "Y"
    except Exception:
        return False


def autostart_action_exe():
    """Путь к exe, который запускает задача автозапуска ('' если задачи нет)."""
    try:
        out = _ps(
            f"$t=Get-ScheduledTask -TaskName '{AUTOSTART_TASK}' "
            "-ErrorAction SilentlyContinue; if($t){$t.Actions[0].Execute}").stdout.strip()
        return out.strip().strip('"')
    except Exception:
        return ""


def _same_path(a, b):
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except Exception:
        return False


def autostart_healthy():
    """Задача автозапуска существует И указывает на текущий exe.
    В режиме разработки (не .exe) достаточно самого факта наличия задачи."""
    if not autostart_enabled():
        return False
    if not getattr(sys, "frozen", False):
        return True
    cur = autostart_action_exe()
    return bool(cur) and _same_path(cur, sys.executable)


def enable_autostart():
    """Создать/обновить задачу: запуск приложения при входе в систему с правами
    админа (без UAC-окна). Приложение получает аргумент --autostart. -> (ok, msg).

    Особенности для надёжности:
    - путь всегда текущий (sys.executable) — при обновлении/переносе не устаревает;
    - задержка входа 10 c и StartWhenAvailable — чтобы не гоняться с готовностью
      оболочки/сети при логоне (иначе автозапуск иногда «не срабатывает»);
    - -Force перезаписывает старую (возможно сломанную) задачу целиком."""
    if not getattr(sys, "frozen", False):
        return False, "автозапуск доступен только в собранном .exe"
    exe = sys.executable.replace("'", "''")
    workdir = os.path.dirname(sys.executable).replace("'", "''")
    script = (
        f"$a=New-ScheduledTaskAction -Execute '{exe}' -Argument '--autostart' "
        f"-WorkingDirectory '{workdir}';"
        "$t=New-ScheduledTaskTrigger -AtLogOn; $t.Delay='PT10S';"
        "$p=New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive "
        "-RunLevel Highest;"
        "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -StartWhenAvailable "
        "-ExecutionTimeLimit ([TimeSpan]::Zero);"
        f"try{{Register-ScheduledTask -TaskName '{AUTOSTART_TASK}' -Action $a "
        "-Trigger $t -Principal $p -Settings $s -Force -ErrorAction Stop | Out-Null;'OK'}"
        "catch{'FAIL:'+$_.Exception.Message}"
    )
    res = _ps(script)
    out = (res.stdout or "").strip()
    if "OK" in out:
        return True, "задача автозапуска создана"
    return False, out.replace("FAIL:", "") or (res.stderr or "не удалось").strip()


def repair_autostart():
    """Если задача автозапуска есть, но указывает не на текущий exe (после
    переноса папки или обновления) — перерегистрировать с актуальным путём.
    Именно из-за устаревшего пути автозапуск «включён, но не срабатывает».
    -> True, если задача была починена."""
    try:
        if not getattr(sys, "frozen", False):
            return False
        if not autostart_enabled() or autostart_healthy():
            return False
        ok, _msg = enable_autostart()
        return ok
    except Exception:
        return False


def disable_autostart():
    try:
        _ps(f"Unregister-ScheduledTask -TaskName '{AUTOSTART_TASK}' "
            "-Confirm:$false -ErrorAction SilentlyContinue")
        return True
    except Exception:
        return False
