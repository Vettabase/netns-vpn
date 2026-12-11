# netns-vpn

netns-vpn allows you to run several VPNs on the same host and use them via the same Python program.
It sets up a tunnel in a Linux network namespace, and it calls Python functions through the desired
tunnel. The namespaces are named `vpn-<name>`. The host's routes, addresses and firewall are never
changed, and they are used for the connections that don't run through netns-vpn.

Traffic for one VPN never goes through another, and never follows the host's routes;
only the tunnel's own connection to its VPN server uses the host's network.

Each VPN has a type, implemented by a VPN plugin, which runs its tunnel: its software (such as
OpenVPN), settings, files, checks and limitations belong to the VPN plugin alone. The package core
knows nothing of any VPN software.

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

Each VPN plugin adds its own, needed only when a VPN of its type is brought up.

## Use

### Managing VPNs

```python
from netns_vpn import VpnConfig, down, list_vpns, load_vpn_configs, reconcile, up

# type is a loaded plugin's id; settings and files are the plugin's, listed in its README.
lab = VpnConfig(name='lab', type='vettabase.openvpn', settings=settings, files=files)

# Each function takes state_dir, where the VPNs' files are kept: /run/netns-vpn by default.
up(lab)               # bring up one VPN
print(list_vpns())    # the VPNs up on this host, with their status
down('lab')           # take one VPN down

# Bring up the VPNs passed that are missing, stopped or changed; take down the others.
reconcile([lab])

# The same, for the VPNs configured in /etc/netns-vpn/vpn/ (see Configuration).
reconcile(load_vpn_configs())
```

### Managing VPN Plugins

```python
from netns_vpn import list_plugins, load_plugin, unload_plugin

for plugin in list_plugins():               # every plugin found, loaded or not
    print(plugin.info.id, plugin.info.version, plugin.info.maturity, plugin.loaded)
unload_plugin('vettabase.openvpn')          # takes down the VPNs of its type first
load_plugin('vettabase.openvpn')
```

VPN plugins are loaded and unloaded in the calling process only. While a VPN plugin is being
unloaded, `up()` and `reconcile()` skip the VPNs of its type; once those already being brought
up are up, every VPN of its type is taken down and the VPN plugin is unloaded.

### Calling Through a VPN

```python
from netns_vpn import call_in_vpn

# fetch_version must be defined at the top level of an importable module. The positional and
# keyword arguments after it are its own; timeout is call_in_vpn's, in seconds.
version = call_in_vpn('lab', fetch_version, '10.0.0.1', port=443, timeout=30)
```

### Connecting Through a VPN

```python
from netns_vpn import connect_in_vpn

# A TCP socket connected to 10.0.0.5:22 through the VPN, used in this process: for example,
# as the sock of an SSH client. timeout bounds the connect, in seconds.
sock = connect_in_vpn('lab', '10.0.0.5', 22, timeout=10)
```

## Configuration

netns-vpn reads:

- `/etc/netns-vpn/netns-vpn.cnf`: the `[plugins]` and `[log]` groups. Without the file, a
  group or an option, the defaults apply; any other group or option is refused.
- `/etc/netns-vpn/vpn/`, read by `load_vpn_configs()`: one directory per VPN, named after the
  VPN, holding its configuration file, `vpn.cnf`, and the VPN plugin's files. Everything in it must
  be owned by root and closed to group and others, and nothing in it may be a symbolic link.

### VPNs

Each VPN's configuration file, `vpn.cnf`, has a `[vpn]` group, and nothing else, beside the
type's files:

| Option | Default | Meaning |
|---|---|---|
| `type` | Required | The VPN type: a loaded VPN plugin's id. |
| Others | | The VPN plugin's settings, listed in its README. |

### VPN Plugins

The `[plugins]` group:

| Option | Default | Meaning |
|---|---|---|
| `load` | Every VPN plugin found | The ids of the VPN plugins loaded on first use, comma-separated. |

```ini
[plugins]
load = vettabase.openvpn
```

### Logging

The `[log]` group configures the `netns_vpn` logger when the package is imported:

| Option | Default | Meaning |
|---|---|---|
| `file` | `log/netns-vpn.err` | Log file, one JSON object per line; relative to `/etc/netns-vpn`. |
| `level` | `NOTE` | Minimum level: `NOTE` < `WARNING` < `ERROR`. |
| `max_bytes` | `10485760` | Size at which the file is rotated. |
| `backup_count` | `10` | Old files kept: `netns-vpn-err.00001`, `.00002`... |

Each line has `time` (UTC), `level`, `logger` and `message`; `vpn` or `plugin` when the record
concerns one; `exception`, with its traceback, for a failure. The file and its directory are
created when the first line is written. To log only warnings and errors, to a custom path:

```ini
[log]
file = /var/log/netns-vpn.err
level = WARNING
```

## VPN Plugins

Each VPN plugin implements one VPN type, named by the VPN plugin's id. Bundled:

| Id | VPN software |
|---|---|
| [`vettabase.openvpn`](src/netns_vpn/plugin/vpn/openvpn/README.md) | OpenVPN |

### Writing a VPN Plugin

A VPN plugin is a directory, named as a Python package, in `src/netns_vpn/plugin/vpn/`, which is
versioned, or in `src/netns_vpn/plugin/vpn/gitignored/`, which is not and is left out of built
packages. It holds:

- `plugin.toml`, its metadata. Only `id` is required; start it with your organisation's name,
  as in `vettabase.openvpn`.

  ```toml
  id = "example.wireguard"
  name = "WireGuard"
  description = "WireGuard tunnels."
  version = "1.0.0"
  author = "Example Ltd"
  license = "AGPL-3.0-only"
  maturity = "experimental"    # experimental, development or stable

  [links]
  source = "https://example.com/wireguard-plugin"
  ```

- `__init__.py`, whose `VPN_TYPE` is an instance of a subclass of `netns_vpn.VpnType`. It
  validates its settings and files, renders the files it needs in the VPN's directory, installs
  its software, and starts, checks and stops the tunnel. Once the tunnel has its addresses, it
  calls `netns_vpn.interface.attach()`, which moves the interface into the namespace, sets its
  addresses and routes everything through it. `netns_vpn.system` runs the host's commands.
- `testing.py`, whose `break_connection(vpn_dir)` makes the tunnel drop its connection and
  reconnect, for the live tests.
- `README.md`: its settings, files, requirements and limitations.

A VPN plugin's code runs as root: it is loaded only when the package's directory, the VPN
plugin directories and everything in the VPN plugin are owned by root or by the user running
netns-vpn, writable by no one else, and not symbolic links.

## Limitations

The namespace has no route to the internet and cannot reach the host's DNS resolver, so
calls through a VPN use IP addresses, not names.

## Tests

`setup.sh` creates `.venv`, with this package installed from the checkout and pytest. The live
suite tests every VPN up on the host, which must be exactly the ones named in
`NETNS_VPN_TEST_TARGETS`, each with a host behind it that answers ping. Each VPN must be
running and connected and reach its target, while the host's own connections bypass it; it must
be separate from the other VPNs; and it must reconnect after its connection is broken by its
VPN plugin's `testing.break_connection()`, leaving the other VPNs untouched. Run it as root:

```sh
./setup.sh
NETNS_VPN_TEST_TARGETS='<vpn name>=<address>,...' tests/run_all.sh -s
```

The configuration file, VPN directory and VPN plugin suites need no VPN, and write only in pytest's
temporary directories; every suite reads its configuration file from there, never from
`/etc/netns-vpn`. Run them as root:

```sh
.venv/bin/python -m pytest tests/test_config_file.py tests/test_vpn_configs.py tests/test_plugins.py
```

## License

Copyright 2026 Vettabase Ltd.

GNU Affero General Public License, version 3: see [LICENSE](LICENSE).
