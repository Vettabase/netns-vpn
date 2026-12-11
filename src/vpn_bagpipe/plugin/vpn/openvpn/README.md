# vettabase.openvpn

The VPN Bagpipe VPN plugin for OpenVPN. A VPN's `type` is `vettabase.openvpn`.

OpenVPN runs in the host's namespace; only its tun device is moved into the VPN's namespace.

## Settings

- `username` and `password`, together, when the VPN asks for them.
- `key_passphrase`, when the private key is protected by one.
- `ping_restart`: the seconds without a packet from the server after which OpenVPN
  reconnects, 60 by default, replacing whatever the server pushes.

## Files

Exactly one `.ovpn` file, and the files it names by path.

The `.ovpn` file is treated as untrusted: only the directives that describe the connection are
kept, and nothing in it can run a command. After an authentication failure, OpenVPN tries
again, waiting at most 60 seconds between attempts.

## Example

```python
from pathlib import Path

from vpn_bagpipe import VpnConfig

lab = VpnConfig(
    name='lab',
    type='vettabase.openvpn',
    settings={
        'username': 'user',
        'password': 'secret',
        'key_passphrase': 'passphrase',
        'ping_restart': '60',
    },
    files={
        'lab.ovpn': Path('lab.ovpn').read_bytes(),
        'ca.crt': Path('ca.crt').read_bytes(),
    },  # named by lab.ovpn
)
```

## Requirements

- `/dev/net/tun`.
- OpenVPN 2.6 or later. Before bringing a VPN up, the plugin runs its `install.sh`, which
  installs it with apt-get when it is missing or older, and does nothing otherwise.

## Limitations

A tun device only, and no one-time code.
