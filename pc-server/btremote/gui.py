"""tkinter status window for BT Remote Server.

Shows connection state, lets the user approve unknown phones, edit the PIN /
channel / snapshot settings and manage the allowed-device list. Server events
arrive from background threads through a queue and are applied on the tkinter
main thread by :meth:`GuiApp._poll`.
"""
from __future__ import annotations

import queue
import socket
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from typing import Optional

from . import APP_NAME, APP_VERSION
from .actions import Dispatcher
from .auth import AuthManager
from .config import Config
from .input_backend import create_backend
from .screen import ScreenCapturer
from .server import RfcommServer, ServerEvent
from .system_control import create_system_control

FONT = ("맑은 고딕", 10)
FONT_BOLD = ("맑은 고딕", 10, "bold")
FONT_TITLE = ("맑은 고딕", 13, "bold")


class ApprovalBridge:
    """Lets the server thread ask the GUI thread whether to allow a device."""

    def __init__(self, timeout_seconds: float = 60.0) -> None:
        self.timeout_seconds = float(timeout_seconds)
        self._lock = threading.Lock()
        self._request: Optional[dict] = None
        self._shown: Optional[dict] = None

    def request(self, address: str, name: str) -> bool:
        """Called from a session thread; blocks until the user answers."""
        entry = {"address": address, "name": name, "event": threading.Event(), "result": False}
        with self._lock:
            self._request = entry
        done = entry["event"].wait(self.timeout_seconds)
        with self._lock:
            if self._request is entry:
                self._request = None
            if self._shown is entry:
                self._shown = None
        return bool(done and entry["result"])

    def take_request(self) -> Optional[dict]:
        """Called on the GUI thread; returns a new unanswered request once."""
        with self._lock:
            entry = self._request
            if entry is None or entry is self._shown:
                return None
            self._shown = entry
            return entry

    def answer(self, entry: dict, allowed: bool) -> None:
        entry["result"] = bool(allowed)
        entry["event"].set()


class GuiApp:
    def __init__(self, config: Config, *, backend=None, system=None, screen=None) -> None:
        self.config = config
        self.backend = backend or create_backend()
        self.system = system or create_system_control()
        self.screen = screen or ScreenCapturer(
            default_width=config.get("screen_max_width"),
            default_quality=config.get("screen_quality"),
        )
        self.events: "queue.Queue[ServerEvent]" = queue.Queue()
        self.approvals = ApprovalBridge(config.get("approval_timeout_seconds"))
        self.auth = AuthManager(config, approve=self.approvals.request)
        self.dispatcher = Dispatcher(
            self.backend,
            self.system,
            self.screen,
            default_width=config.get("screen_max_width"),
            default_quality=config.get("screen_quality"),
        )
        self.server = RfcommServer(config, self.auth, self.dispatcher, on_event=self.events.put)
        self._approval_dialog: Optional[tk.Toplevel] = None
        self._tray_icon = None
        self._tray_thread: Optional[threading.Thread] = None
        self._tray_show_requested = threading.Event()
        self._tray_quit_requested = threading.Event()
        self._build_ui()
        self._start_tray()
        self.root.after(100, self._poll)
        self.root.after(150, self._start_server)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        self.root = tk.Tk()
        self.root.title("%s Server %s" % (APP_NAME, APP_VERSION))
        self.root.geometry("620x720")
        self.root.minsize(540, 600)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        ttk.Label(main, text="BT Remote Server — 블루투스 원격 PC 조종", font=FONT_TITLE).pack(anchor="w")
        ttk.Label(
            main,
            text="인터넷·회원가입·광고 없이 블루투스로만 연결합니다. 이 창을 닫으면 서버가 꺼집니다.",
            foreground="#555555",
        ).pack(anchor="w", pady=(2, 8))

        # --- connection status -------------------------------------------
        status = ttk.LabelFrame(main, text="연결 상태", padding=10)
        status.pack(fill="x")
        self.status_var = tk.StringVar(value="서버 중지됨")
        ttk.Label(status, textvariable=self.status_var, font=("맑은 고딕", 11, "bold")).pack(anchor="w")
        self.detail_var = tk.StringVar(value="")
        ttk.Label(status, textvariable=self.detail_var, wraplength=560).pack(anchor="w", pady=(2, 0))

        buttons = ttk.Frame(status)
        buttons.pack(fill="x", pady=(8, 0))
        self.toggle_button = ttk.Button(buttons, text="서버 시작", command=self._toggle_server)
        self.toggle_button.pack(side="left")
        ttk.Button(buttons, text="로그 지우기", command=self._clear_log).pack(side="left", padx=(8, 0))
        self.tray_button = ttk.Button(buttons, text="트레이로 숨기기", command=self._hide_to_tray, state="disabled")
        self.tray_button.pack(side="right")

        # --- settings -----------------------------------------------
        settings = ttk.LabelFrame(main, text="설정", padding=10)
        settings.pack(fill="x", pady=(8, 0))
        self.pin_var = tk.StringVar()
        self.channel_var = tk.StringVar()
        self.width_var = tk.StringVar()
        self.quality_var = tk.StringVar()

        row1 = ttk.Frame(settings)
        row1.pack(fill="x")
        ttk.Label(row1, text="페어링 PIN (4~8자리, 비우면 미사용)").pack(side="left")
        ttk.Entry(row1, textvariable=self.pin_var, width=10, show="●").pack(side="left", padx=(6, 14))
        ttk.Label(row1, text="RFCOMM 채널 (1~30)").pack(side="left")
        ttk.Spinbox(row1, from_=1, to=30, textvariable=self.channel_var, width=5).pack(side="left", padx=(6, 0))

        row2 = ttk.Frame(settings)
        row2.pack(fill="x", pady=(6, 0))
        ttk.Label(row2, text="스냅샷 가로 폭 (320~1920)").pack(side="left")
        ttk.Spinbox(row2, from_=320, to=1920, increment=40, textvariable=self.width_var, width=6).pack(side="left", padx=(6, 14))
        ttk.Label(row2, text="JPEG 품질 (10~90)").pack(side="left")
        ttk.Spinbox(row2, from_=10, to=90, increment=5, textvariable=self.quality_var, width=5).pack(side="left", padx=(6, 0))
        ttk.Button(row2, text="설정 저장", command=self._save_settings).pack(side="right")

        # --- allowed devices -------------------------------------------
        devices = ttk.LabelFrame(main, text="허용된 기기 (자동 연결)", padding=10)
        devices.pack(fill="x", pady=(8, 0))
        list_row = ttk.Frame(devices)
        list_row.pack(fill="x")
        self.devices_listbox = tk.Listbox(list_row, height=3, font=FONT, exportselection=False)
        self.devices_listbox.pack(side="left", fill="x", expand=True)
        ttk.Button(list_row, text="선택 삭제", command=self._remove_selected_device).pack(side="left", anchor="n", padx=(8, 0))

        # --- log ---------------------------------------------------------------
        log_frame = ttk.LabelFrame(main, text="연결 로그", padding=10)
        log_frame.pack(fill="both", expand=True, pady=(8, 0))
        self.log_text = scrolledtext.ScrolledText(log_frame, height=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.log_text.pack(fill="both", expand=True)

        self._refresh_settings_view()
        self._refresh_devices_view()
        self._append_log("프로그램을 시작했습니다. PC 블루투스 이름: %s" % socket.gethostname())

    # ------------------------------------------------------------ settings
    def _refresh_settings_view(self) -> None:
        self.pin_var.set(self.config.get("pair_pin"))
        self.channel_var.set(str(self.config.get("channel")))
        self.width_var.set(str(self.config.get("screen_max_width")))
        self.quality_var.set(str(self.config.get("screen_quality")))

    def _refresh_devices_view(self) -> None:
        self.devices_listbox.delete(0, tk.END)
        for entry in self.config.allowed_devices():
            label = "%s — %s" % (entry.get("name") or "이름 없음", entry["address"])
            self.devices_listbox.insert(tk.END, label)

    def _save_settings(self) -> None:
        try:
            channel = int(self.channel_var.get())
            width = int(self.width_var.get())
            quality = int(self.quality_var.get())
        except ValueError:
            messagebox.showwarning("설정", "숫자만 입력해 주세요.", parent=self.root)
            return
        pin = "".join(ch for ch in self.pin_var.get() if ch.isdigit())
        if pin and len(pin) < 4:
            messagebox.showwarning("설정", "PIN은 비워 두거나 4~8자리 숫자로 입력해 주세요.", parent=self.root)
            return
        old_channel = self.config.get("channel")
        self.config.update(
            {
                "channel": channel,
                "screen_max_width": width,
                "screen_quality": quality,
                "pair_pin": pin,
            }
        )
        self.dispatcher.default_width = self.config.get("screen_max_width")
        self.dispatcher.default_quality = self.config.get("screen_quality")
        self.screen.default_width = self.config.get("screen_max_width")
        self.screen.default_quality = self.config.get("screen_quality")
        try:
            saved = self.config.save()
        except OSError as exc:
            messagebox.showwarning("설정", "설정을 저장하지 못했습니다: %s" % exc, parent=self.root)
            return
        self._refresh_settings_view()
        note = "설정을 저장했습니다." if saved else "설정을 적용했습니다 (설정 파일 경로가 없어 파일로는 저장되지 않음)."
        self._append_log(note)
        if channel != old_channel:
            messagebox.showinfo(
                "설정",
                "RFCOMM 채널이 바뀌었습니다. 서버를 중지했다가 다시 시작하면 적용됩니다.",
                parent=self.root,
            )

    def _remove_selected_device(self) -> None:
        selection = self.devices_listbox.curselection()
        if not selection:
            return
        devices = self.config.allowed_devices()
        index = selection[0]
        if index >= len(devices):
            return
        entry = devices[index]
        self.config.remove_allowed_device(entry["address"])
        try:
            self.config.save()
        except OSError:
            pass
        self._refresh_devices_view()
        self._append_log("허용 기기에서 삭제: %s (%s)" % (entry.get("name") or "이름 없음", entry["address"]))

    # ------------------------------------------------------------- logging
    def _append_log(self, message: str) -> None:
        line = "[%s] %s\n" % (time.strftime("%H:%M:%S"), message)
        self.log_text.configure(state="normal")
        self.log_text.insert(tk.END, line)
        self.log_text.see(tk.END)
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state="disabled")

    # ------------------------------------------------------------- server
    def _start_server(self) -> None:
        if self.server.start():
            self.toggle_button.configure(text="서버 중지")
        else:
            self.toggle_button.configure(text="서버 시작")

    def _toggle_server(self) -> None:
        if self.server.listening:
            self.server.stop()
            self.toggle_button.configure(text="서버 시작")
        else:
            self._start_server()

    # ------------------------------------------------------------- events
    def _poll(self) -> None:
        self._drain_events()
        self._check_approval()
        if self._tray_show_requested.is_set():
            self._tray_show_requested.clear()
            self._show_window()
        if self._tray_quit_requested.is_set():
            self._tray_quit_requested.clear()
            self._quit()
            return
        self.root.after(100, self._poll)

    def _drain_events(self) -> None:
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(event)

    def _handle_event(self, event: ServerEvent) -> None:
        channel = self.config.get("channel")
        if event.kind == "listening":
            self.status_var.set("연결 대기 중")
            self.detail_var.set(
                "RFCOMM 채널 %d · 폰 앱에서 이 PC를 선택해 연결하세요. (PC 블루투스 이름: %s)"
                % (channel, socket.gethostname())
            )
            if not self.server.listening:
                self.toggle_button.configure(text="서버 중지")
        elif event.kind == "connected":
            self.status_var.set("기기 연결됨 — 인증 확인 중")
            self.detail_var.set(event.message)
        elif event.kind == "pending":
            self.status_var.set("승인 대기 중")
            self.detail_var.set(event.message)
        elif event.kind == "authenticated":
            self.status_var.set("연결됨")
            self.detail_var.set(event.message)
            self._refresh_devices_view()
        elif event.kind == "denied":
            self.status_var.set("연결 거부됨")
            self.detail_var.set(event.message)
        elif event.kind == "disconnected":
            if self.server.listening:
                self.status_var.set("연결 대기 중")
            else:
                self.status_var.set("서버 중지됨")
            self.detail_var.set(event.message)
            self._refresh_devices_view()
        elif event.kind == "stopped":
            self.status_var.set("서버 중지됨")
            self.detail_var.set(event.message)
            self.toggle_button.configure(text="서버 시작")
        elif event.kind == "error":
            self.status_var.set("오류")
            self.detail_var.set(event.message)
        if event.message:
            self._append_log(event.message)

    # -------------------------------------------------------- approval UI
    def _check_approval(self) -> None:
        entry = self.approvals.take_request()
        if entry is not None and self._approval_dialog is None:
            self._show_approval_dialog(entry)

    def _show_approval_dialog(self, entry: dict) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("연결 허용 확인")
        dialog.geometry("420x230")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.attributes("-topmost", True)
        self._approval_dialog = dialog

        name = entry.get("name") or "알 수 없는 기기"
        address = entry.get("address") or ""
        ttk.Label(dialog, text="알 수 없는 기기에서 연결을 요청했습니다.", font=FONT_BOLD).pack(anchor="w", padx=16, pady=(16, 6))
        ttk.Label(dialog, text="기기: %s\n주소: %s" % (name, address), font=FONT).pack(anchor="w", padx=16)
        ttk.Label(
            dialog,
            text="허용하면 이 기기를 '허용된 기기' 목록에 저장해 다음부터 바로 연결됩니다.",
            wraplength=380,
            foreground="#555555",
        ).pack(anchor="w", padx=16, pady=(8, 0))

        row = ttk.Frame(dialog)
        row.pack(anchor="e", padx=16, pady=12, fill="x")

        def finish(allowed: bool) -> None:
            try:
                dialog.destroy()
            finally:
                self._approval_dialog = None
                self.approvals.answer(entry, allowed)

        ttk.Button(row, text="거부", command=lambda: finish(False)).pack(side="right")
        ttk.Button(row, text="허용", command=lambda: finish(True)).pack(side="right", padx=(0, 8))
        dialog.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        try:
            dialog.grab_set()
        except tk.TclError:
            pass

    # --------------------------------------------------------------- tray
    def _start_tray(self) -> None:
        try:
            from .tray import create_tray_icon

            icon = create_tray_icon(self._tray_show_requested.set, self._tray_quit_requested.set)
        except Exception:
            icon = None
        if icon is None:
            return
        try:
            self._tray_thread = threading.Thread(target=icon.run, name="btremote-tray", daemon=True)
            self._tray_thread.start()
            self._tray_icon = icon
            self.tray_button.configure(state="normal")
        except Exception:
            self._tray_icon = None

    def _hide_to_tray(self) -> None:
        if self._tray_icon is None:
            return
        self.root.withdraw()

    def _show_window(self) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    # -------------------------------------------------------------- close
    def _on_close(self) -> None:
        if messagebox.askokcancel("종료", "BT Remote Server를 종료할까요?", parent=self.root):
            self._quit()

    def _quit(self) -> None:
        try:
            self.server.stop()
        except Exception:
            pass
        try:
            self.screen.close()
        except Exception:
            pass
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def run(self) -> None:
        self.root.mainloop()


def run_gui(config: Config) -> None:
    GuiApp(config).run()
