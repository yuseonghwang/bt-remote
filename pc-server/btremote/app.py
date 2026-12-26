"""Entry point for BT Remote Server."""
from __future__ import annotations

import argparse
import logging
import time
from typing import Callable, Optional

from .actions import Dispatcher
from .auth import AuthManager
from .config import Config, default_config_path
from .input_backend import create_backend
from .screen import ScreenCapturer
from .server import RfcommServer, ServerEvent
from .system_control import create_system_control


def build_server(
    config: Config,
    *,
    backend=None,
    system=None,
    screen=None,
    on_event: Optional[Callable[[ServerEvent], None]] = None,
    approve: Optional[Callable[[str, str], bool]] = None,
    listener_factory=None,
):
    """Wire config, input backends, auth and the RFCOMM server together."""
    backend = backend if backend is not None else create_backend()
    system = system if system is not None else create_system_control()
    screen = screen if screen is not None else ScreenCapturer(
        default_width=config.get("screen_max_width"),
        default_quality=config.get("screen_quality"),
    )
    dispatcher = Dispatcher(
        backend,
        system,
        screen,
        default_width=config.get("screen_max_width"),
        default_quality=config.get("screen_quality"),
    )
    auth = AuthManager(config, approve=approve)
    server = RfcommServer(config, auth, dispatcher, on_event=on_event, listener_factory=listener_factory)
    return server, dispatcher, auth


def run_headless(config: Config) -> int:
    """Console mode without tkinter: only allowed devices / PIN can connect."""

    def printer(event: ServerEvent) -> None:
        print("[%s] %-13s %s" % (time.strftime("%H:%M:%S"), event.kind, event.message), flush=True)

    server, _, _ = build_server(config, on_event=printer, approve=None)
    if not server.start():
        return 1
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n종료합니다...")
    finally:
        server.stop()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="BT Remote Server",
        description="BT Remote Server — 무료·무광고·무가입 블루투스 원격 PC 조종 (Windows)",
    )
    parser.add_argument("--config", help="설정 파일 경로 (기본: %%APPDATA%%\\BTRemote\\config.json)")
    parser.add_argument("--headless", action="store_true", help="GUI 없이 콘솔 모드로 실행 (허용 기기/PIN만 사용)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config_path = args.config or str(default_config_path())
    config = Config(config_path)

    if args.headless:
        return run_headless(config)

    try:
        import tkinter  # noqa: F401
    except Exception as exc:  # tkinter missing -> console mode
        print("tkinter를 불러올 수 없어 콘솔 모드로 실행합니다: %s" % exc)
        return run_headless(config)

    from .gui import run_gui

    run_gui(config)
    return 0
