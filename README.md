# netns-vpn

netns-vpn allows you to run several VPNs on the same host and use them via the same Python program.
It sets up a tunnel in a Linux network namespace, and it calls Python functions through the desired
tunnel. The namespaces are named `vpn-<name>`. The host's routes, addresses and firewall are never
changed, and they are used for the connections that don't run through netns-vpn.

Traffic for one VPN never goes through another, and never follows the host's routes;
only the tunnel's own connection to its VPN server uses the host's network.

Each VPN has a type, which runs its tunnel: its software (such as OpenVPN), settings, files,
checks and limitations belong to the type alone. The package core knows nothing of any VPN software.

## The Problem It Solves

netns-vpn solves the problem of having several VPNs whose configuration you can't completely
trust, each of which must be used for some connections but not for others. No VPN will be able
to route traffic it shouldn't route, and incompatibilities between VPNs (such as overlapping
subnets or clashing routes) will be avoided.

netns-vpn was created as part of [VettaCloud](https://vettacloud.com), a metacloud platform
specialised in databases. netns-vpn allows VettaCloud to route connections to the various
cloud profiles via different VPNs.

## Requirements

- Linux, run as root (`CAP_NET_ADMIN`, `CAP_SYS_ADMIN`).
- Python 3.12 or later.
- iproute2 (`ip`).

Each VPN type adds its own, needed only when a VPN of that type is brought up.

## Use

### Managing VPNs

```python
from pathlib import Path

from netns_vpn import VpnConfig, down, list_vpns, reconcile, up

lab = VpnConfig(
    name='lab', type='openvpn',
    settings={'username': 'user', 'password': 'secret',
              'key_passphrase': 'passphrase', 'ping_restart': '60'},
    files={'lab.ovpn': Path('lab.ovpn').read_bytes(),
           'ca.crt': Path('ca.crt').read_bytes()},  # named by lab.ovpn
)

# Each function takes state_dir, where the VPNs' files are kept: /run/netns-vpn by default.
up(lab)               # bring up one VPN
print(list_vpns())    # the VPNs up on this host, with their status
down('lab')           # take one VPN down

# Bring up the VPNs passed that are missing, stopped or changed; take down the others.
reconcile([lab])
```

### Calling Through a VPN

```python
from netns_vpn import call_in_vpn

# fetch_version must be defined at the top level of an importable module. The positional and
# keyword arguments after it are its own; timeout is call_in_vpn's, in seconds.
version = call_in_vpn('lab', fetch_version, '10.0.0.1', port=443, timeout=30)
```

## Configuration

### VPNs

One `VpnConfig` per VPN: `name`, which names the namespace `vpn-<name>`; `type`, one of
`VPN_TYPES`; the type's `settings`, as strings, and `files`, as bytes, by file name, listed under
[VPN Types](#vpn-types). The type refuses settings and files it does not know. Every function
takes `state_dir`, where the VPNs' files are kept: `/run/netns-vpn` by default.

### Logging

netns-vpn logs to the `netns_vpn` logger: what `up()`, `down()` and `reconcile()` change, at
`INFO`; what they find broken and repair, at `WARNING`; failures, `call_in_vpn()`'s own included,
at `ERROR`, with the exception. A record about one VPN has its name as `vpn`. netns-vpn adds no
handler: the application chooses where the records go and from which level, for example:

```python
import logging
from logging.handlers import RotatingFileHandler

logger = logging.getLogger('netns_vpn')
logger.addHandler(RotatingFileHandler('/var/log/netns-vpn.err',
                                      maxBytes=10_485_760, backupCount=10))
logger.setLevel(logging.WARNING)  # warnings and errors; INFO adds the changes
```

## Limitations

The namespace has no route to the internet and cannot reach the host's DNS resolver, so
calls through a VPN use IP addresses, not names.

## VPN Types

### openvpn

OpenVPN runs in the host's namespace; only its tun device is moved into the VPN's namespace.

Settings:

- `username` and `password`, together, when the VPN asks for them.
- `key_passphrase`, when the private key is protected by one.
- `ping_restart`: the seconds without a packet from the server after which OpenVPN
  reconnects, 60 by default, replacing whatever the server pushes.

Files: exactly one `.ovpn` file, and the files it names by path.

The `.ovpn` file is treated as untrusted: only the directives that describe the connection are
kept, and nothing in it can run a command. After an authentication failure, OpenVPN tries
again, waiting at most 60 seconds between attempts.

Requirements:

- `/dev/net/tun`.
- OpenVPN 2.6 or later. Before bringing a VPN up, the type runs its `install.sh`, which
  installs it with apt-get when it is missing or older, and does nothing otherwise.

Limitations: a tun device only, and no one-time code.

## Adding a VPN Type

A VPN type is a subclass of `VpnType` in its own module under `netns_vpn/vpn_types/`,
registered in `VPN_TYPES`. It validates its settings and files, renders the files it needs in
the VPN's directory, installs its software, and starts, checks and stops the tunnel. Once the
tunnel has its addresses, it calls `netns_vpn.interface.attach()`, which moves the interface
into the namespace, sets its addresses and routes everything through it.

## Tests

`setup.sh` creates `.venv`, with this package installed from the checkout and pytest. The live
suite tests every VPN up on the host, which must be exactly the ones named in
`NETNS_VPN_TEST_TARGETS`, each with a host behind it that answers ping. Each VPN must be
running and connected and reach its target, while the host's own connections bypass it; it must
be separate from the other VPNs; and it must reconnect after its connection is broken with its
type's signal, leaving the other VPNs untouched. Run it as root:

```sh
./setup.sh
NETNS_VPN_TEST_TARGETS='<vpn name>=<address>,...' tests/run_all.sh -s
```

## License

Copyright 2026 Vettabase Ltd.

GNU Affero General Public License, version 3: see [LICENSE](LICENSE).
