"""Daemon entry: mitmproxy + control API in one asyncio loop."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys

import uvicorn
from mitmproxy.options import Options
from mitmproxy.proxy.mode_specs import ProxyMode
from mitmproxy.tools.dump import DumpMaster

from .. import config
from .addon import SpiderAddon
from .api import AppState, create_app
from .breakpoints import BreakpointManager
from .common import EventBus
from .rules import RuleEngine
from .scripts import ScriptEngine
from .settings import SettingsManager, validate_upstream_not_self
from .setup import create_cert_portal_app, detect_lan_ip
from .store import Store

log = logging.getLogger("spider")


def _build_proxy_mode(listen_host: str, port: int, upstream_url: str = "") -> str:
    if upstream_url:
        return f"upstream:{upstream_url}@{listen_host}:{port}"
    return f"regular@{listen_host}:{port}"


def build_proxy_modes(listen_host: str, port: int, settings_data: dict) -> list[str]:
    """Build complete list of mitmproxy mode specs (primary + optional SOCKS5 + Reverse + Local Capture)."""
    upstream_url = str(settings_data.get("upstream_proxy") or "").strip()
    modes = [_build_proxy_mode(listen_host, port, upstream_url)]

    socks_port = int(settings_data.get("socks_port") or 0)
    if socks_port > 0:
        modes.append(f"socks5@{listen_host}:{socks_port}")

    for rp in settings_data.get("reverse_proxies") or []:
        if not rp.get("enabled", True):
            continue
        lh = rp.get("listen_host") or "127.0.0.1"
        lp = int(rp.get("listen_port") or 0)
        target = str(rp.get("target") or "").strip()
        if lp > 0 and target:
            modes.append(f"reverse:{target}@{lh}:{lp}")

    if settings_data.get("local_capture"):
        apps = [a.strip() for a in (settings_data.get("local_capture_apps") or []) if a.strip()]
        modes.append(f"local:{','.join(apps)}" if apps else "local")

    return modes


def _write_runtime(proxy_host: str, proxy_port: int, api_port: int) -> None:
    config.runtime_path().write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "proxy_host": proxy_host,
                "proxy_port": proxy_port,
                "api_port": api_port,
            }
        )
    )


async def run(args: argparse.Namespace) -> None:
    loop = asyncio.get_running_loop()
    bus = EventBus()
    bus.bind(loop)
    store = Store()
    store.cleanup_orphan_bodies()
    engine = RuleEngine(store, on_change=lambda kind, rule: bus.publish("rule", {"kind": kind, "rule": rule}))
    breakpoints = BreakpointManager(store, on_change=lambda ev, payload: bus.publish(ev, payload))
    scripts = ScriptEngine(store, on_event=lambda ev, payload: bus.publish(ev, payload))
    token = config.get_or_create_token()

    master: DumpMaster | None = None

    def _apply_tls_env(snap: dict) -> None:
        kl = str(snap.get("tls_keylog_path") or "").strip()
        if kl:
            os.environ["SSLKEYLOGFILE"] = str(os.path.expanduser(kl))
        elif "SSLKEYLOGFILE" in os.environ and not kl:
            os.environ.pop("SSLKEYLOGFILE", None)

    def on_settings_change(snap: dict) -> None:
        _apply_tls_env(snap)
        if master is not None:
            upd: dict = {"ignore_hosts": settings.mitm_ignore_hosts()}
            cc = str(snap.get("client_certs") or "").strip()
            upd["client_certs"] = str(os.path.expanduser(cc)) if cc else None
            try:
                master.options.update(**upd)
            except Exception as exc:
                log.warning("failed updating mitmproxy options: %s", exc)

    settings = SettingsManager(on_change=on_settings_change)
    _apply_tls_env(settings.get())
    if args.upstream is not None or args.upstream_auth is not None:
        patch: dict[str, str] = {}
        if args.upstream is not None:
            patch["upstream_proxy"] = args.upstream
        if args.upstream_auth is not None:
            patch["upstream_auth"] = args.upstream_auth
        settings.update(patch)

    # Resolve initial listen host: explicit --listen-host > saved settings.lan_enabled > --default-listen-host
    if args.listen_host:
        initial_host = args.listen_host
    else:
        saved_lan = settings.get().get("lan_enabled")
        if saved_lan is True:
            initial_host = "0.0.0.0"
        elif saved_lan is False:
            initial_host = "127.0.0.1"
        else:
            initial_host = args.default_listen_host

    upstream_url, upstream_auth = settings.effective_upstream()
    try:
        validate_upstream_not_self(upstream_url, args.port, extra_hosts=(detect_lan_ip(),))
    except ValueError as exc:
        log.warning("ignoring invalid saved upstream_proxy: %s", exc)
        upstream_url, upstream_auth = "", None

    initial_modes = build_proxy_modes(initial_host, args.port, settings.get())
    init_cc = str(settings.get().get("client_certs") or "").strip()
    opts = Options(
        listen_host=initial_host,
        listen_port=args.port,
        mode=initial_modes,
        confdir=str(config.certs_dir()),
        ignore_hosts=settings.mitm_ignore_hosts(),
        client_certs=str(os.path.expanduser(init_cc)) if init_cc else None,
    )
    master = DumpMaster(opts, loop=loop, with_termlog=False, with_dumper=False)
    master.options.update(
        ssl_insecure=args.ssl_insecure,
        connection_strategy="lazy",
        upstream_auth=upstream_auth,
    )
    master.addons.add(
        SpiderAddon(
            store,
            engine,
            bus,
            settings=settings,
            breakpoints=breakpoints,
            scripts=scripts,
        )
    )

    cert_port = args.cert_port
    if cert_port is None:
        cert_port = config.DEFAULT_CERT_PORT if args.api_port == config.DEFAULT_API_PORT else 0

    async def apply_proxy_mode(listen_host: str | None = None) -> str:
        host = listen_host or state.proxy_host
        snap = settings.get()
        up_url, up_auth = settings.effective_upstream()
        validate_upstream_not_self(up_url, args.port, extra_hosts=(detect_lan_ip(),))
        mode_specs = build_proxy_modes(host, args.port, snap)
        master.options.update(listen_host=host, mode=mode_specs, upstream_auth=up_auth)
        ps = master.addons.get("proxyserver")
        if ps is not None:
            await ps.servers.update([ProxyMode.parse(m) for m in mode_specs])
        state.proxy_host = host
        _write_runtime(host, args.port, args.api_port)
        log.info("proxy modes active: %s (upstream=%s)", mode_specs, up_url or "direct")
        return host

    async def switch_lan(enabled: bool) -> str:
        host = "0.0.0.0" if enabled else "127.0.0.1"
        settings.update({"lan_enabled": enabled})
        return await apply_proxy_mode(host)

    stopping = False

    def stop(*_):
        nonlocal stopping
        if stopping:
            return
        stopping = True
        breakpoints.resolve_all("original")
        server.should_exit = True
        if cert_server is not None:
            cert_server.should_exit = True
        loop.call_soon_threadsafe(master.shutdown)

    state = AppState(
        store=store,
        engine=engine,
        bus=bus,
        token=token,
        settings=settings,
        breakpoints=breakpoints,
        scripts=scripts,
        proxy_host=initial_host,
        proxy_port=args.port,
        api_host=config.DEFAULT_HOST,
        api_port=args.api_port,
        cert_port=cert_port,
        set_lan_enabled=switch_lan,
        reload_proxy_mode=apply_proxy_mode,
        request_shutdown=stop,
    )
    app = create_app(state)
    server = uvicorn.Server(
        uvicorn.Config(app, host=config.DEFAULT_HOST, port=args.api_port, log_level="warning", lifespan="off")
    )

    cert_server = None
    cert_task = None
    if cert_port:
        cert_app = create_cert_portal_app(args.port)
        cert_server = uvicorn.Server(
            uvicorn.Config(cert_app, host="0.0.0.0", port=cert_port, log_level="warning", lifespan="off")
        )

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    master_task = asyncio.create_task(master.run())
    await asyncio.sleep(0.3)
    if master_task.done():
        exc = master_task.exception()
        raise SystemExit(f"proxy failed to start on {initial_host}:{args.port}: {exc}")

    if cert_server is not None:
        async def _serve_cert():
            try:
                await cert_server.serve()
            except BaseException as exc:  # noqa: BLE001
                log.warning("phone cert portal on :%s unavailable: %s", cert_port, exc)

        cert_task = asyncio.create_task(_serve_cert())

    config.pid_path().write_text(str(os.getpid()))
    _write_runtime(initial_host, args.port, args.api_port)
    log.info("spider proxy on %s:%s, ui/api on http://127.0.0.1:%s", initial_host, args.port, args.api_port)
    if initial_host not in ("127.0.0.1", "localhost", "::1"):
        log.warning("proxy port is exposed on %s; anyone on the network can use it", initial_host)
    try:
        await server.serve()
        if not server.started:
            raise SystemExit(f"control API failed to start on 127.0.0.1:{args.api_port}")
    finally:
        stop()
        if cert_task is not None:
            try:
                await asyncio.wait_for(cert_task, timeout=2)
            except (TimeoutError, Exception):
                pass
        try:
            await asyncio.wait_for(master_task, timeout=5)
        except (TimeoutError, Exception):
            pass
        store.close()
        for p in (config.pid_path(), config.runtime_path()):
            try:
                if p.exists() and (p != config.pid_path() or p.read_text().strip() == str(os.getpid())):
                    p.unlink()
            except OSError:
                pass


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="spider-daemon")
    ap.add_argument("--port", type=int, default=config.DEFAULT_PROXY_PORT)
    ap.add_argument("--api-port", type=int, default=config.DEFAULT_API_PORT)
    ap.add_argument("--cert-port", type=int, default=None)
    ap.add_argument("--listen-host", default=None)
    ap.add_argument("--default-listen-host", default=config.DEFAULT_HOST)
    ap.add_argument("--upstream", default=None)
    ap.add_argument("--upstream-auth", default=None)
    ap.add_argument("--ssl-insecure", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr
    )
    logging.getLogger("mitmproxy.proxy.server").setLevel(logging.WARNING)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
