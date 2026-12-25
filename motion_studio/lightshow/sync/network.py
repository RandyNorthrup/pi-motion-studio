"""The networks that this computer is in."""

from collections import namedtuple
import contextlib
import ipaddress
import logging
import socket
import struct
import sys

log = logging.getLogger(__name__)

Network = namedtuple("Network", "number address everybody")  # everybody: the address that reaches all of it


def networks():
    """All of them that are up, without the one that is only this computer."""
    found = []
    if sys.platform == "linux":
        import fcntl  # noqa: PLC0415 (only there)
        with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as asking:
            for number, name in socket.if_nameindex():
                def about(what, name=name):
                    return socket.inet_ntoa(fcntl.ioctl(asking.fileno(), what, struct.pack("256s", name.encode()[:15]))[20:24])

                with contextlib.suppress(OSError):  # some have no address
                    address = about(0x8915)         # SIOCGIFADDR
                    if not address.startswith("127."):
                        found.append(Network(number, address, about(0x8919)))  # SIOCGIFBRDADDR
        return found
    with contextlib.suppress(OSError):
        for address in dict.fromkeys(socket.gethostbyname_ex(socket.gethostname())[2]):
            found.append(Network(0, address, str(ipaddress.ip_network(f"{address}/24", strict=False).broadcast_address)))
    return found


def ear(port, *, address="0.0.0.0"):
    """A socket for messages to a port. Other programs of this computer may listen to it as well."""
    fresh = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        fresh.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        fresh.bind((address, port))
    except OSError:
        fresh.close()
        raise
    return fresh


def join(sock, group, network):
    """Take part in a group within one network. Returns whether that worked."""
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group) + socket.inet_aton(network.address))
    except OSError as error:
        log.debug("cannot join %s at %s: %s", group, network.address, error)
        return False
    return True


def messages(sock, most=64, size=2048):
    """All that has arrived, as (bytes, sender)."""
    for _ in range(most):
        try:
            yield sock.recvfrom(size)
        except BlockingIOError:
            return
        except OSError:  # Windows tells here that nobody listens to an answer
            continue
