"""Reduce whatever a Tor window hands over to a bare site address.

This is the only data allowed to cross from a Tor window to a window without
Tor, so it is checked here, outside the browser. The browser reduces the
address too, but a hacked browser could skip that step.
"""

import ipaddress
import re

MAX_HOST = 253
_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\Z")
_SITE = re.compile(r"(\[[0-9a-f:.]+\]|[^\[\]:]+)(?::([0-9]{1,5}))?\Z")


class AddressRefused(ValueError):
    """The address must not be opened without Tor. str() is safe to show."""


def clean_site(site):
    """Return "host" or "host:port" in canonical form, or raise AddressRefused.

    Only an ASCII host name (punycode for international names) or an IP
    address, plus an optional port, is accepted. Anything that looks like a
    longer link is refused, not trimmed: receiving one means the sender is
    broken or hostile.
    """
    if not isinstance(site, str) or len(site) > MAX_HOST + 8 or not site.isascii():
        raise AddressRefused("That is not a site address.")
    match = _SITE.match(site.lower())
    if not match:
        raise AddressRefused("That is not a site address.")
    host, port = match.groups()

    if port is not None:
        port = int(port)
        if not 1 <= port <= 65535:
            raise AddressRefused("That is not a site address.")
        if port == 443:
            port = None

    host = _clean_ipv6(host[1:-1]) if host.startswith("[") else _clean_name(host)
    return host if port is None else f"{host}:{port}"


def _clean_ipv6(text):
    try:
        address = ipaddress.IPv6Address(text)
    except ValueError:
        raise AddressRefused("That is not a site address.") from None
    _refuse_this_computer(address.ipv4_mapped or address)
    return f"[{address.compressed}]"


def _clean_name(host):
    if host.endswith("."):
        host = host[:-1]
    labels = host.split(".")
    if len(host) > MAX_HOST or not all(_LABEL.match(label) for label in labels):
        raise AddressRefused("That is not a site address.")
    if labels[-1] == "onion":
        raise AddressRefused(".onion sites open only with Tor.")
    if labels[-1] == "localhost":
        raise AddressRefused("Addresses on this computer can't be opened this way.")
    # Browsers read a name ending in a number as an IPv4 address, in several
    # old notations (127.1, 0x7f.1). Accept only the plain dotted form.
    if re.match(r"(?:[0-9]+|0x[0-9a-f]*)\Z", labels[-1]):
        try:
            address = ipaddress.IPv4Address(host)
        except ValueError:
            raise AddressRefused("That is not a site address.") from None
        _refuse_this_computer(address)
    return host


def _refuse_this_computer(address):
    if address.is_loopback or address.is_unspecified:
        raise AddressRefused("Addresses on this computer can't be opened this way.")
