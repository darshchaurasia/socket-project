import argparse

GROUP_NUMBER = 133
PORT_MIN = 67500
PORT_MAX = 67999


def validate_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"port '{value}' is not an integer") from exc
    if port < PORT_MIN or port > PORT_MAX:
        raise argparse.ArgumentTypeError(
            f"port {port} out of allowed range {PORT_MIN}-{PORT_MAX} for Group {GROUP_NUMBER}"
        )
    return port

