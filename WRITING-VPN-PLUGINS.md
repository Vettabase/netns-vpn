# Writing a VPN Plugin

A VPN plugin implements one VPN type: the software that runs a kind of tunnel, its settings and
files, how they are checked, and how the software is installed. The VPN type is named by the
VPN plugin's id. VPN Bagpipe creates and deletes the network namespaces, keeps each VPN's
directory and calls the VPN plugin for everything about its tunnel.

## Where It Goes

A VPN plugin is a directory, named as a Python package, in one of:

- `src/vpn_bagpipe/plugin/vpn/`, versioned with VPN Bagpipe;
- `src/vpn_bagpipe/plugin/vpn/gitignored/`, which is not versioned and is left out of built
  packages.

Every VPN plugin found is loaded on first use, unless the application calls `configure()` with the
ids of the ones to load.

## Files

| File | Required | Content |
|---|---|---|
| `plugin.toml` | Yes | The metadata. |
| `__init__.py` | Yes | `VPN_TYPE`, the VPN type. |
| `testing.py` | For the live tests | `break_connection()`. |
| `README.md` | Yes | The settings, files, requirements and limitations of the VPN type. |

Any other module or file the VPN plugin needs goes beside them.

### plugin.toml

Only `id` is required. Start it with your organisation's name, as in `vettabase.openvpn`: it is
the VPN type's name, which each VPN's configuration gives as its `type`.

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

| Key | Meaning |
|---|---|
| `id` | Unique; letters, digits, `_`, `.` and `-`, up to 100 characters. |
| `name`, `description`, `version`, `author` | Free text. |
| `license` | An SPDX license expression. |
| `maturity` | `experimental`, `development` or `stable`. |
| `[links]` | URLs by name, such as `source` or `documentation`. |

Any other key is refused.

### \_\_init\_\_.py

`VPN_TYPE` is an instance of a subclass of `vpn_bagpipe.VpnType`, which implements these methods.
`vpn_dir` is the VPN's directory, private to root.

| Method | What it must do |
|---|---|
| `validate(config)` | Raise `VpnConfigError` when the `VpnConfig`'s settings or files are not valid for the VPN type, including any it does not know. |
| `render(config, vpn_dir)` | Return the files to write in `vpn_dir`, as bytes by path relative to it: everything `start()` needs. A change in them restarts the VPN. `type` and `fingerprint` are VPN Bagpipe's own and cannot be rendered. |
| `install()` | Install the VPN type's software when it is missing; called before every start. |
| `start(vpn_dir, namespace)` | Start the tunnel from the rendered files. `namespace` exists, with only `lo` up. |
| `running(vpn_dir)` | Whether the tunnel started from `vpn_dir` is still in place. |
| `stop(vpn_dir)` | Stop that tunnel, if any. VPN Bagpipe then deletes the namespace, the interface with it, and `vpn_dir`. |

Once the tunnel has its addresses, the VPN plugin calls `vpn_bagpipe.interface.attach()`, which
moves the interface into the namespace, sets its MTU and addresses, brings it up and routes
every destination through it. Each address is a `vpn_bagpipe.interface.InterfaceAddress`. The
VPN plugin never changes the host's routes, addresses or firewall.

What the VPN plugin can use from VPN Bagpipe:

| Name | Use |
|---|---|
| `vpn_bagpipe.VpnType` | The base class. |
| `vpn_bagpipe.VpnConfig` | A VPN's name, type, settings and files. |
| `vpn_bagpipe.VpnError`, `vpn_bagpipe.VpnConfigError` | The exceptions to raise. |
| `vpn_bagpipe.interface.attach()`, `vpn_bagpipe.interface.InterfaceAddress` | Moving the tunnel's interface into the namespace. |
| `vpn_bagpipe.system.executable()`, `vpn_bagpipe.system.run()` | Finding a command and running it without a shell. |

Import them by their full names, not relatively: a VPN plugin in `gitignored/` sits one level
deeper.

### testing.py

`break_connection(vpn_dir)` makes the tunnel started from `vpn_dir` drop its connection and
reconnect by itself. The live tests call it to check that a VPN comes back and that the other
VPNs are untouched.

## Security

A VPN plugin's code runs as root. It is loaded only when VPN Bagpipe's package directory, the VPN
plugin directories and everything in the VPN plugin are owned by root or by the user running
VPN Bagpipe, writable by no one else, and not symbolic links.

Treat every setting and file a VPN's configuration gives as untrusted: validate each value, run
commands without a shell, and never run a command the configuration supplies.

## Example

`src/vpn_bagpipe/plugin/vpn/openvpn/` is the `vettabase.openvpn` VPN plugin.
