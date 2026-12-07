"""Issue 667: is this request the owner, coming in through Wizard's front door?

Tailscale is the only sign-in on a Wizard (Miguel, 7 Dec): a request that reaches Messenger over the owner's tailnet
or through the Wizard on the box itself IS the owner, so Messenger opens for it with no passphrase. Everything else
that can reach Messenger's port from inside the box (other apps over their link networks, Messenger's own bridges and
sign-in browser, the agent's engine on the gateway network, a plain call to the published port) is not the owner and
keeps getting 401 as before. Without the platform owner proof nothing signs the front door, so Messenger tells the two
apart by where the connection comes from, using the network layout the App Manager builds (wam/network.py):

- Tailscale Serve (the owner's phone, or any tailnet device) reaches Messenger's published 127.0.0.1 port, so the
  connection comes from the host side of a Docker bridge (its gateway address, or loopback when Messenger runs on the
  host). Serve adds `Tailscale-User-Login` for a person's device and drops any copy a client sent; a plain call from
  the box to the port carries none and is refused.
- The Wizard window on the box (the Mac window, `ssh -L` to the shell) goes shell -> Agent Service local app route ->
  Messenger on the app's gateway network `wizard-gw-messenger`. Only Wizard core containers sit on that network (a
  recipe can never join it), and Docker's own DNS names the caller there: only the Agent Service counts, never the
  agent engine or anything else on it.
"""
from __future__ import annotations

import ipaddress
import re
import socket

# `<compose project>-wizard-agent-service-<n>.wizard-gw-<app>`: Docker's reverse name of the Agent Service container on
# an app's gateway network (e.g. wizard-agent-service_wizardapps-wizard-agent-service-1.wizard-gw-messenger).
AGENT_SERVICE = re.compile(r'^[a-z0-9][a-z0-9_.-]*[-_]wizard-agent-service[-_]\d+\.wizard-gw-[a-z0-9][a-z0-9-]*\.?$')
IDENTITY = 'Tailscale-User-Login'
ROUTES = '/proc/net/route'


def reverse_name(ip: str) -> str:
    """Docker's DNS name for a peer address ('' when it has none). Asked afresh every time (only a browser without a
    session asks): a cached name could outlive its container, and Docker hands a freed address to the next one."""
    try:
        return socket.gethostbyaddr(ip)[0].lower()
    except (OSError, UnicodeError):
        return ''


def bridge_gateways(path: str = ROUTES) -> set:
    """The host side of every network this container is on: Docker gives a bridge's first address to the host."""
    out = set()
    try:
        lines = open(path).read().splitlines()[1:]
    except OSError:
        return out
    for line in lines:
        f = line.split()
        if len(f) < 8:
            continue
        try:
            dest, gateway, mask = (ipaddress.IPv4Address(bytes.fromhex(x)[::-1]) for x in (f[1], f[2], f[7]))
        except ValueError:
            continue
        if int(gateway):
            out.add(str(gateway))   # the default route's gateway
        if int(dest) and int(mask):
            net = ipaddress.IPv4Network(f'{dest}/{mask}', strict=False)
            if net.num_addresses > 2:
                out.add(str(net.network_address + 1))
    return out


def host_side(peer: str, gateways=None) -> bool:
    try:
        ip = ipaddress.ip_address(peer)
    except ValueError:
        return False
    mapped = getattr(ip, 'ipv4_mapped', None)
    ip = mapped or ip
    if ip.is_loopback:
        return True
    return str(ip) in (bridge_gateways() if gateways is None else gateways)


def owner(peer: str, headers) -> str:
    """'tailnet' or 'wizard' when this request is the owner coming in through Wizard's front door, else ''."""
    if headers.get('Authorization'):
        return ''   # an agent or app with a key is never the owner's browser
    if host_side(peer):
        login = (headers.get(IDENTITY) or '').strip()
        every = headers.get_all(IDENTITY) if hasattr(headers, 'get_all') else None
        return 'tailnet' if login and len(every or [login]) == 1 else ''
    if AGENT_SERVICE.fullmatch(reverse_name(peer)):
        return 'wizard'
    return ''
