import argparse
import ipaddress
from common.config import validate_port, GROUP_NUMBER, PORT_MIN, PORT_MAX


def validate_ip(value: str) -> str:
    try:
        ipaddress.ip_address(value)
        return value
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid IP address '{value}'") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="disk",
        description=f"""Disk process (Group {GROUP_NUMBER})
Required: --name, --mgr-ip, --mgr-port, --m-port, --c-port
Allowed port range: {PORT_MIN}-{PORT_MAX}
""".strip(),
    )
    parser.add_argument("--name", required=True, help="Disk ID/name")
    parser.add_argument("--mgr-ip", required=True, type=validate_ip, help="Manager IP address")
    parser.add_argument("--mgr-port", required=True, type=validate_port, help="Manager UDP port")
    parser.add_argument("--m-port", required=True, type=validate_port, help="Disk manager/control port")
    parser.add_argument("--c-port", required=True, type=validate_port, help="Disk peer/command port")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    print(
        f"[disk] args OK: name={args.name} mgr=({args.mgr_ip}:{args.mgr_port}) m-port={args.m_port} c-port={args.c_port}"
    )


if __name__ == "__main__":
    main()

