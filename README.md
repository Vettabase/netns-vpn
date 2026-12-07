# netns-vpn

Runs OpenVPN tunnels each in its own Linux network namespace, `vpn-<name>`, and calls Python
functions through them. The host's routes, addresses and firewall are never changed: OpenVPN
runs in the host's namespace and only its tun device is moved into the VPN's namespace, where
every destination goes through it. Traffic for one VPN never goes through another.

The `.ovpn` file is treated as untrusted: only the directives that describe the connection are
kept, and nothing in it can run a command.

## Requirements

- Linux, run as root (`CAP_NET_ADMIN`, `CAP_SYS_ADMIN`), with `/dev/net/tun`.
- Python 3.12 or later.
- iproute2 (`ip`).
- OpenVPN 2.6 or later. Before bringing a VPN up, the package runs `openvpn-install.sh`, which
  installs it with apt-get when it is missing or older, and does nothing otherwise.
- OpenVPN VPNs with a tun device, which need no one-time code.

## Use

```python
from netns_vpn import VpnConfig, call_in_vpn, list_vpns, reconcile

reconcile([
    VpnConfig(name='lab', ovpn=open('lab.ovpn').read(),
              username='user', password='secret', key_passphrase='passphrase'),
])
print(list_vpns())

# fetch_version must be defined at the top level of an importable module.
version = call_in_vpn('lab', fetch_version, 'https://10.0.0.1', timeout=30)
```

`VpnConfig` also takes `ping_restart`: the seconds without a packet from the server after
which OpenVPN reconnects, 60 by default, replacing whatever the server pushes.
After an authentication failure, OpenVPN tries again, waiting at most 60 seconds between
attempts.

`up()` and `down()` act on one VPN. `reconcile()` brings up the VPNs passed that are missing,
whose OpenVPN stopped or whose configuration changed, and takes down the others.

## Limits

The namespace has no route to the internet and cannot reach the host's DNS resolver, so
calls through a VPN use IP addresses, not names.

## License

GNU Affero General Public License, version 3: see [LICENSE](LICENSE).
