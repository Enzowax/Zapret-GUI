"""Windows-специфичные операции: быстрый Win32 SCM, single-instance, UAC, Defender, автозапуск."""
import ctypes
import os
import subprocess
import sys


# Константы Win32 Service Control Manager (advapi32)
_SC_MANAGER_CONNECT = 0x0001
_SERVICE_QUERY_STATUS = 0x0004
_SERVICE_RUNNING = 4
_ERROR_SERVICE_DOES_NOT_EXIST = 1060
_ERROR_ACCESS_DENIED = 5


class _SERVICE_STATUS(ctypes.Structure):
    _fields_ = [
        ("dwServiceType", ctypes.c_uint32),
        ("dwCurrentState", ctypes.c_uint32),
        ("dwControlsAccepted", ctypes.c_uint32),
        ("dwWin32ExitCode", ctypes.c_uint32),
        ("dwServiceSpecificExitCode", ctypes.c_uint32),
        ("dwCheckPoint", ctypes.c_uint32),
        ("dwWaitHint", ctypes.c_uint32),
    ]


def query_services_win32(names):
    """Опросить статус набора служб Windows через один Win32 SCM handle (0 subprocess).
    Возвращает dict[name, 'running' | 'stopped' | 'absent'] либо None при недоступности Win32."""
    if os.name != "nt":
        return None
    try:
        from ctypes import wintypes
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        adv.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        adv.OpenSCManagerW.restype = wintypes.HANDLE
        adv.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
        adv.OpenServiceW.restype = wintypes.HANDLE
        adv.QueryServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(_SERVICE_STATUS)]
        adv.QueryServiceStatus.restype = wintypes.BOOL
        adv.CloseServiceHandle.argtypes = [wintypes.HANDLE]
        adv.CloseServiceHandle.restype = wintypes.BOOL

        scm = adv.OpenSCManagerW(None, None, _SC_MANAGER_CONNECT)
        if not scm:
            return None
        out = {}
        try:
            status = _SERVICE_STATUS()
            for name in names:
                svc = adv.OpenServiceW(scm, name, _SERVICE_QUERY_STATUS)
                if not svc:
                    err = ctypes.get_last_error()
                    if err == _ERROR_SERVICE_DOES_NOT_EXIST:
                        out[name] = "absent"
                    elif err == _ERROR_ACCESS_DENIED:
                        out[name] = "stopped"
                    continue
                try:
                    if adv.QueryServiceStatus(svc, ctypes.byref(status)):
                        out[name] = "running" if status.dwCurrentState == _SERVICE_RUNNING else "stopped"
                    else:
                        out[name] = "stopped"
                finally:
                    adv.CloseServiceHandle(svc)
        finally:
            adv.CloseServiceHandle(scm)
        return out
    except Exception:
        return None


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin(base_dir, *, ctypes_mod=None, sys_mod=None):
    ct = ctypes_mod or ctypes
    sm = sys_mod or sys
    args = sm.argv[1:]
    if not getattr(sm, "frozen", False):
        args = [os.path.abspath(sm.argv[0]), *args]
    return ct.windll.shell32.ShellExecuteW(
        None, "runas", sm.executable, subprocess.list2cmdline(args), base_dir, 1
    )


def acquire_single_instance(name="ZapretGUI_singleton_mutex"):
    """Создать именованный мьютекс. None — если копия уже запущена."""
    try:
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        h = kernel.CreateMutexW(None, False, name)
        if h and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel.CloseHandle(h)
            return None
        return h
    except Exception:
        return 1  # не смогли проверить — разрешаем запуск


def same_path(a, b):
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except Exception:
        return False


def get_system_proxy():
    """Проверить системный прокси Windows (HKCU Internet Settings).
    -> (enabled: bool, server: str)."""
    if os.name != "nt":
        return False, ""
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as key:
            try:
                enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            except OSError:
                enabled = 0
            if not enabled:
                return False, ""
            try:
                server, _ = winreg.QueryValueEx(key, "ProxyServer")
            except OSError:
                server = ""
            return True, str(server or "").strip()
    except Exception:
        return False, ""


def is_onedrive_path(path):
    """True, если путь находится внутри папки OneDrive (синхронизация мешает winws2)."""
    try:
        norm = os.path.normcase(os.path.abspath(path))
    except Exception:
        return False
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        od = os.environ.get(var)
        if not od:
            continue
        try:
            od_norm = os.path.normcase(os.path.abspath(od))
        except Exception:
            continue
        if norm == od_norm or norm.startswith(od_norm + os.sep):
            return True
    return False
