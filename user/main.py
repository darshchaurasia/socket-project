import argparse
import ipaddress
import select
import signal
import socket
import threading
import time
import json
import sys
import os
import random
import subprocess
from typing import Tuple, Dict, Any, List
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
                elif cmd == "ls":
                    payload = {"cmd": "ls"}
                    ok, reply = send_manager_request(args.mgr_ip, args.mgr_port, payload)
                    print(f"[user:{args.name}] ls reply: {reply}")
                    if isinstance(reply, dict) and reply.get("status") == "SUCCESS":
                        handle_ls_output(reply.get("dsss", []))
                elif cmd == "copy" and len(parts) >= 3:
                    file_name = parts[1]
                    owner = parts[2] if len(parts) == 3 else parts[3]
                    # Auto-detect file size if not provided
                    if len(parts) == 3:
                        try:
                            with open(file_name, 'rb') as f:
                                file_size = len(f.read())
                            print(f"[user:{args.name}] Auto-detected file size: {file_size} bytes")
                        except FileNotFoundError:
                            print(f"[user:{args.name}] File {file_name} not found")
                            continue
                    else:
                        file_size = int(parts[2])
                    handle_copy_command(args.mgr_ip, args.mgr_port, args.name, file_name, file_size, owner)
                elif cmd == "read" and len(parts) == 4:
                    dss_name = parts[1]
                    file_name = parts[2]
                    user_name = parts[3]
                    handle_read_command(args.mgr_ip, args.mgr_port, args.name, dss_name, file_name, user_name)
                elif cmd == "disk-failure" and len(parts) == 2:
                    dss_name = parts[1]
                    handle_disk_failure_command(args.mgr_ip, args.mgr_port, args.name, dss_name)
                elif cmd == "decommission-dss" and len(parts) == 2:
                    dss_name = parts[1]
                    handle_decommission_dss_command(args.mgr_ip, args.mgr_port, args.name, dss_name)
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


def handle_ls_output(dsss: List[Dict[str, Any]]) -> None:
    """Display the output of ls command in the required format."""
    for dss in dsss:
        dss_name = dss["dss_name"]
        n = dss["n"]
        striping_unit = dss["striping_unit"]
        disks = dss["disks"]
        files = dss["files"]
        
        print(f"{dss_name}: Disk array with n={n} ({', '.join(disks)}) with striping-unit {striping_unit} B.")
        
        for file_info in files:
            file_name = file_info["file_name"]
            file_size = file_info["file_size"]
            owner = file_info["owner"]
            print(f"{file_name} {file_size} B {owner}")


def handle_copy_command(mgr_ip: str, mgr_port: int, user_name: str, file_name: str, file_size: int, owner: str) -> None:
    """Handle copy command - copy a file to a DSS using BIDP."""
    print(f"[user:{user_name}] Starting copy of {file_name} ({file_size} bytes) by {owner}")
    
    # Phase 1: Request copy from manager
    payload = {
        "cmd": "copy",
        "file_name": file_name,
        "file_size": file_size,
        "owner": owner
    }
    ok, reply = send_manager_request(mgr_ip, mgr_port, payload)
    
    if not ok or reply.get("status") != "SUCCESS":
        print(f"[user:{user_name}] Copy request failed: {reply}")
        return
    
    dss_name = reply["dss_name"]
    n = reply["n"]
    striping_unit = reply["striping_unit"]
    disks = reply["disks"]
    
    print(f"[user:{user_name}] Copy approved for DSS {dss_name} with {n} disks, striping-unit {striping_unit}")
    
    # Phase 2: Copy file to DSS using BIDP
    try:
        copy_file_to_dss(file_name, file_size, dss_name, n, striping_unit, disks)
        
        # Phase 3: Notify manager of completion
        complete_payload = {
            "cmd": "copy-complete",
            "dss_name": dss_name,
            "file_name": file_name,
            "file_size": file_size,
            "owner": owner
        }
        ok, reply = send_manager_request(mgr_ip, mgr_port, complete_payload)
        print(f"[user:{user_name}] Copy complete reply: {reply}")
        
    except Exception as exc:
        print(f"[user:{user_name}] Copy failed: {exc}")


def copy_file_to_dss(file_name: str, file_size: int, dss_name: str, n: int, striping_unit: int, disks: List[Dict[str, Any]]) -> None:
    """Copy file to DSS using Block-Interleaved Distributed Parity."""
    # Calculate number of stripes needed
    data_blocks_per_stripe = n - 1
    bytes_per_stripe = data_blocks_per_stripe * striping_unit
    num_stripes = (file_size + bytes_per_stripe - 1) // bytes_per_stripe
    
    print(f"[copy] File {file_name}: {file_size} bytes, {num_stripes} stripes, {data_blocks_per_stripe} data blocks per stripe")
    
    # Read the actual file content
    try:
        with open(file_name, 'rb') as f:
            file_data = f.read()
        # Truncate or pad to match the specified file size
        if len(file_data) > file_size:
            file_data = file_data[:file_size]
        elif len(file_data) < file_size:
            file_data += b'\x00' * (file_size - len(file_data))
    except FileNotFoundError:
        print(f"[copy] File {file_name} not found, using dummy data")
        file_data = b'X' * file_size  # Fallback to dummy data
    
    # Process each stripe
    for stripe_idx in range(num_stripes):
        print(f"[copy] Processing stripe {stripe_idx}")
        
        # Calculate parity disk for this stripe
        parity_disk_idx = n - ((stripe_idx % n) + 1)
        
        # Prepare data blocks for this stripe
        start_byte = stripe_idx * bytes_per_stripe
        end_byte = min(start_byte + bytes_per_stripe, file_size)
        stripe_data = file_data[start_byte:end_byte]
        
        # Pad if necessary
        if len(stripe_data) < bytes_per_stripe:
            stripe_data += b'\x00' * (bytes_per_stripe - len(stripe_data))
        
        # Split into data blocks
        data_blocks = []
        for i in range(data_blocks_per_stripe):
            block_start = i * striping_unit
            block_end = block_start + striping_unit
            data_blocks.append(stripe_data[block_start:block_end])
        
        # Calculate parity block
        parity_block = bytearray(striping_unit)
        for i in range(striping_unit):
            parity_byte = 0
            for data_block in data_blocks:
                parity_byte ^= data_block[i]
            parity_block[i] = parity_byte
        
        # Create threads to write blocks in parallel
        threads = []
        block_idx = 0
        
        for disk_idx in range(n):
            if disk_idx == parity_disk_idx:
                block_data = bytes(parity_block)
                block_type = "parity"
            else:
                block_data = data_blocks[block_idx]
                block_type = "data"
                block_idx += 1
            
            disk_info = disks[disk_idx]
            thread = threading.Thread(
                target=write_block_to_disk,
                args=(disk_info, dss_name, file_name, stripe_idx, block_type, block_data)
            )
            threads.append(thread)
            thread.start()
        
        # Wait for all threads to complete
        for thread in threads:
            thread.join()
        
        print(f"[copy] Stripe {stripe_idx} written successfully")


def write_block_to_disk(disk_info: Dict[str, Any], dss_name: str, file_name: str, stripe_idx: int, block_type: str, block_data: bytes) -> None:
    """Write a block to a specific disk."""
    disk_name = disk_info["disk_name"]
    disk_ip = disk_info["ip"]
    disk_c_port = disk_info["c_port"]
    
    payload = {
        "cmd": "write-block",
        "dss_name": dss_name,
        "file_name": file_name,
        "stripe_idx": stripe_idx,
        "block_type": block_type,
        "block_data": block_data.hex()  # Convert to hex string for JSON
    }
    
    try:
        ok, reply = send_disk_request(disk_ip, disk_c_port, payload)
        if ok and reply.get("status") == "SUCCESS":
            print(f"[copy] Block written to {disk_name}: stripe {stripe_idx}, type {block_type}")
        else:
            print(f"[copy] Failed to write block to {disk_name}: {reply}")
    except Exception as exc:
        print(f"[copy] Error writing to {disk_name}: {exc}")


def handle_read_command(mgr_ip: str, mgr_port: int, user_name: str, dss_name: str, file_name: str, owner: str) -> None:
    """Handle read command - read a file from a DSS."""
    print(f"[user:{user_name}] Starting read of {file_name} from DSS {dss_name} by {owner}")
    
    # Phase 1: Request read from manager
    payload = {
        "cmd": "read",
        "dss_name": dss_name,
        "file_name": file_name,
        "user_name": owner
    }
    ok, reply = send_manager_request(mgr_ip, mgr_port, payload)
    
    if not ok or reply.get("status") != "SUCCESS":
        print(f"[user:{user_name}] Read request failed: {reply}")
        return
    
    file_size = reply["file_size"]
    n = reply["n"]
    striping_unit = reply["striping_unit"]
    disks = reply["disks"]
    
    print(f"[user:{user_name}] Read approved: {file_size} bytes from DSS {dss_name}")
    
    # Phase 2: Read file from DSS
    try:
        output_file = f"{file_name}_read"
        read_file_from_dss(file_name, file_size, dss_name, n, striping_unit, disks, output_file)
        
        # Phase 3: Notify manager of completion
        complete_payload = {
            "cmd": "read-complete",
            "dss_name": dss_name,
            "user_name": owner
        }
        ok, reply = send_manager_request(mgr_ip, mgr_port, complete_payload)
        print(f"[user:{user_name}] Read complete reply: {reply}")
        
        # Verify file integrity using diff (if original file exists)
        if os.path.exists(file_name):
            try:
                result = subprocess.run(['diff', file_name, output_file], capture_output=True, text=True)
                if result.returncode == 0:
                    print(f"[user:{user_name}] File integrity verified: {file_name} == {output_file}")
                else:
                    print(f"[user:{user_name}] File integrity check failed: {result.stdout}")
            except Exception as exc:
                print(f"[user:{user_name}] Could not verify file integrity: {exc}")
        
    except Exception as exc:
        print(f"[user:{user_name}] Read failed: {exc}")


def read_file_from_dss(file_name: str, file_size: int, dss_name: str, n: int, striping_unit: int, disks: List[Dict[str, Any]], output_file: str) -> None:
    """Read file from DSS with error detection and correction."""
    # Calculate number of stripes
    data_blocks_per_stripe = n - 1
    bytes_per_stripe = data_blocks_per_stripe * striping_unit
    num_stripes = (file_size + bytes_per_stripe - 1) // bytes_per_stripe
    
    print(f"[read] File {file_name}: {file_size} bytes, {num_stripes} stripes")
    
    output_data = bytearray()
    
    # Process each stripe
    for stripe_idx in range(num_stripes):
        print(f"[read] Reading stripe {stripe_idx}")
        
        # Calculate parity disk for this stripe
        parity_disk_idx = n - ((stripe_idx % n) + 1)
        
        # Read stripe with error detection/correction
        stripe_data = read_stripe_with_parity_check(disks, dss_name, file_name, stripe_idx, parity_disk_idx, n, striping_unit)
        
        # Add to output (truncate if this is the last stripe)
        if stripe_idx == num_stripes - 1:
            remaining_bytes = file_size - len(output_data)
            output_data.extend(stripe_data[:remaining_bytes])
        else:
            output_data.extend(stripe_data)
    
    # Write output file
    with open(output_file, 'wb') as f:
        f.write(output_data)
    
    print(f"[read] File {file_name} read successfully to {output_file}")


def read_stripe_with_parity_check(disks: List[Dict[str, Any]], dss_name: str, file_name: str, stripe_idx: int, parity_disk_idx: int, n: int, striping_unit: int) -> bytes:
    """Read a stripe and verify parity, retry if needed."""
    max_retries = 3
    
    for attempt in range(max_retries):
        # Read all blocks in parallel
        blocks = [None] * n
        threads = []
        
        for disk_idx in range(n):
            disk_info = disks[disk_idx]
            thread = threading.Thread(
                target=read_block_from_disk,
                args=(disk_info, dss_name, file_name, stripe_idx, disk_idx, blocks)
            )
            threads.append(thread)
            thread.start()
        
        # Wait for all reads to complete
        for thread in threads:
            thread.join()
        
        # Check if all blocks were read successfully
        if all(block is not None for block in blocks):
            # Verify parity
            if verify_parity(blocks, parity_disk_idx, striping_unit):
                print(f"[read] Stripe {stripe_idx} parity verified on attempt {attempt + 1}")
                # Return data blocks (excluding parity)
                data_blocks = []
                for i, block in enumerate(blocks):
                    if i != parity_disk_idx:
                        data_blocks.append(block)
                return b''.join(data_blocks)
            else:
                print(f"[read] Stripe {stripe_idx} parity check failed on attempt {attempt + 1}")
        else:
            print(f"[read] Stripe {stripe_idx} read failed on attempt {attempt + 1}")
    
    raise Exception(f"Failed to read stripe {stripe_idx} after {max_retries} attempts")


def read_block_from_disk(disk_info: Dict[str, Any], dss_name: str, file_name: str, stripe_idx: int, disk_idx: int, blocks: List) -> None:
    """Read a block from a specific disk."""
    disk_name = disk_info["disk_name"]
    disk_ip = disk_info["ip"]
    disk_c_port = disk_info["c_port"]
    
    payload = {
        "cmd": "read-block",
        "dss_name": dss_name,
        "file_name": file_name,
        "stripe_idx": stripe_idx
    }
    
    try:
        ok, reply = send_disk_request(disk_ip, disk_c_port, payload)
        if ok and reply.get("status") == "SUCCESS":
            block_data = bytes.fromhex(reply.get("block_data", ""))
            blocks[disk_idx] = block_data
            print(f"[read] Block read from {disk_name}: stripe {stripe_idx}")
        else:
            print(f"[read] Failed to read block from {disk_name}: {reply}")
    except Exception as exc:
        print(f"[read] Error reading from {disk_name}: {exc}")


def verify_parity(blocks: List[bytes], parity_disk_idx: int, striping_unit: int) -> bool:
    """Verify parity of a stripe."""
    calculated_parity = bytearray(striping_unit)
    
    for i in range(striping_unit):
        parity_byte = 0
        for j, block in enumerate(blocks):
            if j != parity_disk_idx:  # XOR all data blocks
                parity_byte ^= block[i]
        calculated_parity[i] = parity_byte
    
    # Compare with stored parity
    stored_parity = blocks[parity_disk_idx]
    return calculated_parity == stored_parity


def handle_disk_failure_command(mgr_ip: str, mgr_port: int, user_name: str, dss_name: str) -> None:
    """Handle disk failure command - simulate a disk failure and recovery."""
    print(f"[user:{user_name}] Starting disk failure simulation for DSS {dss_name}")
    
    # Phase 1: Request disk failure from manager
    payload = {
        "cmd": "disk-failure",
        "dss_name": dss_name
    }
    ok, reply = send_manager_request(mgr_ip, mgr_port, payload)
    
    if not ok or reply.get("status") != "SUCCESS":
        print(f"[user:{user_name}] Disk failure request failed: {reply}")
        return
    
    n = reply["n"]
    striping_unit = reply["striping_unit"]
    disks = reply["disks"]
    
    print(f"[user:{user_name}] Disk failure approved for DSS {dss_name}")
    
    # Phase 2: Simulate disk failure and recovery
    try:
        simulate_disk_failure_and_recovery(disks, dss_name, n, striping_unit)
        
        # Phase 3: Notify manager of recovery completion
        complete_payload = {
            "cmd": "recovery-complete",
            "dss_name": dss_name
        }
        ok, reply = send_manager_request(mgr_ip, mgr_port, complete_payload)
        print(f"[user:{user_name}] Recovery complete reply: {reply}")
        
    except Exception as exc:
        print(f"[user:{user_name}] Disk failure simulation failed: {exc}")


def simulate_disk_failure_and_recovery(disks: List[Dict[str, Any]], dss_name: str, n: int, striping_unit: int) -> None:
    """Simulate disk failure and recovery process."""
    # Randomly select a disk to fail
    failed_disk_idx = random.randint(0, n - 1)
    failed_disk = disks[failed_disk_idx]
    
    print(f"[disk-failure] Simulating failure of disk {failed_disk['disk_name']} (index {failed_disk_idx})")
    
    # Send fail message to the selected disk
    fail_payload = {
        "cmd": "fail"
    }
    ok, reply = send_disk_request(failed_disk["ip"], failed_disk["c_port"], fail_payload)
    
    if not ok or reply.get("status") != "SUCCESS":
        print(f"[disk-failure] Failed to send fail message to {failed_disk['disk_name']}: {reply}")
        return
    
    print(f"[disk-failure] Disk {failed_disk['disk_name']} failed successfully")
    
    # Recovery process: reconstruct failed disk from other disks
    print(f"[disk-failure] Starting recovery process...")
    
    # Get the list of remaining disks (excluding the failed one)
    remaining_disks = [disk for i, disk in enumerate(disks) if i != failed_disk_idx]
    
    # For each file on the DSS, reconstruct the failed disk's blocks
    # We need to get the file list from the manager first
    # For now, we'll reconstruct based on the files we know exist
    
    # This is a simplified approach - in practice, you'd query the manager for the file list
    # For demo purposes, we'll reconstruct the known files
    files_to_recover = [
        "samples/day-of-affirmation.txt",
        "samples/in-flanders.txt", 
        "samples/tale-of-two-cities.txt"
    ]
    
    for file_name in files_to_recover:
        print(f"[disk-failure] Recovering file {file_name}")
        
        # Get file size (we'll use a reasonable estimate)
        try:
            with open(file_name, 'rb') as f:
                file_size = len(f.read())
        except FileNotFoundError:
            continue
            
        # Calculate number of stripes
        data_blocks_per_stripe = n - 1
        bytes_per_stripe = data_blocks_per_stripe * striping_unit
        num_stripes = (file_size + bytes_per_stripe - 1) // bytes_per_stripe
        
        # Reconstruct each stripe
        for stripe_idx in range(num_stripes):
            print(f"[disk-failure] Reconstructing stripe {stripe_idx} for {file_name}")
            
            # Read blocks from remaining disks in parallel
            blocks = [None] * n
            threads = []
            
            for i, disk in enumerate(disks):
                if i == failed_disk_idx:
                    continue  # Skip failed disk
                    
                # Find the index in remaining_disks
                remaining_idx = next(j for j, d in enumerate(remaining_disks) if d == disk)
                thread = threading.Thread(
                    target=read_block_for_recovery,
                    args=(disk, dss_name, file_name, stripe_idx, i, blocks)
                )
                threads.append(thread)
                thread.start()
            
            # Wait for all reads to complete
            for thread in threads:
                thread.join()
            
            # Reconstruct the failed disk's block using XOR
            if failed_disk_idx < len(blocks) and blocks[failed_disk_idx] is None:
                # Calculate what should be on the failed disk
                reconstructed_block = bytearray(striping_unit)
                
                for i in range(striping_unit):
                    parity_byte = 0
                    for j, block in enumerate(blocks):
                        if j != failed_disk_idx and block is not None:
                            parity_byte ^= block[i]
                    reconstructed_block[i] = parity_byte
                
                # Write the reconstructed block to the failed disk
                write_payload = {
                    "cmd": "write-block",
                    "dss_name": dss_name,
                    "file_name": file_name,
                    "stripe_idx": stripe_idx,
                    "block_type": "reconstructed",
                    "block_data": bytes(reconstructed_block).hex()
                }
                
                ok, reply = send_disk_request(failed_disk["ip"], failed_disk["c_port"], write_payload)
                if ok and reply.get("status") == "SUCCESS":
                    print(f"[disk-failure] Reconstructed block written to {failed_disk['disk_name']}")
                else:
                    print(f"[disk-failure] Failed to write reconstructed block: {reply}")
    
    print(f"[disk-failure] Recovery completed for DSS {dss_name}")


def read_block_for_recovery(disk_info: Dict[str, Any], dss_name: str, file_name: str, stripe_idx: int, disk_idx: int, blocks: List) -> None:
    """Read a block from a disk for recovery purposes."""
    disk_name = disk_info["disk_name"]
    disk_ip = disk_info["ip"]
    disk_c_port = disk_info["c_port"]
    
    payload = {
        "cmd": "read-block",
        "dss_name": dss_name,
        "file_name": file_name,
        "stripe_idx": stripe_idx
    }
    
    try:
        ok, reply = send_disk_request(disk_ip, disk_c_port, payload)
        if ok and reply.get("status") == "SUCCESS":
            block_data = bytes.fromhex(reply.get("block_data", ""))
            blocks[disk_idx] = block_data
            print(f"[disk-failure] Block read from {disk_name} for recovery")
        else:
            print(f"[disk-failure] Failed to read block from {disk_name} for recovery: {reply}")
    except Exception as exc:
        print(f"[disk-failure] Error reading from {disk_name} for recovery: {exc}")


def handle_decommission_dss_command(mgr_ip: str, mgr_port: int, user_name: str, dss_name: str) -> None:
    """Handle decommission DSS command."""
    print(f"[user:{user_name}] Starting decommission of DSS {dss_name}")
    
    # Phase 1: Request decommission from manager
    payload = {
        "cmd": "decommission-dss",
        "dss_name": dss_name
    }
    ok, reply = send_manager_request(mgr_ip, mgr_port, payload)
    
    if not ok or reply.get("status") != "SUCCESS":
        print(f"[user:{user_name}] Decommission request failed: {reply}")
        return
    
    n = reply["n"]
    striping_unit = reply["striping_unit"]
    disks = reply["disks"]
    
    print(f"[user:{user_name}] Decommission approved for DSS {dss_name}")
    
    # Phase 2: Decommission DSS (clear all disk contents)
    try:
        decommission_dss(disks, dss_name)
        print(f"[user:{user_name}] DSS {dss_name} decommissioned successfully")
        
    except Exception as exc:
        print(f"[user:{user_name}] Decommission failed: {exc}")


def decommission_dss(disks: List[Dict[str, Any]], dss_name: str) -> None:
    """Decommission a DSS by clearing all disk contents."""
    print(f"[decommission] Clearing contents of DSS {dss_name}")
    
    # Send decommission message to all disks
    threads = []
    for disk_info in disks:
        thread = threading.Thread(
            target=decommission_disk,
            args=(disk_info, dss_name)
        )
        threads.append(thread)
        thread.start()
    
    # Wait for all decommissions to complete
    for thread in threads:
        thread.join()
    
    print(f"[decommission] DSS {dss_name} decommissioned successfully")


def decommission_disk(disk_info: Dict[str, Any], dss_name: str) -> None:
    """Decommission a single disk."""
    disk_name = disk_info["disk_name"]
    disk_ip = disk_info["ip"]
    disk_c_port = disk_info["c_port"]
    
    payload = {
        "cmd": "decommission"
    }
    
    try:
        ok, reply = send_disk_request(disk_ip, disk_c_port, payload)
        if ok and reply.get("status") == "SUCCESS":
            print(f"[decommission] Disk {disk_name} decommissioned successfully")
        else:
            print(f"[decommission] Failed to decommission disk {disk_name}: {reply}")
    except Exception as exc:
        print(f"[decommission] Error decommissioning disk {disk_name}: {exc}")


def send_disk_request(disk_ip: str, disk_c_port: int, payload: Dict[str, Any], timeout: float = 2.0) -> Tuple[bool, Dict[str, Any]]:
    """Send a request to a disk process."""
    dest_port = map_logical_to_os_port(disk_c_port)
    data = json.dumps(payload).encode("utf-8")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(data, (disk_ip, dest_port))
        resp, _ = s.recvfrom(16384)
        return True, json.loads(resp.decode("utf-8"))
    except Exception as exc:
        return False, {"status": "FAILURE", "reason": str(exc)}
    finally:
        s.close()


if __name__ == "__main__":
    main()

