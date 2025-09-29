# Socket Project — Milestone 1 Design (Group 133)

Source of truth: `Socket-Project.pdf`.

## Message Formats (Milestone Commands)
- register-user: `{ "cmd":"register-user", "name":<str>, "ip":<ipv4>, "m_port":<int>, "c_port":<int> }`
- register-disk: `{ "cmd":"register-disk", "name":<str>, "ip":<ipv4>, "m_port":<int>, "c_port":<int> }`
- configure-dss: `{ "cmd":"configure-dss", "dss_name":<str>, "n":<int>, "striping_unit":<int> }`
- deregister-user: `{ "cmd":"deregister-user", "name":<str> }`
- deregister-disk: `{ "cmd":"deregister-disk", "name":<str> }`

Replies (manager): `{ "status":"SUCCESS"|"FAILURE", ... }`

## Time–Space Diagrams
- Provide one diagram each for: register-user, register-disk, configure-dss (success and failure), deregister-user, deregister-disk.
- Draw using software; export PNGs and paste here.

## Manager State & Data Structures
- `users: { name -> { ip, m_port, c_port } }`
- `disks: { name -> { ip, m_port, c_port, state: Free|InDSS, dss } }`
- `dsss: { dss_name -> { n, striping_unit, disks:[ordered] } }`
- Thread-safe via a global lock.

## Ports Design Decision
- PDF range for Group 133: 67500–67999. OS limit is 0–65535. We map logical → OS bind ports via deterministic mapping to 49152–65535; logs display both.

## Demo Plan (Milestone)
- Manager + 3 Disks + 2 Users across ≥2 hosts.
- User1: configure-dss DSS1 n=3 su=1024 → SUCCESS.
- User2: configure-dss DSS2 n=3 su=1024 → FAILURE (insufficient disks).
- Deregister all peers, then stop manager.

## GitHub Evidence Checklist
- git log, full commit history UI, git reflog, git fsck screenshots.

## Notes
- Logging is structured, `--verbose` prints heartbeats every 5s.
