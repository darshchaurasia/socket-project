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
files: Dict[str, Dict[str, Any]] = {}  # dss_name -> {file_name -> {size, owner}}
read_operations: Dict[str, Dict[str, Any]] = {}  # dss_name -> {user_name -> {file_name, ...}}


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
    elif cmd == "ls":
        reply = handle_ls(msg, addr)
    elif cmd == "copy":
        reply = handle_copy(msg, addr)
    elif cmd == "copy-complete":
        reply = handle_copy_complete(msg, addr)
    elif cmd == "read":
        reply = handle_read(msg, addr)
    elif cmd == "read-complete":
        reply = handle_read_complete(msg, addr)
    elif cmd == "disk-failure":
        reply = handle_disk_failure(msg, addr)
    elif cmd == "recovery-complete":
        reply = handle_recovery_complete(msg, addr)
    elif cmd == "decommission-dss":
        reply = handle_decommission_dss(msg, addr)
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
        files[dss_name] = {}  # Initialize file storage for this DSS
        read_operations[dss_name] = {}  # Initialize read operations tracking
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


def handle_ls(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    with state_lock:
        if not dsss:
            return {"status": "FAILURE", "reason": "no DSSs configured"}
        
        result = []
        for dss_name, dss_info in dsss.items():
            dss_entry = {
                "dss_name": dss_name,
                "n": dss_info["n"],
                "striping_unit": dss_info["striping_unit"],
                "disks": dss_info["disks"],
                "files": []
            }
            
            # Add file information for this DSS
            if dss_name in files:
                for file_name, file_info in files[dss_name].items():
                    dss_entry["files"].append({
                        "file_name": file_name,
                        "file_size": file_info["size"],
                        "owner": file_info["owner"]
                    })
            
            result.append(dss_entry)
        
        print(f"[manager] ls request from {addr[0]}:{addr[1]} - returning {len(result)} DSSs")
        return {"status": "SUCCESS", "dsss": result}


def handle_copy(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    file_name = msg.get("file_name")
    file_size = msg.get("file_size")
    owner = msg.get("owner")
    
    with state_lock:
        if not file_name or not isinstance(file_size, int) or not owner:
            return {"status": "FAILURE", "reason": "missing/invalid fields"}
        
        if not dsss:
            return {"status": "FAILURE", "reason": "no DSSs configured"}
        
        # Select a DSS for the user to store the file
        # For simplicity, select the first available DSS
        selected_dss = None
        for dss_name in dsss.keys():
            selected_dss = dss_name
            break
        
        if not selected_dss:
            return {"status": "FAILURE", "reason": "no DSS available"}
        
        dss_info = dsss[selected_dss]
        disk_info = []
        
        # Build disk information for the selected DSS
        for disk_name in dss_info["disks"]:
            disk_data = disks[disk_name]
            disk_info.append({
                "disk_name": disk_name,
                "ip": disk_data["ip"],
                "c_port": disk_data["c_port"]
            })
        
        print(f"[manager] copy request from {owner} for {file_name} ({file_size} bytes) -> DSS {selected_dss}")
        return {
            "status": "SUCCESS",
            "dss_name": selected_dss,
            "n": dss_info["n"],
            "striping_unit": dss_info["striping_unit"],
            "disks": disk_info
        }


def handle_copy_complete(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    dss_name = msg.get("dss_name")
    file_name = msg.get("file_name")
    file_size = msg.get("file_size")
    owner = msg.get("owner")
    
    with state_lock:
        if not dss_name or not file_name or not isinstance(file_size, int) or not owner:
            return {"status": "FAILURE", "reason": "missing/invalid fields"}
        
        if dss_name not in files:
            return {"status": "FAILURE", "reason": "DSS not found"}
        
        # Add file to DSS directory
        files[dss_name][file_name] = {"size": file_size, "owner": owner}
        print(f"[manager] copy-complete: {file_name} ({file_size} bytes) by {owner} on DSS {dss_name}")
        return {"status": "SUCCESS"}


def handle_read(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    dss_name = msg.get("dss_name")
    file_name = msg.get("file_name")
    user_name = msg.get("user_name")
    
    with state_lock:
        if not dss_name or not file_name or not user_name:
            return {"status": "FAILURE", "reason": "missing fields"}
        
        if dss_name not in dsss:
            return {"status": "FAILURE", "reason": "DSS not found"}
        
        if dss_name not in files or file_name not in files[dss_name]:
            return {"status": "FAILURE", "reason": "file not found"}
        
        file_info = files[dss_name][file_name]
        if file_info["owner"] != user_name:
            return {"status": "FAILURE", "reason": "not file owner"}
        
        # Check if this user has read operations in progress
        if dss_name in read_operations and user_name in read_operations[dss_name]:
            return {"status": "FAILURE", "reason": "read operations in progress"}
        
        # Track this read operation
        if dss_name not in read_operations:
            read_operations[dss_name] = {}
        read_operations[dss_name][user_name] = {"file_name": file_name}
        
        dss_info = dsss[dss_name]
        disk_info = []
        
        # Build disk information for the DSS
        for disk_name in dss_info["disks"]:
            disk_data = disks[disk_name]
            disk_info.append({
                "disk_name": disk_name,
                "ip": disk_data["ip"],
                "c_port": disk_data["c_port"]
            })
        
        print(f"[manager] read request from {user_name} for {file_name} on DSS {dss_name}")
        return {
            "status": "SUCCESS",
            "file_size": file_info["size"],
            "dss_name": dss_name,
            "n": dss_info["n"],
            "striping_unit": dss_info["striping_unit"],
            "disks": disk_info
        }


def handle_read_complete(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    dss_name = msg.get("dss_name")
    user_name = msg.get("user_name")
    
    with state_lock:
        if not dss_name or not user_name:
            return {"status": "FAILURE", "reason": "missing fields"}
        
        if dss_name not in read_operations or user_name not in read_operations[dss_name]:
            return {"status": "FAILURE", "reason": "read operation not found"}
        
        # Remove the read operation
        del read_operations[dss_name][user_name]
        if not read_operations[dss_name]:
            del read_operations[dss_name]
        
        print(f"[manager] read-complete: {user_name} finished reading from DSS {dss_name}")
        return {"status": "SUCCESS"}


def handle_disk_failure(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    dss_name = msg.get("dss_name")
    
    with state_lock:
        if not dss_name:
            return {"status": "FAILURE", "reason": "missing dss_name"}
        
        if dss_name not in dsss:
            return {"status": "FAILURE", "reason": "DSS not found"}
        
        # Disk failure is allowed even during read operations
        # (This simulates a real disk failure scenario)
        
        dss_info = dsss[dss_name]
        disk_info = []
        
        # Build disk information for the DSS
        for disk_name in dss_info["disks"]:
            disk_data = disks[disk_name]
            disk_info.append({
                "disk_name": disk_name,
                "ip": disk_data["ip"],
                "c_port": disk_data["c_port"]
            })
        
        print(f"[manager] disk-failure request for DSS {dss_name}")
        return {
            "status": "SUCCESS",
            "dss_name": dss_name,
            "n": dss_info["n"],
            "striping_unit": dss_info["striping_unit"],
            "disks": disk_info
        }


def handle_recovery_complete(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    dss_name = msg.get("dss_name")
    
    with state_lock:
        if not dss_name:
            return {"status": "FAILURE", "reason": "missing dss_name"}
        
        if dss_name not in dsss:
            return {"status": "FAILURE", "reason": "DSS not found"}
        
        # Clear any pending read operations after recovery
        if dss_name in read_operations:
            del read_operations[dss_name]
        
        print(f"[manager] recovery-complete: DSS {dss_name} recovered from disk failure")
        return {"status": "SUCCESS"}


def handle_decommission_dss(msg: Dict[str, Any], addr: Tuple[str, int]) -> Dict[str, Any]:
    dss_name = msg.get("dss_name")
    
    with state_lock:
        if not dss_name:
            return {"status": "FAILURE", "reason": "missing dss_name"}
        
        if dss_name not in dsss:
            return {"status": "FAILURE", "reason": "DSS not found"}
        
        dss_info = dsss[dss_name]
        disk_info = []
        
        # Build disk information for the DSS
        for disk_name in dss_info["disks"]:
            disk_data = disks[disk_name]
            disk_info.append({
                "disk_name": disk_name,
                "ip": disk_data["ip"],
                "c_port": disk_data["c_port"]
            })
        
        print(f"[manager] decommission-dss request for DSS {dss_name}")
        return {
            "status": "SUCCESS",
            "dss_name": dss_name,
            "n": dss_info["n"],
            "striping_unit": dss_info["striping_unit"],
            "disks": disk_info
        }


if __name__ == "__main__":
    main()

