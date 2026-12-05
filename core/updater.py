"""Проверка, загрузка и безопасная установка обновлений из GitHub Releases."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
import zipfile


def version_tuple(v):
    v = (v or "").strip().lstrip("vV")
    out = []
    for part in re.split(r"[.\-+]", v):
        out.append(int(part) if part.isdigit() else 0)
    return tuple(out) or (0,)


def check_update(*, api_url, owner, repo, current_version, timeout=10, urlopen_fn=None):
    urlopen = urlopen_fn or urllib.request.urlopen
    try:
        req = urllib.request.Request(
            api_url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "ZapretGUI"})
        with urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read(2 * 1024 * 1024).decode("utf-8", "replace"))
        latest = (data.get("tag_name") or "").strip()
        notes = data.get("body") or ""
        url, size, digest = "", 0, ""
        for a in data.get("assets", []):
            if a.get("name", "").lower() == "zapretcontrol.zip":
                url = a.get("browser_download_url", "")
                size = int(a.get("size") or 0)
                digest = a.get("digest") or ""
                break
        if not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", digest):
            digest = ""
            asset = next((a for a in data.get("assets", [])
                          if a.get("name", "").lower() in ("zapretcontrol.zip.sha256", "sha256sums.txt")), None)
            if asset:
                checksum_url = asset.get("browser_download_url", "")
                if checksum_url.startswith(f"https://github.com/{owner}/{repo}/releases/download/"):
                    try:
                        with urlopen(checksum_url, timeout=timeout) as response:
                            text = response.read(65536).decode("utf-8-sig")
                        for line in text.splitlines():
                            match = re.fullmatch(r"([a-fA-F0-9]{64})(?:\s+\*?ZapretControl\.zip)?", line.strip())
                            if match:
                                digest = "sha256:" + match[1].lower()
                                break
                    except (OSError, UnicodeError):
                        pass
        available = bool(latest) and version_tuple(latest) > version_tuple(current_version)
        return {"available": available, "current": current_version,
                "latest": latest or "?", "url": url, "size": size,
                "digest": digest, "notes": notes}
    except Exception as e:
        return {"error": str(e)}


def download_update(url, dest, *, progress_cb=None, timeout=180, expected_size=0,
                    expected_digest="", urlopen_fn=None, sha256_fn=None):
    urlopen = urlopen_fn or urllib.request.urlopen
    if not isinstance(url, str) or not url.startswith("https://"):
        raise RuntimeError("Недопустимый URL обновления (требуется HTTPS)")
    if not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", expected_digest or ""):
        raise RuntimeError("Нет проверенной SHA-256; скачайте обновление вручную")
    req = urllib.request.Request(url, headers={"User-Agent": "ZapretGUI"})
    with urlopen(req, timeout=timeout) as r:
        total = int(r.headers.get("Content-Length") or expected_size or 0)
        got = 0
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if progress_cb and total:
                    progress_cb(got / total)
    if expected_size and os.path.getsize(dest) != expected_size:
        raise RuntimeError("Размер загрузки не совпал — повреждённый файл")
    if expected_digest:
        kind, _, digest = expected_digest.partition(":")
        actual = sha256_fn(dest) if sha256_fn else _file_sha256(dest)
        if kind != "sha256" or actual != digest.lower():
            raise RuntimeError("Контрольная сумма загрузки не совпала")
    return dest


def _file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def apply_update(zip_path, expected_digest="", *, sys_mod=None, mkdtemp_fn=None,
                 popen_fn=None, creationflags=0, startupinfo_fn=None):
    sm = sys_mod or sys
    mkdtemp = mkdtemp_fn or tempfile.mkdtemp
    popen = popen_fn or subprocess.Popen
    if not getattr(sm, "frozen", False):
        raise RuntimeError("Самообновление доступно только в собранном приложении")
    if not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", expected_digest or ""):
        raise RuntimeError("Нет проверенной SHA-256 архива обновления")
    install_dir = os.path.dirname(os.path.abspath(sm.executable))
    with open(zip_path, "rb") as source:
        digest = hashlib.sha256()
        for chunk in iter(lambda: source.read(65536), b""):
            digest.update(chunk)
        if digest.hexdigest() != expected_digest.partition(":")[2].lower():
            raise RuntimeError("SHA-256 архива изменилась перед установкой")
        source.seek(0)
        with zipfile.ZipFile(source) as archive:
            for info in archive.infolist():
                parts = info.filename.replace("\\", "/").split("/")
                if (parts[0] != "ZapretControl" or ".." in parts
                        or any(":" in part for part in parts)
                        or (info.external_attr >> 16) & 0o170000 == 0o120000):
                    raise RuntimeError("Недопустимый путь в архиве обновления")
                if len(parts) > 1 and parts[1] not in ("", "ZapretControl.exe", "_internal"):
                    raise RuntimeError("Неожиданная структура архива обновления")
            stage = mkdtemp(prefix="zapret_upd_")
            archive.extractall(stage)
    src = os.path.join(stage, "ZapretControl")
    if not os.path.isfile(os.path.join(src, "ZapretControl.exe")) or not os.path.isdir(
            os.path.join(src, "_internal")):
        raise RuntimeError("В архиве нет полной сборки ZapretControl")

    def quote(value):
        return "'" + value.replace("'", "''") + "'"

    script = (
        "$ErrorActionPreference='Stop'\n"
        f"$stage={quote(stage)}; $source={quote(src)}; $install={quote(install_dir)}\n"
        "try {\n"
        f"Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue\n"
        "& robocopy $source $install /E /IS /IT /R:2 /W:1 /NFL /NDL /NJH /NJS /NP\n"
        "if ($LASTEXITCODE -ge 8) { throw ('Ошибка копирования: '+$LASTEXITCODE) }\n"
        "Start-Process -FilePath (Join-Path $install 'ZapretControl.exe') -WorkingDirectory $install\n"
        "if ((Split-Path -Parent ([IO.Path]::GetFullPath($source))) -ne $stage) { throw 'Invalid cleanup path' }\n"
        "Remove-Item -LiteralPath $source -Recurse -Force\n"
        "} catch { $_ | Out-String | Set-Content -LiteralPath (Join-Path $stage 'update-error.txt'); exit 1 }\n"
    )
    helper = os.path.join(stage, "update.ps1")
    with open(helper, "w", encoding="utf-8-sig") as f:
        f.write(script)
    kwargs = {"creationflags": creationflags}
    if startupinfo_fn is not None:
        kwargs["startupinfo"] = startupinfo_fn()
    popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", helper], **kwargs)
