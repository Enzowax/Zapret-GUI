"""Потокобезопасное хранилище настроек с кэшем, атомарной записью и транзакциями."""
import json
import os
import tempfile
import threading
import time


class ConfigStore:
    """Единая точка чтения/записи JSON-конфига с кэшем по (path, mtime_ns, size)."""

    def __init__(self):
        self.lock = threading.RLock()
        self._cache_key = None
        self._cache_data = None

    def invalidate(self):
        with self.lock:
            self._cache_key = None
            self._cache_data = None

    def load(self, path, *, retry_fn=None, replace_fn=None):
        retry = retry_fn or retry_locked
        replace = replace_fn or os.replace
        with self.lock:
            try:
                st = os.stat(path)
                key = (path, st.st_mtime_ns, st.st_size)
                if key == self._cache_key and self._cache_data is not None:
                    return dict(self._cache_data)
            except OSError:
                key = None
                self._cache_key = None
                self._cache_data = None

            def _read():
                with open(path, encoding="utf-8") as f:
                    return json.load(f)

            try:
                data = retry(_read)
                if not isinstance(data, dict):
                    raise ValueError("Настройки должны быть объектом")
                try:
                    st = os.stat(path)
                    self._cache_key = (path, st.st_mtime_ns, st.st_size)
                    self._cache_data = dict(data)
                except OSError:
                    self._cache_key = None
                    self._cache_data = None
                return dict(data)
            except FileNotFoundError:
                self._cache_key = None
                self._cache_data = None
                return {}
            except (ValueError, UnicodeError):
                self._cache_key = None
                self._cache_data = None
                backup = path + f".{time.time_ns()}.broken"
                retry(lambda: replace(path, backup))
                return {}

    def save(self, path, cfg, *, write_fn=None):
        writer = write_fn or atomic_write
        with self.lock:
            payload = dict(cfg)
            writer(path, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
            try:
                st = os.stat(path)
                self._cache_key = (path, st.st_mtime_ns, st.st_size)
                self._cache_data = payload
            except OSError:
                self._cache_key = None
                self._cache_data = None

    def update(self, path, changes, remove=(), *, load_fn=None, save_fn=None):
        with self.lock:
            cfg = (load_fn() if load_fn is not None else self.load(path))
            cfg.update(changes)
            for key in remove:
                cfg.pop(key, None)
            if save_fn is not None:
                save_fn(cfg)
            else:
                self.save(path, cfg)
            return cfg


def retry_locked(action, attempts=20, delay=0.05, sleep_fn=None):
    """Повторить файловую операцию, пока файл кратко занят (Windows AV/индексатор)."""
    sleeper = sleep_fn or time.sleep
    for attempt in range(attempts):
        try:
            return action()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            sleeper(delay)


def atomic_write(path, data, *, replace_fn=None, retry_fn=None):
    """Сначала записать новый файл целиком, затем атомарно заменить старый."""
    replace = replace_fn or os.replace
    retry = retry_fn or retry_locked
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".zapret-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        retry(lambda: replace(tmp, path))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def write_transaction(files, *, write_fn=None):
    """Откатить неудачную многофайловую замену; сохранить .backup при сбое отката."""
    writer = write_fn or atomic_write
    previous = {}
    for path in files:
        try:
            with open(path, "rb") as f:
                previous[path] = f.read()
        except FileNotFoundError:
            previous[path] = None
    for path, data in previous.items():
        if data is not None:
            writer(path + ".backup", data)
    changed = []
    try:
        for path, data in files.items():
            writer(path, data)
            changed.append(path)
    except Exception as error:
        failures = []
        for path in reversed(changed):
            try:
                if previous[path] is None:
                    os.remove(path)
                else:
                    writer(path, previous[path])
            except OSError as exc:
                failures.append(str(exc))
        if failures:
            raise RuntimeError("Неполный откат; сохранены .backup: " + "; ".join(failures)) from error
        raise
