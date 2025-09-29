import argparse
from common.config import validate_port, GROUP_NUMBER, PORT_MIN, PORT_MAX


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
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    print(f"[manager] args OK: port={args.port} (Group {GROUP_NUMBER})")


if __name__ == "__main__":
    main()

