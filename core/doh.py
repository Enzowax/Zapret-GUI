"""Управление системным DoH (DNS-over-HTTPS) в Windows с транзакционным снимком."""
import ipaddress
import json
import re
import threading
import uuid


DOH_PROVIDERS = {
    "cloudflare": (["1.1.1.1", "1.0.0.1"], "https://cloudflare-dns.com/dns-query"),
    "google":     (["8.8.8.8", "8.8.4.4"], "https://dns.google/dns-query"),
}

doh_lock = threading.Lock()


def doh_previous(value):
    """Привести сохранённый DNS к безопасному списку IPv4-адресов."""
    if not isinstance(value, dict):
        return {}
    result = {}
    for index, servers in value.items():
        if not str(index).isdigit() or int(index) < 1:
            continue
        raw = servers.split(",") if isinstance(servers, str) else servers
        if not isinstance(raw, (list, tuple)):
            continue
        valid = []
        for server in raw:
            try:
                ip = ipaddress.ip_address(str(server).strip())
            except ValueError:
                continue
            if ip.version == 4:
                valid.append(str(ip))
        result[str(int(index))] = valid
    return result


def doh_register_script(ips, tmpl):
    ps_ips = ",".join(f"'{x}'" for x in ips)
    return (
        "$ErrorActionPreference='Stop'\n"
        f"$ips=@({ps_ips}); $tmpl='{tmpl}'\n"
        "foreach($ip in $ips){ try{ Add-DnsClientDohServerAddress -ServerAddress $ip "
        "-DohTemplate $tmpl -AllowFallbackToUdp $true -AutoUpgrade $true -ErrorAction Stop }"
        "catch{ Set-DnsClientDohServerAddress -ServerAddress $ip -DohTemplate $tmpl "
        "-AllowFallbackToUdp $true -AutoUpgrade $true -ErrorAction Stop } }\n"
    )


def validate_dns_snapshot(data):
    if not isinstance(data, dict) or not data:
        raise ValueError("Нет адаптеров в снимке DNS")
    for index, entry in data.items():
        if not str(index).isdigit() or int(index) < 1 or not isinstance(entry, dict):
            raise ValueError("Неверный адаптер DNS")
        if not isinstance(entry.get("guid"), str):
            raise ValueError("Нет идентификатора адаптера")
        uuid.UUID(entry["guid"])
        if type(entry.get("automatic")) is not bool or not isinstance(entry.get("servers"), list):
            raise ValueError("Неверный режим DNS")
        for ip in entry["servers"]:
            if ipaddress.ip_address(ip).version != 4:
                raise ValueError("Ожидался IPv4 DNS")
        if not entry["automatic"] and not entry["servers"]:
            raise ValueError("Пустой статический DNS")
    return data


def dns_snapshot(ps_checked_fn):
    script = r"""
$ErrorActionPreference='Stop'
$result=@{}
foreach($a in @(Get-NetAdapter | Where-Object {$_.Status -eq 'Up'})){
    # Some Windows builds format InterfaceGuid with braces. Normalize before
    # adding the registry key's required single pair of braces.
    $guid=$a.InterfaceGuid.ToString().Trim('{}')
    $key='HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\{'+$guid+'}'
    $reg=Get-ItemProperty -LiteralPath $key -ErrorAction Stop
    $result[[string]$a.ifIndex]=@{
        guid=$guid
        automatic=[string]::IsNullOrWhiteSpace([string]$reg.NameServer)
        servers=@((Get-DnsClientServerAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction Stop).ServerAddresses)
    }
}
$result | ConvertTo-Json -Depth 5 -Compress
"""
    result = ps_checked_fn(script, "Не удалось сохранить исходный DNS")
    try:
        data = json.loads(result.stdout.strip().splitlines()[-1])
        return validate_dns_snapshot(data)
    except (ValueError, IndexError, TypeError) as exc:
        raise RuntimeError("Неверный снимок DNS; настройки не изменены") from exc


def dns_apply(snapshot, ips, ps_checked_fn):
    validate_dns_snapshot(snapshot)
    commands = ["$ErrorActionPreference='Stop'", "$errors=@()", "$skipped=0"]
    for entry in snapshot.values():
        guid = str(uuid.UUID(entry["guid"]))
        servers = ips if ips is not None else entry["servers"]
        automatic = ips is None and entry["automatic"]
        commands += [
            "try {",
            f"$a=Get-NetAdapter -IncludeHidden | Where-Object {{$_.InterfaceGuid.ToString().Trim('{{}}') -eq '{guid}'}}",
            "if(-not $a -or $a.Status -eq 'Not Present'){ $skipped++ } else {",
            "$dns=Get-DnsClientServerAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction Stop",
        ]
        if automatic:
            commands.append("$dns | Set-DnsClientServerAddress -ResetServerAddresses -ErrorAction Stop")
            commands.append(f"$reg=Get-ItemProperty -LiteralPath 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\Tcpip\\Parameters\\Interfaces\\{{{guid}}}'")
            commands.append("if(-not [string]::IsNullOrWhiteSpace([string]$reg.NameServer)){throw 'Автоматический DNS не восстановлен'}")
        else:
            values = ",".join(repr(str(ipaddress.ip_address(ip))) for ip in servers)
            commands.append(f"$expected=@({values})")
            commands.append("$dns | Set-DnsClientServerAddress -ServerAddresses $expected -ErrorAction Stop")
            commands.append("$actual=@((Get-DnsClientServerAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4).ServerAddresses)")
            commands.append("if($actual.Count -ne $expected.Count -or (Compare-Object $actual $expected)){throw 'DNS не применён'}")
        commands.append("} } catch { $errors += $_.Exception.Message }")
    commands += [
        "if($errors.Count){throw ($errors -join '; ')}",
        "Clear-DnsClientCache -ErrorAction Stop",
        "'SKIPPED:'+$skipped",
    ]
    res = ps_checked_fn("\n".join(commands), "Не удалось применить DNS")
    match = re.search(r"SKIPPED:(\d+)", getattr(res, "stdout", "") or "")
    return int(match[1]) if match else 0


def doh_enable(provider, *, load_config, update_config, snapshot_fn, ps_checked_fn, apply_fn):
    if provider not in DOH_PROVIDERS:
        raise ValueError("Неизвестный DoH-провайдер")
    with doh_lock:
        cfg = load_config()
        if cfg.get("doh_pending"):
            raise RuntimeError("Сначала восстановите DNS после незавершённой операции")
        current = snapshot_fn()
        saved = dict(cfg.get("doh_snapshot") or {})
        if cfg.get("doh_enabled") and not saved:
            raise RuntimeError("Сначала отключите прежний DoH: отсутствует снимок режима DNS")
        known_guids = {entry["guid"].lower() for entry in saved.values()}
        for index, entry in current.items():
            if entry["guid"].lower() not in known_guids:
                if index in saved:
                    raise RuntimeError("Индекс адаптера изменился; сначала восстановите DNS")
                saved[index] = entry
        validate_dns_snapshot(saved)
        update_config({"doh_snapshot": saved, "doh_pending": True})
        ips, template = DOH_PROVIDERS[provider]
        try:
            ps_checked_fn(doh_register_script(ips, template), "Не удалось зарегистрировать DoH")
            apply_fn(current, ips)
            update_config({"doh_enabled": True, "doh_provider": provider, "doh_pending": False})
        except Exception as exc:
            try:
                apply_fn(current)
                update_config({"doh_pending": False}, remove=(() if cfg.get("doh_enabled") else ("doh_snapshot",)))
            except Exception as rollback:
                raise RuntimeError(f"{exc}; откат DNS не завершён: {rollback}. Снимок сохранён.") from exc
            raise
        return True


def doh_disable(legacy_mode, *, load_config, update_config, snapshot_fn, apply_fn):
    with doh_lock:
        cfg = load_config()
        saved = cfg.get("doh_snapshot")
        if not saved and legacy_mode in ("automatic", "static"):
            previous = doh_previous(cfg.get("doh_prev"))
            current = snapshot_fn()
            if not previous or any(index not in current for index in previous):
                raise RuntimeError("Адаптеры старого снимка отсутствуют; восстановите DNS в Windows")
            saved = {index: {**current[index], "servers": servers,
                             "automatic": legacy_mode == "automatic" or not servers}
                     for index, servers in previous.items()}
            update_config({"doh_snapshot": saved})
        if saved:
            validate_dns_snapshot(saved)
            update_config({"doh_pending": True})
            skipped = apply_fn(saved)
            update_config({"doh_enabled": False, "doh_pending": False}, remove=("doh_snapshot", "doh_prev"))
            return skipped or True
        raise RuntimeError("Нет полного снимка исходного DNS. Восстановите DNS в Windows вручную; сохранённые адреса оставлены в настройках.")
