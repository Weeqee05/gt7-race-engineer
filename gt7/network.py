"""Single-socket LAN receiver. No DNS or Internet services."""

import socket
from collections import deque
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from time import monotonic

from .protocol import HEARTBEAT_PORT, TELEMETRY_PORT, Sequence, decode


def lan_ip(value: str) -> str:
    if not value.strip():
        return ""
    ip = IPv4Address(value.strip())
    networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8")
    if not any(ip in IPv4Network(net) for net in networks):
        raise ValueError("Введите локальный IPv4-адрес PS5 или оставьте поле пустым.")
    return str(ip)


@dataclass(slots=True)
class Diagnostics:
    status: str = "Ожидание пакетов"
    host: str = ""
    received: int = 0
    invalid: int = 0
    missing: int = 0
    late: int = 0
    hz: float = 0.0
    fmt: str = "—"
    reset: int = 0


class Receiver:
    def __init__(self, host="", fmt="C", recv_port=TELEMETRY_PORT, send_port=HEARTBEAT_PORT):
        self.host = lan_ip(host)
        if fmt not in ("A", "B", "~", "C"):
            raise ValueError("Неизвестный формат")
        self.beat = fmt.encode("ascii")
        self.send_port = send_port
        self.diag = Diagnostics()
        self.seq = Sequence()
        self.samples = deque()
        self.last_ok = None
        self.next_beat = 0.0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 512 * 1024)
            self.sock.bind(("", recv_port))
            self.sock.settimeout(0.10)
        except BaseException:
            self.sock.close()
            raise

    def close(self):
        self.sock.close()

    def poll(self):
        now = monotonic()
        if self.last_ok is not None and now - self.last_ok >= 3:
            self.last_ok = None
            self.seq.last = None
            self.samples.clear()
            self.diag.hz = 0
            self.diag.host = ""
            self.diag.reset += 1
            self.diag.status = "Связь потеряна · повторное подключение"
        if now >= self.next_beat:
            target = self.host or self.diag.host or "255.255.255.255"
            self.next_beat = now + 1.5
            try:
                self.sock.sendto(self.beat, (target, self.send_port))
            except OSError as exc:
                self.diag.status = f"Ошибка запроса UDP · {exc}"
        try:
            data, (host, _) = self.sock.recvfrom(2048)
        except TimeoutError:
            return None
        except (ConnectionResetError, ConnectionRefusedError):
            self.diag.status = "Консоль не отвечает · повторное подключение"
            return None
        if (self.host or self.diag.host) and host != (self.host or self.diag.host):
            return None
        arrival = monotonic()
        try:
            lan_ip(host)
            frame = decode(data, arrival)
        except ValueError:
            self.diag.invalid += 1
            return None
        if not self.seq.accept(frame.seq):
            self.diag.late = self.seq.late
            return None
        self.diag.host = host
        self.diag.received += 1
        self.diag.missing = self.seq.missing
        self.diag.fmt = frame.fmt
        self.diag.status = "Приём телеметрии"
        self.last_ok = arrival
        self.samples.append(arrival)
        while len(self.samples) > 1 and arrival - self.samples[0] > 1:
            self.samples.popleft()
        if len(self.samples) >= 2:
            self.diag.hz = (len(self.samples) - 1) / max(0.001, arrival - self.samples[0])
        return frame
