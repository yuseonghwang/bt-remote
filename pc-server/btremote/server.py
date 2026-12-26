"""Bluetooth Classic RFCOMM server for BT Remote.

``RfcommServer`` binds ``socket.AF_BLUETOOTH`` / ``BTPROTO_RFCOMM`` on the
configured channel, accepts one phone at a time and runs a :class:`Session`
thread per connection. The socket layer is injectable (``listener_factory``),
so the accept loop and session handling can be tested on Linux with
``socket.socketpair()`` and fake listeners.
"""
from __future__ import annotations

import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from . import protocol
from .actions import CloseReply, CommandError, Dispatcher, ImageReply, JsonReply, SessionContext
from .auth import AuthManager
from .config import Config, normalize_address
from .power import PowerGuard

ListenerFactory = Callable[[int], Any]


@dataclass
class ServerEvent:
    kind: str  # listening | connected | pending | authenticated | denied | disconnected | stopped | error | command
    message: str = ""
    address: str = ""
    device: str = ""
    time: float = field(default_factory=time.time)


def peer_address(addr: Any) -> str:
    """Bluetooth ``accept()`` returns (bdaddr, channel) or a plain address."""
    if isinstance(addr, (tuple, list)) and addr:
        return normalize_address(str(addr[0]))
    return normalize_address(str(addr or ""))


def open_rfcomm_listener(channel: int):
    """Open a listening Bluetooth RFCOMM socket on ``channel`` (Windows/Linux)."""
    sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    except OSError:
        pass
    bind_addr = getattr(socket, "BDADDR_ANY", "00:00:00:00:00:00")
    try:
        sock.bind((bind_addr, channel))
        sock.listen(1)
    except OSError:
        sock.close()
        raise
    return sock


class Session(threading.Thread):
    """Serves one connected phone until it disconnects or violates the protocol."""

    MAX_VIOLATIONS = 3
    POLL_INTERVAL = 0.5

    def __init__(
        self,
        sock,
        address: str,
        dispatcher: Dispatcher,
        auth: AuthManager,
        *,
        on_event: Optional[Callable[[ServerEvent], None]] = None,
        stop_event: Optional[threading.Event] = None,
        confirm_timeout: float = 30.0,
        server_name: str = "BT Remote",
        poll_interval: float = POLL_INTERVAL,
        on_finished: Optional[Callable[["Session"], None]] = None,
    ) -> None:
        super().__init__(name="btremote-session-%s" % (normalize_address(address) or "unknown"), daemon=True)
        self.sock = sock
        self.address = normalize_address(address)
        self.dispatcher = dispatcher
        self.auth = auth
        self.on_event = on_event
        self.stop_event = stop_event or threading.Event()
        self.server_name = server_name
        self.poll_interval = poll_interval
        self.on_finished = on_finished
        self.context = SessionContext(
            address=self.address,
            power_guard=PowerGuard(ttl_seconds=confirm_timeout),
        )
        self.reader = protocol.FrameReader(sock.recv)
        self.device_name = ""
        self.closed_reason = ""
        self._hellos = 0
        self._violations = 0

    # -- events ----------------------------------------------------------
    def emit(self, kind: str, message: str = "") -> None:
        if self.on_event is None:
            return
        try:
            self.on_event(
                ServerEvent(
                    kind=kind,
                    message=message,
                    address=self.address,
                    device=self.device_name,
                    time=time.time(),
                )
            )
        except Exception:
            pass

    # -- sending -----------------------------------------------------------
    def send_obj(self, obj: dict) -> None:
        self.sock.sendall(protocol.encode_json(obj))

    def send_error(self, code: str, message: str = "") -> None:
        try:
            self.send_obj({"t": "ERROR", "code": code, "message": message or code})
        except OSError:
            pass

    def _send_reply(self, reply: Any) -> bool:
        """Send one dispatcher reply. Returns False when the session should end."""
        if isinstance(reply, JsonReply):
            self.send_obj(reply.message)
            return True
        if isinstance(reply, ImageReply):
            self.sock.sendall(protocol.encode_image_frame(reply.meta, reply.data))
            return True
        if isinstance(reply, CloseReply):
            try:
                self.send_obj(reply.message)
            except OSError:
                pass
            return False
        raise TypeError("unknown reply type: %r" % (type(reply),))

    # -- main loop -----------------------------------------------------------
    def run(self) -> None:
        self.emit("connected", "기기 연결됨 (%s)" % (self.address or "주소 없음"))
        try:
            try:
                self.sock.settimeout(self.poll_interval)
            except (AttributeError, OSError):
                pass
            while not self.stop_event.is_set():
                try:
                    frame = self.reader.read_frame()
                except socket.timeout:
                    continue
                except protocol.ProtocolError as exc:
                    self.closed_reason = "프로토콜 오류: %s" % exc.code
                    break
                except OSError as exc:
                    if not self.stop_event.is_set():
                        self.closed_reason = self.closed_reason or ("연결 오류: %s" % exc)
                    break
                if frame is None:
                    if not self.stop_event.is_set():
                        self.closed_reason = self.closed_reason or "상대방이 연결을 끊었습니다"
                    break
                if not self._process_frame(frame):
                    break
        except OSError as exc:
            if not self.stop_event.is_set():
                self.closed_reason = self.closed_reason or ("연결 오류: %s" % exc)
        finally:
            try:
                self.sock.close()
            except OSError:
                pass
            if self.stop_event.is_set() and not self.closed_reason:
                self.closed_reason = "서버가 중지되었습니다"
            self.emit("disconnected", self.closed_reason or "연결 종료")
            if self.on_finished is not None:
                try:
                    self.on_finished(self)
                except Exception:
                    pass

    def _violation(self) -> bool:
        """Count a protocol/auth violation. Returns False when the limit is hit."""
        self._violations += 1
        if self._violations >= self.MAX_VIOLATIONS:
            self.closed_reason = "잘못된 요청이 반복되어 연결을 종료했습니다"
            return False
        return True

    def _process_frame(self, frame) -> bool:
        frame_type, payload = frame
        if frame_type != protocol.FRAME_JSON:
            self.send_error("UNEXPECTED_FRAME", "client may only send JSON frames")
            return self._violation()
        try:
            msg = protocol.decode_json(payload)
        except protocol.ProtocolError as exc:
            self.send_error(exc.code, exc.message)
            return self._violation()
        msg_type = msg.get("t")
        if msg_type == "HELLO":
            return self._handle_hello(msg)
        if not self.context.authenticated:
            self.send_error("NOT_AUTHENTICATED", "인증 전에는 명령을 보낼 수 없습니다")
            return self._violation()
        return self._handle_command(msg)

    def _handle_hello(self, msg: dict) -> bool:
        self._hellos += 1
        if self._hellos > 1:
            self.send_error("ALREADY_AUTHENTICATED", "HELLO는 한 번만 보낼 수 있습니다")
            return self._violation()
        device = msg.get("device")
        self.device_name = device.strip()[:64] if isinstance(device, str) else ""

        def on_pending(address: str, name: str) -> None:
            self.send_obj({"t": "AUTH_PENDING", "message": "PC 화면에서 허용을 눌러 주세요"})
            self.emit("pending", "승인 대기: %s (%s)" % (name or "알 수 없는 기기", address))

        try:
            result = self.auth.authenticate(msg, self.address, on_pending=on_pending)
        except Exception as exc:  # never crash the session thread on auth bugs
            result = None
            self.send_obj({"t": "AUTH_DENIED", "reason": "AUTH_ERROR"})
            self.emit("denied", "인증 처리 오류: %s" % exc)
            self.closed_reason = "인증 처리 오류"
            return False
        if result.ok:
            self.context.authenticated = True
            self.context.device = self.device_name
            self.send_obj(
                {
                    "t": "AUTH_OK",
                    "v": protocol.PROTOCOL_VERSION,
                    "server": self.server_name,
                    "via": result.via,
                }
            )
            self.emit("authenticated", "인증 완료: %s (%s) · 방식=%s" % (self.device_name or "알 수 없는 기기", self.address, result.via))
            return True
        self.send_obj({"t": "AUTH_DENIED", "reason": result.reason})
        self.emit("denied", "연결 거부: %s (%s) · 사유=%s" % (self.device_name or "알 수 없는 기기", self.address, result.reason))
        self.closed_reason = "인증 실패 (%s)" % result.reason
        return False

    def _handle_command(self, msg: dict) -> bool:
        msg_type = msg.get("t")
        try:
            replies = self.dispatcher.handle(msg, self.context)
        except CommandError as exc:
            self.send_error(exc.code, exc.message)
            return True
        for reply in replies:
            ok = self._send_reply(reply)
            if msg_type == "POWER":
                self.emit("command", "전원 명령 실행: %s" % msg.get("action"))
            if not ok:
                self.closed_reason = "상대방이 연결을 종료했습니다"
                return False
        return True


class RfcommServer:
    """Accepts Bluetooth RFCOMM connections and hands them to Sessions."""

    def __init__(
        self,
        config: Config,
        auth: AuthManager,
        dispatcher: Dispatcher,
        *,
        on_event: Optional[Callable[[ServerEvent], None]] = None,
        listener_factory: Optional[ListenerFactory] = None,
        session_class: type = Session,
    ) -> None:
        self.config = config
        self.auth = auth
        self.dispatcher = dispatcher
        self.on_event = on_event
        self.listener_factory = listener_factory or open_rfcomm_listener
        self.session_class = session_class
        self._lock = threading.RLock()
        self._listener = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._session: Optional[Session] = None

    # -- state -----------------------------------------------------------
    @property
    def listening(self) -> bool:
        with self._lock:
            return (
                self._listener is not None
                and self._thread is not None
                and self._thread.is_alive()
                and not self._stop_event.is_set()
            )

    @property
    def active_session(self) -> Optional[Session]:
        with self._lock:
            session = self._session
        if session is not None and session.is_alive():
            return session
        return None

    def emit(self, kind: str, message: str = "") -> None:
        if self.on_event is None:
            return
        try:
            self.on_event(ServerEvent(kind=kind, message=message, time=time.time()))
        except Exception:
            pass

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            channel = int(self.config.get("channel"))
            try:
                listener = self.listener_factory(channel)
                listener.settimeout(0.5)
            except (OSError, RuntimeError, ValueError) as exc:
                self.emit("error", "블루투스 서버를 시작하지 못했습니다: %s" % exc)
                return False
            self._stop_event = threading.Event()
            self._listener = listener
            self._thread = threading.Thread(target=self._accept_loop, name="btremote-accept", daemon=True)
            self._thread.start()
        self.emit("listening", "연결 대기 중 · RFCOMM 채널 %d" % channel)
        return True

    def stop(self) -> None:
        with self._lock:
            was_running = self._thread is not None or self._listener is not None
            self._stop_event.set()
            listener, self._listener = self._listener, None
            session = self._session
            thread, self._thread = self._thread, None
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        if session is not None and session.is_alive():
            try:
                session.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                session.sock.close()
            except OSError:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        if was_running:
            self.emit("stopped", "서버가 중지되었습니다")

    # -- accept loop -----------------------------------------------------------
    def _accept_loop(self) -> None:
        stop_event = self._stop_event
        listener = self._listener
        while not stop_event.is_set():
            try:
                conn, addr = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                if stop_event.is_set():
                    break
                time.sleep(0.05)
                continue
            if stop_event.is_set():
                try:
                    conn.close()
                except OSError:
                    pass
                break
            if self.active_session is not None:
                self._reject_busy(conn, addr)
                continue
            self._launch_session(conn, addr)

    def _reject_busy(self, conn, addr) -> None:
        try:
            conn.sendall(
                protocol.encode_json(
                    {"t": "ERROR", "code": "BUSY", "message": "이미 다른 기기가 연결되어 있습니다"}
                )
            )
        except OSError:
            pass
        try:
            conn.close()
        except OSError:
            pass
        self.emit("denied", "이중 연결 거부: %s" % (peer_address(addr) or "주소 없음"))

    def _launch_session(self, conn, addr) -> None:
        session = self.session_class(
            conn,
            peer_address(addr),
            self.dispatcher,
            self.auth,
            on_event=self.on_event,
            stop_event=self._stop_event,
            confirm_timeout=float(self.config.get("confirm_timeout_seconds")),
            server_name="BT Remote",
            on_finished=self._session_finished,
        )
        with self._lock:
            self._session = session
        session.start()

    def _session_finished(self, session: Session) -> None:
        with self._lock:
            if self._session is session:
                self._session = None
