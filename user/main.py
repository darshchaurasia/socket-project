import argparse
import ipaddress
import select
import signal
import socket
import threading
import time
import json
import sys
from typing import Tuple, Dict, Any
from common.config import validate_port, GROUP_NUMBER, PORT_MIN, PORT_MAX, map_logical_to_os_port, EPHEMERAL_SPAN

VERBOSE = False


def validate_ip(value: str) -> str:
    try:
        ipaddress.ip_address(value)
        return value
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid IP address '{value}'") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="user",
        description=f"""User process (Group {GROUP_NUMBER})
Required: --name, --mgr-ip, --mgr-port, --m-port, --c-port
Allowed port range: {PORT_MIN}-{PORT_MAX}
""".strip(),
    )
    parser.add_argument("--name", required=True, help="User ID/name")
    parser.add_argument("--mgr-ip", required=True, type=validate_ip, help="Manager IP address")
    parser.add_argument("--mgr-port", required=True, type=validate_port, help="Manager UDP port")
    parser.add_argument("--m-port", required=True, type=validate_port, help="User manager/control port")
    parser.add_argument("--c-port", required=True, type=validate_port, help="User peer/command port")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose heartbeat logs")
    return parser


def create_udp_socket(bind_port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    for attempt in range(EPHEMERAL_SPAN):
        try:
            sock.bind(("0.0.0.0", (bind_port + attempt - 49152) % EPHEMERAL_SPAN + 49152))
            break
        except OSError as exc:
            if attempt == EPHEMERAL_SPAN - 1:
                raise
            continue
    sock.setblocking(False)
    return sock


def m_port_loop(name: str, sock: socket.socket, stop_event: threading.Event) -> None:
    role = "user"
    local = sock.getsockname()
    print(f"[{role}:{name}] listening m-port on {local[0]}:{local[1]}")
    last_heartbeat = 0.0
    while not stop_event.is_set():
        readable, _, _ = select.select([sock], [], [], 0.5)
        if readable:
            try:
                data, addr = sock.recvfrom(4096)
                print(f"[{role}:{name}] recv m-port from {addr[0]}:{addr[1]} bytes={len(data)}")
            except BlockingIOError:
                pass
        now = time.time()
        if VERBOSE and (now - last_heartbeat >= 5.0):
            print(f"[{role}:{name}] alive m-port {local[0]}:{local[1]}")
            last_heartbeat = now
    print(f"[{role}:{name}] stopping m-port thread")


def c_port_loop(name: str, sock: socket.socket, stop_event: threading.Event) -> None:
    role = "user"
    local = sock.getsockname()
    print(f"[{role}:{name}] listening c-port on {local[0]}:{local[1]}")
    last_heartbeat = 0.0
    while not stop_event.is_set():
        readable, _, _ = select.select([sock], [], [], 0.5)
        if readable:
            try:
                data, addr = sock.recvfrom(4096)
                print(f"[{role}:{name}] recv c-port from {addr[0]}:{addr[1]} bytes={len(data)}")
            except BlockingIOError:
                pass
        now = time.time()
        if VERBOSE and (now - last_heartbeat >= 5.0):
            print(f"[{role}:{name}] alive c-port {local[0]}:{local[1]}")
            last_heartbeat = now
    print(f"[{role}:{name}] stopping c-port thread")


# ----------------- Helpers (above main) -----------------

def detect_local_ip(remote_ip: str) -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((remote_ip, 9))
        ip = s.getsockname()[0]
    finally:
        s.close()
    return ip


def select_stdin(timeout: float = 0.0) -> bool:
    r, _, _ = select.select([sys.stdin], [], [], timeout)
    return bool(r)


def send_manager_request(mgr_ip: str, mgr_logical_port: int, payload: Dict[str, Any], timeout: float = 2.5):
    dest_port = map_logical_to_os_port(mgr_logical_port)
    data = json.dumps(payload).encode("utf-8")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(data, (mgr_ip, dest_port))
        resp, _ = s.recvfrom(16384)
        return True, json.loads(resp.decode("utf-8"))
    except Exception as exc:
        return False, {"status": "FAILURE", "reason": str(exc)}
    finally:
        s.close()


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    global VERBOSE
    VERBOSE = bool(args.verbose)

    stop_event = threading.Event()

    def handle_sigint(signum, frame):
        print(f"[user:{args.name}] SIGINT received, shutting down...")
        stop_event.set()

    signal.signal(signal.SIGINT, handle_sigint)

    m_os_port = map_logical_to_os_port(args.m_port)
    c_os_port = map_logical_to_os_port(args.c_port)
    m_sock = create_udp_socket(m_os_port)
    c_sock = create_udp_socket(c_os_port)

    t_m = threading.Thread(target=m_port_loop, args=(args.name, m_sock, stop_event), daemon=True)
    t_c = threading.Thread(target=c_port_loop, args=(args.name, c_sock, stop_event), daemon=True)
    t_m.start()
    t_c.start()

    print(
        f"[user] args OK: name={args.name} mgr=({args.mgr_ip}:{args.mgr_port}) m-port={args.m_port} (os {m_os_port}) c-port={args.c_port} (os {c_os_port})"
    )

    # Register with manager
    try:
        local_ip = detect_local_ip(args.mgr_ip)
        reg_payload = {
            "cmd": "register-user",
            "name": args.name,
            "ip": local_ip,
            "m_port": args.m_port,
            "c_port": args.c_port,
        }
        ok, reply = send_manager_request(args.mgr_ip, args.mgr_port, reg_payload)
        print(f"[user:{args.name}] register reply: {reply}")
    except Exception as exc:
        print(f"[user:{args.name}] registration error: {exc}")

    # Stdin loop: configure-dss <dss-name> <n> <striping-unit>, deregister-user
    try:
        while not stop_event.is_set():
            time.sleep(0.1)
            if select_stdin(0.0):
                line = sys.stdin.readline()
                if not line:
                    continue
                parts = line.strip().split()
                if not parts:
                    continue
                cmd = parts[0]
                if cmd == "configure-dss" and len(parts) == 4:
                    payload = {
                        "cmd": "configure-dss",
                        "dss_name": parts[1],
                        "n": int(parts[2]),
                        "striping_unit": int(parts[3]),
                    }
                    ok, reply = send_manager_request(args.mgr_ip, args.mgr_port, payload)
                    print(f"[user:{args.name}] configure-dss reply: {reply}")
                elif cmd == "deregister-user":
                    payload = {"cmd": "deregister-user", "name": args.name}
                    ok, reply = send_manager_request(args.mgr_ip, args.mgr_port, payload)
                    print(f"[user:{args.name}] deregister reply: {reply}")
                    if isinstance(reply, dict) and reply.get("status") == "SUCCESS":
                        stop_event.set()
                else:
                    print(f"[user:{args.name}] unknown/invalid cmd: {line.strip()}")
    except KeyboardInterrupt:
        handle_sigint(None, None)

    stop_event.set()
    t_m.join(timeout=2.0)
    t_c.join(timeout=2.0)
    m_sock.close()
    c_sock.close()
    print(f"[user:{args.name}] shutdown complete")


if __name__ == "__main__":
    main()

