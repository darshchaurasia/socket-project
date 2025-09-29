import argparse
import select
import signal
import socket
import threading
import time
import json
import random
from typing import Dict, Any, Tuple
from common.config import validate_port, GROUP_NUMBER, PORT_MIN, PORT_MAX, map_logical_to_os_port, EPHEMERAL_SPAN


VERBOSE = False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="manager",
        description=f"Manager process (Group {GROUP_NUMBER}) — allowed ports {PORT_MIN}-{PORT_MAX}",
    )
    parser.add_argument(
        "--port",
        required=True,
        type=validate_port,
        help=f"Manager UDP port in {PORT_MIN}-{PORT_MAX}",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose heartbeat logs",
    )
    return parser


def create_udp_socket(bind_port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    # Bind exactly to the mapped OS port so peers can reach us deterministically
    sock.bind(("0.0.0.0", bind_port))
    sock.setblocking(False)
    return sock


def m_port_loop(sock: socket.socket, stop_event: threading.Event) -> None:
    role = "manager"
    local_addr = sock.getsockname()
    print(f"[{role}] listening m-port on {local_addr[0]}:{local_addr[1]}")
    last_heartbeat = 0.0
    while not stop_event.is_set():
        readable, _, _ = select.select([sock], [], [], 0.5)
        if readable:
            try:
                data, addr = sock.recvfrom(16384)
                handle_message(sock, data, addr)
            except BlockingIOError:
                pass
        now = time.time()
        if VERBOSE and (now - last_heartbeat >= 5.0):
            print(f"[{role}] alive m-port {local_addr[0]}:{local_addr[1]}")
            last_heartbeat = now
    print(f"[{role}] stopping m-port thread")


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    global VERBOSE
    VERBOSE = bool(args.verbose)

    stop_event = threading.Event()

    def handle_sigint(signum, frame):
        print("[manager] SIGINT received, shutting down...")
        stop_event.set()

    signal.signal(signal.SIGINT, handle_sigint)

    os_port = map_logical_to_os_port(args.port)
    m_sock = create_udp_socket(os_port)
    m_thread = threading.Thread(target=m_port_loop, args=(m_sock, stop_event), daemon=True)
    m_thread.start()

    print(f"[manager] args OK: logical-port={args.port} os-bind={os_port} (Group {GROUP_NUMBER})")

    try:
        while not stop_event.is_set():
            time.sleep(0.2)
    except KeyboardInterrupt:
        handle_sigint(None, None)

    stop_event.set()
    m_thread.join(timeout=2.0)
    m_sock.close()
    print("[manager] shutdown complete")


# -------------------- Manager State and Protocol --------------------

state_lock = threading.RLock()
users: Dict[str, Dict[str, Any]] = {}
disks: Dict[str, Dict[str, Any]] = {}
dsss: Dict[str, Dict[str, Any]] = {}


def send_reply(sock: socket.socket, addr: Tuple[str, int], payload: Dict[str, Any]) -> None:
    try:
        sock.sendto(json.dumps(payload).encode("utf-8"), addr)
    except Exception as exc:
        print(f"[manager] send error to {addr}: {exc}")


def handle_message(sock: socket.socket, data: bytes, addr: Tuple[str, int]) -> None:
    now = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    try:
        msg = json.loads(data.decode("utf-8"))
    except Exception as exc:
        print(f"[manager] {now} invalid json from {addr}: {exc}")
        return

    cmd = msg.get("cmd")
    if not cmd:
        print(f"[manager] {now} missing cmd from {addr}")
        return

    if cmd == "register-user":
        reply = handle_register_user(msg, addr)
    elif cmd == "register-disk":
        reply = handle_register_disk(msg, addr)
    elif cmd == "configure-dss":
        reply = handle_configure_dss(msg, addr)
    elif cmd == "deregister-user":
        reply = handle_deregister_user(msg, addr)
    elif cmd == "deregister-disk":
        reply = handle_deregister_disk(msg, addr)
    else:
        reply = {"status": "FAILURE", "reason": f"unknown cmd {cmd}"}

    send_reply(sock, addr, reply)


def handle_register_user(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    name = msg.get("name")
    ip = msg.get("ip")
    m_port = msg.get("m_port")
    c_port = msg.get("c_port")
    with state_lock:
        if not name or not ip or m_port is None or c_port is None:
            return {"status": "FAILURE", "reason": "missing fields"}
        if name in users:
            return {"status": "FAILURE", "reason": "duplicate user"}
        # Ensure unique ports per-process across users and disks
        for u in users.values():
            if u["m_port"] == m_port or u["c_port"] == c_port:
                return {"status": "FAILURE", "reason": "port already in use"}
        for d in disks.values():
            if d["m_port"] == m_port or d["c_port"] == c_port:
                return {"status": "FAILURE", "reason": "port already in use"}
        users[name] = {"ip": ip, "m_port": m_port, "c_port": c_port}
        print(f"[manager] registered user {name} @ {ip} m={m_port} c={c_port}")
        return {"status": "SUCCESS"}


def handle_register_disk(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    name = msg.get("name")
    ip = msg.get("ip")
    m_port = msg.get("m_port")
    c_port = msg.get("c_port")
    with state_lock:
        if not name or not ip or m_port is None or c_port is None:
            return {"status": "FAILURE", "reason": "missing fields"}
        if name in disks:
            return {"status": "FAILURE", "reason": "duplicate disk"}
        for u in users.values():
            if u["m_port"] == m_port or u["c_port"] == c_port:
                return {"status": "FAILURE", "reason": "port already in use"}
        for d in disks.values():
            if d["m_port"] == m_port or d["c_port"] == c_port:
                return {"status": "FAILURE", "reason": "port already in use"}
        disks[name] = {"ip": ip, "m_port": m_port, "c_port": c_port, "state": "Free", "dss": None}
        print(f"[manager] registered disk {name} @ {ip} m={m_port} c={c_port} state=Free")
        return {"status": "SUCCESS"}


def handle_configure_dss(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    dss_name = msg.get("dss_name")
    n = msg.get("n")
    striping_unit = msg.get("striping_unit")
    with state_lock:
        if not dss_name or not isinstance(n, int) or not isinstance(striping_unit, int):
            return {"status": "FAILURE", "reason": "missing/invalid fields"}
        if n < 3:
            return {"status": "FAILURE", "reason": "n must be >=3"}
        # striping-unit must be power of two between 128 and 1MB
        if striping_unit < 128 or striping_unit > 1024 * 1024 or (striping_unit & (striping_unit - 1)) != 0:
            return {"status": "FAILURE", "reason": "invalid striping-unit"}
        if dss_name in dsss:
            return {"status": "FAILURE", "reason": "DSS already exists"}
        free_disks = [name for name, info in disks.items() if info.get("state") == "Free"]
        if len(free_disks) < n:
            return {"status": "FAILURE", "reason": "insufficient free disks"}
        chosen = random.sample(free_disks, n)
        for idx, dn in enumerate(chosen):
            disks[dn]["state"] = "InDSS"
            disks[dn]["dss"] = dss_name
        dsss[dss_name] = {"n": n, "striping_unit": striping_unit, "disks": chosen}
        print(f"[manager] configured DSS {dss_name} n={n} su={striping_unit} disks={chosen}")
        return {"status": "SUCCESS", "dss_name": dss_name, "n": n, "striping_unit": striping_unit, "disks": chosen}


def handle_deregister_user(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    name = msg.get("name")
    with state_lock:
        if name not in users:
            return {"status": "FAILURE", "reason": "user not found"}
        del users[name]
        print(f"[manager] deregistered user {name}")
        return {"status": "SUCCESS"}


def handle_deregister_disk(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    name = msg.get("name")
    with state_lock:
        info = disks.get(name)
        if not info:
            return {"status": "FAILURE", "reason": "disk not found"}
        if info.get("state") == "InDSS":
            return {"status": "FAILURE", "reason": "disk InDSS"}
        del disks[name]
        print(f"[manager] deregistered disk {name}")
        return {"status": "SUCCESS"}


if __name__ == "__main__":
    main()

