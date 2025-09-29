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


# Map logical PDF ports (67500–67999) to valid OS ports (0–65535).
# Use IANA ephemeral range 49152–65535.
EPHEMERAL_MIN = 49152
EPHEMERAL_MAX = 65535
EPHEMERAL_SPAN = (EPHEMERAL_MAX - EPHEMERAL_MIN + 1)


def map_logical_to_os_port(logical_port: int) -> int:
    """Map a logical port in [PORT_MIN, PORT_MAX] to an OS-bindable port.

    Keeps 1:1 deterministic mapping within the ephemeral range.
    """
    if logical_port < PORT_MIN or logical_port > PORT_MAX:
        # Should not happen if validated earlier; fall back to modulo inside ephemeral range
        offset = logical_port % EPHEMERAL_SPAN
    else:
        offset = logical_port - PORT_MIN
    return EPHEMERAL_MIN + (offset % EPHEMERAL_SPAN)

