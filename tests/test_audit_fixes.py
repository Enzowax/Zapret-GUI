"""Регрессионные тесты исправлений из полного аудита кода."""
import asyncio
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest
import zapret_core as zc
import zapret_measurements as measurements

ROOT = Path(__file__).resolve().parents[1]


def _load_ui():
    loader = importlib.machinery.SourceFileLoader("audit_ui", str(ROOT / "zapret_app.pyw"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    ui = importlib.util.module_from_spec(spec)
    loader.exec_module(ui)
    return ui


def test_defender_exclusion_includes_both_winws2_and_winws(monkeypatch):
    scripts = []
    monkeypatch.setattr(zc, "_ps", lambda s, **kw: scripts.append(s) or SimpleNamespace(stdout="OK", stderr="", returncode=0))
    ok, msg = zc.add_defender_exclusion("C:\\Zapret")
    assert ok and "winws2.exe" in msg
    assert "'winws2.exe'" in scripts[-1] and "'winws.exe'" in scripts[-1]
    assert zc.remove_defender_exclusion("C:\\Zapret") is True
    assert "'winws2.exe'" in scripts[-1] and "'winws.exe'" in scripts[-1]


def test_doh_register_script_allows_udp_fallback():
    script = zc._doh_register_script(["1.1.1.1"], "https://cloudflare-dns.com/dns-query")
    assert "-AllowFallbackToUdp $true" in script
    assert "-AllowFallbackToUdp $false" not in script


def test_install_service_restores_running_service_on_config_failure(monkeypatch):
    transitions = []
    monkeypatch.setattr(zc, "service_installed", lambda: True)
    monkeypatch.setattr(zc, "service_running", lambda: True)
    monkeypatch.setattr(zc, "set_service_running", lambda run: transitions.append(run))
    monkeypatch.setattr(zc, "enable_tcp_timestamps", lambda: None)
    monkeypatch.setattr(zc, "run_hidden", lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="denied"))
    ok, _ = zc.install_service("general", "--new", "off")
    assert ok is False
    assert transitions == [False, True]


def test_download_update_rejects_non_https(tmp_path):
    digest = "sha256:" + "a" * 64
    with pytest.raises(RuntimeError, match="HTTPS"):
        zc.download_update("http://example.com/file.zip", tmp_path / "u.zip", expected_digest=digest)


def test_update_ipset_rejects_oversized_payload(tmp_path, monkeypatch):
    path = tmp_path / "ipset.txt"
    path.write_bytes(b"1.2.3.0/24\n")
    monkeypatch.setattr(zc, "IPSET_FILE", str(path))
    huge = b"1.1.1.0/24\n" * (2 * 1024 * 1024)
    monkeypatch.setattr(zc.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(huge))
    ok, msg = zc.update_ipset()
    assert ok is False and "16" in msg
    assert path.read_bytes() == b"1.2.3.0/24\n"


def test_tg_proxy_stats_reads_memory_when_running(monkeypatch):
    monkeypatch.setattr(zc, "tg_proxy_running", lambda: True)
    monkeypatch.setattr(zc, "TG_PROXY_LOG", "nonexistent_should_not_be_opened.log")
    out = zc.tg_proxy_stats()
    assert isinstance(out, dict)
    assert "total" in out and "active" in out and "up" in out and "down" in out


def test_refresh_defaults_deduplicates_colliding_custom_preset_id(tmp_path, monkeypatch):
    bundle, install = tmp_path / "bundle", tmp_path / "install"
    bundle.mkdir()
    install.mkdir()
    old = {"version": 1, "presets": [
        {"id": "general", "name": "general", "args": "--old"},
        {"id": "alt_new", "name": "my custom", "args": "--custom"},
    ]}
    new = {"version": 1, "presets": [
        {"id": "general", "name": "general", "args": "--new"},
        {"id": "alt_new", "name": "general (NEW)", "args": "--brand-new"},
    ]}
    (bundle / "presets.json").write_text(json.dumps(new), encoding="utf-8")
    dest = install / "presets.json"
    dest.write_text(json.dumps(old), encoding="utf-8")
    monkeypatch.setattr(zc, "_meipass", lambda: str(bundle))
    monkeypatch.setattr(zc, "BASE", str(install))
    monkeypatch.setattr(zc, "PRESETS_JSON", str(dest))
    monkeypatch.setattr(zc, "CONFIG_FILE", str(install / "cfg.json"))
    zc.save_config({"defaults_version": "2.41.0"})
    assert str(dest) in zc.refresh_defaults()
    loaded = zc.load_presets()
    assert [p["name"] for p in loaded] == ["general", "general (NEW)", "my custom"]
    assert len({p["id"] for p in loaded}) == 3


def test_http_probe_detects_post_handshake_dpi_stall_and_accepts_short_404(monkeypatch):
    class FakeWriter:
        def __init__(self):
            self.sent = bytearray()
            self.closed = False

        def write(self, data):
            self.sent.extend(data)

        async def drain(self):
            pass

        def close(self):
            self.closed = True

        async def wait_closed(self):
            pass

    class ShortReader:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        async def read(self, n):
            return self._chunks.pop(0) if self._chunks else b""

    # 1) Valid short 404 response passes quickly
    async def connect_404(*a, **k):
        return ShortReader([b"HTTP/1.1 404 Not Found\r\nContent-Length: 4\r\n\r\ntest"]), FakeWriter()

    monkeypatch.setattr(measurements.asyncio, "open_connection", connect_404)
    res_ok = asyncio.run(measurements.probe("gateway.discord.gg", 1.0, 1, object()))
    assert res_ok.reliable is True

    # 2) Post-handshake stall after 16KB on large Content-Length fails with TimeoutError
    class StallingReader:
        def __init__(self):
            self.step = 0

        async def read(self, n):
            self.step += 1
            if self.step == 1:
                return b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n" + b"x" * 16000
            await asyncio.sleep(5)
            return b""

    async def connect_stall(*a, **k):
        return StallingReader(), FakeWriter()

    monkeypatch.setattr(measurements.asyncio, "open_connection", connect_stall)
    res_stall = asyncio.run(measurements.probe("www.youtube.com", 0.15, 1, object()))
    assert res_stall.reliable is False
    assert res_stall.error == "TimeoutError"

    # 3) Empty/non-HTTP response after TLS fails
    async def connect_empty(*a, **k):
        return ShortReader([b""]), FakeWriter()

    monkeypatch.setattr(measurements.asyncio, "open_connection", connect_empty)
    res_empty = asyncio.run(measurements.probe("www.youtube.com", 1.0, 1, object()))
    assert res_empty.reliable is False
    assert res_empty.error == "OSError"


@pytest.mark.parametrize("response", [
    b"HTTP/1.1 200 OK\r\nContent-Length: 100",
    b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nshort",
])
def test_http_probe_rejects_truncated_response(response):
    async def drain():
        pass

    async def verify():
        reader = asyncio.StreamReader()
        reader.feed_data(response)
        reader.feed_eof()
        writer = SimpleNamespace(write=lambda _: None, drain=drain)
        await measurements._verify_http_response(reader, writer, "discord.com", float("inf"))

    with pytest.raises(OSError):
        asyncio.run(verify())


def test_destroyed_widgets_do_not_crash_callbacks():
    ui = _load_ui()

    class DeadWidget:
        def winfo_exists(self):
            return 0

        def configure(self, **kw):
            raise RuntimeError("should not touch destroyed widget")

        def select(self):
            raise RuntimeError("should not touch destroyed widget")

        def winfo_children(self):
            raise RuntimeError("should not touch destroyed widget")

    app = SimpleNamespace(
        doh_switch=DeadWidget(),
        diag_list=DeadWidget(),
        btn_diag_run=DeadWidget(),
        _diag_busy=True,
        _set_diag_badge=lambda n: None,
    )
    app._widget_alive = MethodType(ui.ZapretApp._widget_alive, app)
    app._cfgw = MethodType(ui.ZapretApp._cfgw, app)
    ui.ZapretApp._restore_doh_controls(app)
    ui.ZapretApp._render_diag(app, [{"title": "x", "status": "ok", "detail": "", "fix": None}])
    assert app._diag_busy is False


def test_tray_icon_updated_only_when_running_state_changes():
    ui = _load_ui()
    draws = []

    class DummyWidget:
        def configure(self, **kw):
            pass

    app = SimpleNamespace(
        cfg={}, active_preset_name="general", auto_running=False, _stop_busy=False,
        _start_busy=False, runtime=SimpleNamespace(desired="manual"),
        ctl_dot=DummyWidget(), ctl_status_title=DummyWidget(), ctl_status_sub=DummyWidget(),
        side_status=DummyWidget(), btn_start=DummyWidget(), btn_stop=DummyWidget(),
        tray=SimpleNamespace(icon=None), _tray_images=None, _tray_running_state=None,
        _cfgw=lambda *a, **k: None,
    )
    app._make_tray_image = lambda running: draws.append(running) or f"img-{running}"
    app._get_tray_image = MethodType(ui.ZapretApp._get_tray_image, app)

    ui.ZapretApp._apply_status(app, False, False, False, "none", False)
    ui.ZapretApp._apply_status(app, False, False, False, "none", False)
    ui.ZapretApp._apply_status(app, True, False, False, "none", False)
    ui.ZapretApp._apply_status(app, True, False, False, "none", False)
    # _make_tray_image called once for False and once for True to populate cache, never again!
    assert len(draws) == 2
    assert app.tray.icon == "img-True"


def test_config_store_caches_reads_and_invalidates_on_change(tmp_path, monkeypatch):
    cfg_path = tmp_path / "app_config.json"
    monkeypatch.setattr(zc, "CONFIG_FILE", str(cfg_path))
    zc.save_config({"strategy": "general"})

    opens = []
    import builtins
    real_open = builtins.open

    def counting_open(path, *a, **kw):
        if str(path) == str(cfg_path):
            opens.append(path)
        return real_open(path, *a, **kw)

    monkeypatch.setattr(builtins, "open", counting_open)
    assert zc.load_config()["strategy"] == "general"
    assert zc.load_config()["strategy"] == "general"
    assert opens == []  # served from cache populated by save_config

    zc.update_config({"strategy": "alt2"})
    assert zc.load_config()["strategy"] == "alt2"


def test_verify_runtime_records_locked_file_errors(tmp_path, monkeypatch):
    src, dst = tmp_path / "bundle", tmp_path / "install"
    (src / "bin").mkdir(parents=True)
    (dst / "bin").mkdir(parents=True)
    (src / "bin" / "winws2.exe").write_bytes(b"new-binary")
    (dst / "bin" / "winws2.exe").write_bytes(b"old-binary")
    monkeypatch.setattr(zc, "_meipass", lambda: str(src))
    monkeypatch.setattr(zc, "BASE", str(dst))

    def locked_copy(sp, dp):
        raise PermissionError("file in use by service")

    monkeypatch.setattr(zc.shutil, "copy2", locked_copy)
    fixed = zc.verify_runtime()
    assert fixed == []
    errs = zc.runtime_verify_errors()
    assert len(errs) == 1 and errs[0][0].endswith("winws2.exe")


def test_fsm_action_availability_states():
    from ui.state import BypassState, compute_action_availability

    stopped = compute_action_availability(
        running=False, svc_running=False, auto_running=False, start_busy=False,
        stop_busy=False, recovery_busy=False, svc_busy=False, desired="stopped",
    )
    assert stopped.state is BypassState.STOPPED
    assert stopped.start_enabled and not stopped.stop_enabled and stopped.service_actions_enabled

    svc_busy = compute_action_availability(
        running=False, svc_running=False, auto_running=False, start_busy=False,
        stop_busy=False, recovery_busy=False, svc_busy=True, desired="service",
    )
    assert not svc_busy.service_actions_enabled and svc_busy.stop_enabled

    searching = compute_action_availability(
        running=False, svc_running=False, auto_running=True, start_busy=False,
        stop_busy=False, recovery_busy=False, svc_busy=False, desired="stopped",
    )
    assert searching.state is BypassState.SEARCHING
    assert not searching.start_enabled and searching.stop_enabled and not searching.service_actions_enabled


def test_accent_registry_updates_live_widgets_and_prunes_dead():
    from ui.theme import AccentRegistry

    class LiveWidget:
        def __init__(self):
            self.cfg = {}

        def winfo_exists(self):
            return 1

        def configure(self, **kw):
            self.cfg.update(kw)

    class DeadWidget:
        def winfo_exists(self):
            return 0

        def configure(self, **kw):
            raise AssertionError("should not configure destroyed widget")

    reg = AccentRegistry()
    btn = reg.register(LiveWidget(), "accent_btn")
    sw = reg.register(LiveWidget(), "switch")
    reg.register(DeadWidget(), "accent_btn")
    reg.apply("#112233", "#223344", "#aabbcc", "#99aabb")
    assert btn.cfg == {"fg_color": "#112233", "hover_color": "#223344"}
    assert sw.cfg == {"progress_color": "#112233"}
    assert len(reg._entries) == 2


def test_theme_change_applies_live_without_rebuild(monkeypatch):
    ui = _load_ui()
    rebuilt = []
    live_called = []
    monkeypatch.setattr(zc, "update_config", lambda changes, remove=(): changes)
    app = SimpleNamespace(
        cfg={"appearance": "light", "accent_name": "Синяя"},
        _rebuild_ui=lambda: rebuilt.append(True),
        _apply_live_theme=lambda: live_called.append(True),
        log_msg=lambda msg: None,
    )
    ui.ZapretApp._on_theme_change(app, "Зелёная")
    ui.ZapretApp._on_appearance_change(app, "Тёмная")
    assert rebuilt == []
    assert len(live_called) == 2


def test_probe_retries_single_wssize_reset_and_rejects_persistent_reset(monkeypatch):
    class FakeWriter:
        def write(self, data):
            pass

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait_closed(self):
            pass

    class ChunkReader:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        async def read(self, n):
            return self._chunks.pop(0) if self._chunks else b""

    # 1) First connection reset (wssize_first_retry), second succeeds -> reliable!
    calls = {"n": 0}

    async def reset_once(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionResetError("wssize first retry")
        return ChunkReader([b"HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\n\r\nok"]), FakeWriter()

    monkeypatch.setattr(measurements.asyncio, "open_connection", reset_once)
    res = asyncio.run(measurements.probe("redirector.googlevideo.com", 1.5, 3, object()))
    assert res.reliable is True
    assert res.successes == 3
    assert res.error is None
    assert calls["n"] == 4  # 1 reset + 3 successes

    # 2) Persistent ConnectionResetError (real DPI RST) still fails
    async def reset_always(*a, **k):
        raise ConnectionResetError("dpi rst")

    monkeypatch.setattr(measurements.asyncio, "open_connection", reset_always)
    res_fail = asyncio.run(measurements.probe("redirector.googlevideo.com", 1.5, 1, object()))
    assert res_fail.reliable is False
    assert res_fail.error == "ConnectionResetError"

    # 3) Split chunked terminator across two reads and 204 No Content pass without hanging
    class HangingAfterEndReader:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        async def read(self, n):
            if self._chunks:
                return self._chunks.pop(0)
            await asyncio.sleep(5)
            return b""

    async def connect_split_chunked(*a, **k):
        return HangingAfterEndReader([
            b"HTTP/1.1 404 Not Found\r\nTransfer-Encoding: chunked\r\n\r\n4\r\ntest\r\n0\r",
            b"\n\r\n",
        ]), FakeWriter()

    monkeypatch.setattr(measurements.asyncio, "open_connection", connect_split_chunked)
    res_chunk = asyncio.run(measurements.probe("i.ytimg.com", 0.5, 1, object()))
    assert res_chunk.reliable is True

    async def connect_204(*a, **k):
        return HangingAfterEndReader([b"HTTP/1.1 204 No Content\r\n\r\n"]), FakeWriter()

    monkeypatch.setattr(measurements.asyncio, "open_connection", connect_204)
    res_204 = asyncio.run(measurements.probe("i.ytimg.com", 0.5, 1, object()))
    assert res_204.reliable is True


def test_youtube_ws_profile_covers_ytimg_thumbnails(monkeypatch):
    rows = zc.load_presets()
    monkeypatch.setattr(zc, "load_config", lambda: {"youtube_ws": "ws-disorder2"})
    args = zc.build_args_str(rows[0]["args"], "off")
    assert "--hostlist-domains=googlevideo.com,ytimg.com" in args


def test_restart_bypass_safe_swallows_superseded():
    ui = _load_ui()

    def raise_superseded(token=None):
        raise ui.Superseded("Операция отменена")

    app = SimpleNamespace(_watchdog_restart=raise_superseded)
    assert ui.ZapretApp._restart_bypass_safe(app, object()) is False


def test_ipset_mode_switch_and_backup_preservation(tmp_path, monkeypatch):
    lists_dir = tmp_path / "lists"
    lists_dir.mkdir()
    ipset = lists_dir / "ipset-all.txt"
    ipset.write_text("1.1.1.0/24\n8.8.8.0/24\n", encoding="utf-8")
    monkeypatch.setattr(zc, "LISTS", str(lists_dir) + os.sep)
    monkeypatch.setattr(zc, "IPSET_FILE", str(ipset))

    assert zc.get_ipset_mode() == "loaded"
    ok, _ = zc.set_ipset_mode("none")
    assert ok and zc.get_ipset_mode() == "none"
    assert (lists_dir / "ipset-all.txt.backup").read_text(encoding="utf-8").startswith("1.1.1.0/24")

    ok, _ = zc.set_ipset_mode("any")
    assert ok and zc.get_ipset_mode() == "any"
    # Backup must still contain the real loaded list, not the 'none' stub!
    assert (lists_dir / "ipset-all.txt.backup").read_text(encoding="utf-8").startswith("1.1.1.0/24")

    ok, _ = zc.set_ipset_mode("loaded")
    assert ok and zc.get_ipset_mode() == "loaded"
    assert "8.8.8.0/24" in ipset.read_text(encoding="utf-8")


def test_replace_active_fake_and_verify_runtime_protection(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_a = bin_dir / "quic_initial_www_google_com.bin"
    fake_b = bin_dir / "stun2.bin"
    active = bin_dir / "ACTIVE_DISCORD_UDP.bin"
    fake_a.write_bytes(b"FAKE_A_PAYLOAD")
    fake_b.write_bytes(b"FAKE_B_PAYLOAD")
    active.write_bytes(b"FAKE_A_PAYLOAD")

    cfg_path = tmp_path / "app_config.json"
    monkeypatch.setattr(zc, "BASE", str(tmp_path))
    monkeypatch.setattr(zc, "BIN", str(bin_dir) + os.sep)
    monkeypatch.setattr(zc, "CONFIG_FILE", str(cfg_path))
    zc._config_store.invalidate()

    assert zc.get_active_fakes()["discord"] == "quic_initial_www_google_com.bin"
    ok, _ = zc.replace_active_fake("discord", "stun2.bin")
    assert ok
    assert active.read_bytes() == b"FAKE_B_PAYLOAD"
    assert zc.get_active_fakes()["discord"] == "stun2.bin"

    # verify_runtime must NOT overwrite user-selected custom fake
    meipass = tmp_path / "meipass"
    (meipass / "bin").mkdir(parents=True)
    (meipass / "bin" / "ACTIVE_DISCORD_UDP.bin").write_bytes(b"DEFAULT_PAYLOAD")
    monkeypatch.setattr(zc, "_meipass", lambda: str(meipass))
    zc.verify_runtime()
    assert active.read_bytes() == b"FAKE_B_PAYLOAD"


def test_clear_discord_cache_only_removes_cache_dirs(tmp_path):
    disc = tmp_path / "discord"
    for sub in ("Cache", "Code Cache", "GPUCache", "Local Storage"):
        d = disc / sub
        d.mkdir(parents=True)
        (d / "data.bin").write_bytes(b"x")

    ok, msg = zc.clear_discord_cache(appdata_dir=str(tmp_path))
    assert ok and "Discord" in msg
    assert not (disc / "Cache").exists()
    assert not (disc / "Code Cache").exists()
    assert not (disc / "GPUCache").exists()
    assert (disc / "Local Storage" / "data.bin").exists()


def test_tg_advanced_config_and_bind_error_diagnostics(tmp_path, monkeypatch):
    cfg_path = tmp_path / "app_config.json"
    monkeypatch.setattr(zc, "CONFIG_FILE", str(cfg_path))
    zc._config_store.invalidate()

    zc.tg_set_h2_media(False)
    assert zc.tg_get_h2_media() is False
    assert zc.tg_set_cfproxy_domains("proxy1.example.com, proxy2.example.com") == [
        "proxy1.example.com", "proxy2.example.com",
    ]
    assert zc.tg_set_cfproxy_workers("w1.workers.dev") == ["w1.workers.dev"]
    assert zc.tg_set_dc_ip("4:149.154.167.220") == ["4:149.154.167.220"]

    with pytest.raises(ValueError):
        zc.tg_set_dc_ip("not-a-dc-entry")

    err_busy = OSError("in use")
    err_busy.winerror = 10048
    assert "занят" in zc._format_tg_start_error(err_busy)
    err_perm = OSError("denied")
    err_perm.winerror = 10013
    assert "Нет прав" in zc._format_tg_start_error(err_perm)
    err_addr = OSError("addr")
    err_addr.winerror = 10049
    assert "127.0.0.1" in zc._format_tg_start_error(err_addr)


def test_diagnose_detects_proxy_onedrive_adguard_and_hosts(tmp_path, monkeypatch):
    hosts_file = tmp_path / "hosts"
    hosts_file.write_text("# comment\n127.0.0.1 www.youtube.com\n", encoding="utf-8")
    monkeypatch.setattr(zc, "HOSTS_FILE", str(hosts_file))
    monkeypatch.setattr(zc, "is_admin", lambda: True)
    monkeypatch.setattr(zc._core_windows, "query_services_win32", lambda names: {
        n: ("running" if n == "BFE" else "absent") for n in names
    })
    monkeypatch.setattr(zc._core_windows, "get_system_proxy", lambda: (True, "127.0.0.1:8080"))
    monkeypatch.setattr(zc._core_windows, "is_onedrive_path", lambda p: True)
    monkeypatch.setattr(zc, "running_engines", lambda: ["winws2.exe"])
    monkeypatch.setattr(zc, "tcp_timestamps_enabled", lambda: True)
    monkeypatch.setattr(zc, "run_hidden", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout='"AdguardSvc.exe","123","Console","1","10 K"\n', stderr=""
    ))
    monkeypatch.setattr(zc, "tg_proxy_running", lambda: False)
    monkeypatch.setattr(zc, "_port_in_use", lambda p: False)
    monkeypatch.setattr(zc, "doh_status", lambda: {"enabled": True, "provider": "cloudflare"})
    monkeypatch.setattr(zc, "check_hosts", lambda hosts, *a, **k: {h: (True, 10.0) for h in hosts})

    titles = {it["title"]: it for it in zc.diagnose()}
    assert "AdGuard (AdguardSvc.exe)" in titles
    assert "Системный прокси Windows" in titles and "127.0.0.1:8080" in titles["Системный прокси Windows"]["detail"]
    assert "Папка OneDrive" in titles
    assert "Файл hosts (YouTube)" in titles
