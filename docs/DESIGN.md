# Socket Project — Full Project Design (Group 133)

Source of truth: `Socket-Project.pdf`.

## Message Formats (All Commands)

### Manager Commands
- register-user: `{ "cmd":"register-user", "name":<str>, "ip":<ipv4>, "m_port":<int>, "c_port":<int> }`
- register-disk: `{ "cmd":"register-disk", "name":<str>, "ip":<ipv4>, "m_port":<int>, "c_port":<int> }`
- configure-dss: `{ "cmd":"configure-dss", "dss_name":<str>, "n":<int>, "striping_unit":<int> }`
- ls: `{ "cmd":"ls" }`
- copy: `{ "cmd":"copy", "file_name":<str>, "file_size":<int>, "owner":<str> }`
- copy-complete: `{ "cmd":"copy-complete", "dss_name":<str>, "file_name":<str>, "file_size":<int>, "owner":<str> }`
- read: `{ "cmd":"read", "dss_name":<str>, "file_name":<str>, "user_name":<str> }`
- read-complete: `{ "cmd":"read-complete", "dss_name":<str>, "user_name":<str> }`
- disk-failure: `{ "cmd":"disk-failure", "dss_name":<str> }`
- recovery-complete: `{ "cmd":"recovery-complete", "dss_name":<str> }`
- decommission-dss: `{ "cmd":"decommission-dss", "dss_name":<str> }`
- deregister-user: `{ "cmd":"deregister-user", "name":<str> }`
- deregister-disk: `{ "cmd":"deregister-disk", "name":<str> }`

### Disk Commands
- write-block: `{ "cmd":"write-block", "dss_name":<str>, "file_name":<str>, "stripe_idx":<int>, "block_type":<str>, "block_data":<hex> }`
- read-block: `{ "cmd":"read-block", "dss_name":<str>, "file_name":<str>, "stripe_idx":<int> }`
- fail: `{ "cmd":"fail" }`
- decommission: `{ "cmd":"decommission" }`

### Replies
- Manager: `{ "status":"SUCCESS"|"FAILURE", "reason":<str>, ... }`
- Disk: `{ "status":"SUCCESS"|"FAILURE", "reason":<str>, "block_type":<str>, "block_data":<hex> }`

## Time–Space Diagrams
- Provide one diagram each for: register-user, register-disk, configure-dss, copy (two-phase), read, disk-failure (two-phase), decommission-dss.
- Draw using software; export PNGs and paste here.

## Manager State & Data Structures
- `users: { name -> { ip, m_port, c_port } }`
- `disks: { name -> { ip, m_port, c_port, state: Free|InDSS, dss } }`
- `dsss: { dss_name -> { n, striping_unit, disks:[ordered] } }`
- `files: { dss_name -> { file_name -> { size, owner } } }`
- `read_operations: { dss_name -> { user_name -> { file_name, ... } } }`
- Thread-safe via a global lock.

## Disk Storage System
- `storage: { dss_name -> { file_name -> { stripe_idx -> { block_type: data } } } }`
- Thread-safe via storage lock
- Supports data and parity blocks
- Handles write-block, read-block, fail, and decommission operations

## Block-Interleaved Distributed Parity (BIDP)
- Files are striped across n disks with (n-1) data blocks and 1 parity block per stripe
- Parity disk rotates: stripe i has parity on disk n - ((i mod n) + 1)
- Parity calculated as XOR of all data blocks in the stripe
- Supports error detection and correction through parity verification

## Threading Architecture
- **Manager**: Single thread for m-port communication
- **Disk**: Separate threads for m-port and c-port communication
- **User**: Separate threads for m-port and c-port communication
- **File Operations**: Multi-threaded parallel operations for:
  - Copy: Parallel block writes across all disks
  - Read: Parallel block reads with parity verification
  - Recovery: Parallel reconstruction of failed disk

## Ports Design Decision
- PDF range for Group 133: 67500–67999. OS limit is 0–65535. We map logical → OS bind ports via deterministic mapping to 49152–65535; logs display both.

## Demo Plan (Full Project)
- Manager + 6 Disks + 2 Users across ≥4 hosts.
- User1: configure-dss DSS1 n=3 su=1024 → SUCCESS.
- User1: copy 3 files to DSS1 → SUCCESS.
- User1: ls → shows all files.
- User1: read file from DSS1 → SUCCESS.
- User2: configure-dss DSS2 n=3 su=1024 → SUCCESS.
- User2: copy file to DSS2 → SUCCESS.
- User2: ls → shows both DSSs.
- User2: read file from DSS1 → FAILURE (not owner).
- User1: disk-failure DSS1 → SUCCESS.
- User1: read file after failure → SUCCESS (recovery).
- User1: decommission-dss DSS1 → SUCCESS.
- User2: decommission-dss DSS2 → SUCCESS.
- Deregister all peers, then stop manager.

## Error Handling & Recovery
- **Network Errors**: Automatic retry with timeout
- **Parity Errors**: Automatic retry with error detection
- **Disk Failures**: Graceful handling with reconstruction
- **Invalid Commands**: Proper error responses with detailed messages
- **Critical Sections**: Proper synchronization for file operations

## File Operations Protocol
- **Copy**: Two-phase operation (request DSS, copy file, notify completion)
- **Read**: Two-phase operation (request file info, read file, notify completion)
- **Disk Failure**: Two-phase operation (request DSS info, simulate failure, notify recovery)
- **Decommission**: Single-phase operation (request DSS info, clear all disks)

## GitHub Evidence Checklist
- git log, full commit history UI, git reflog, git fsck screenshots.

## Notes
- Logging is structured, `--verbose` prints heartbeats every 5s.
- All file operations use multi-threading for parallel performance.
- BIDP ensures even distribution of parity across disks.
- System supports multiple DSSs simultaneously.
- File integrity verified using diff command after read operations.
