# VPN Bagpipe

VPN Bagpipe allows you to run several VPNs on the same host and use them via the same Python program.
It sets up a tunnel in a Linux network namespace, and it calls Python functions through the desired
tunnel. The namespaces are named `vpn-<name>`. The host's routes, addresses and firewall are never
changed, and they are used for the connections that don't run through VPN Bagpipe.

Traffic for one VPN never goes through another, and never follows the host's routes;
only the tunnel's own connection to its VPN server uses the host's network. Functions executed in a
thread must follow [two rules](#rules-for-thread) for this to hold.

Each VPN has a type, implemented by a VPN plugin, which runs its tunnel: its software (such as
OpenVPN), settings, files, checks and limitations belong to the VPN plugin alone. The package core
knows nothing of any VPN software.

## The Problem It Solves

VPN Bagpipe solves the problem of having several VPNs whose configuration you can't completely
trust, each of which must be used for some connections but not for others. No VPN will be able
to route traffic it shouldn't route, and incompatibilities between VPNs (such as overlapping
subnets or clashing routes) will be avoided.

VPN Bagpipe was created as part of [VettaCloud](https://vettacloud.com), a metacloud platform
specialised in databases. VPN Bagpipe allows VettaCloud to route connections to the various
cloud profiles via different VPNs.

## Requirements

- Linux 5.3 or later, run as root (`CAP_NET_ADMIN`, `CAP_SYS_ADMIN`).
- Python 3.12 or later.
- iproute2 (`ip`).

Each VPN plugin adds its own, needed only when a VPN of its type is brought up.

## Quick Start

Bring up a VPN, and take it down ([reference](#vpns)):

```python
from vpn_bagpipe import VpnConfig, down, up

# The settings and files depend on the VPN type: see its VPN plugin's README.
lab = VpnConfig(
    name='lab', type='vettabase.openvpn', settings=settings, files=files
)
up(lab)
down('lab')
```

Bring up the VPNs configured in `/etc/vpn-bagpipe/vpn/`, and take down the others
([configuration](#vpn-configuration)):

```python
from vpn_bagpipe import load_vpn_configs, reconcile

reconcile(load_vpn_configs())
```

Call a function through a VPN ([reference](#calls), [execution methods](#execution-methods)):

```python
from vpn_bagpipe import call_in_vpn

version = call_in_vpn('lab', fetch_version, '10.0.0.1', port=443, timeout=30)
```

Open a TCP connection through a VPN ([reference](#calls)):

```python
from vpn_bagpipe import connect_in_vpn

sock = connect_in_vpn('lab', '10.0.0.5', 22, timeout=10)
```

Unload and load a VPN plugin ([reference](#plugins)):

```python
from vpn_bagpipe import load_plugin, unload_plugin

unload_plugin('vettabase.openvpn')
load_plugin('vettabase.openvpn')
```

## API Reference

Everything is imported from `vpn_bagpipe`.

### VPNs

| Function | Effect |
|---|---|
| `up(config)` | Creates the VPN's namespace and starts its tunnel. Returns before the tunnel is connected. |
| `down(name)` | Stops the VPN's tunnel and deletes its namespace. No effect if the VPN is down. |
| `reconcile(configs)` | Brings up the VPNs in `configs` that are down, restarts those that stopped or whose configuration changed, and takes down all others. |
| `list_vpns()` | Returns a `VpnStatus` for each VPN that is up. |
| `load_vpn_configs(vpn_dir)` | Returns a `VpnConfig` for each VPN configured in `vpn_dir`, `/etc/vpn-bagpipe/vpn` by default. |

The first four, and `unload_plugin()`, also accept `state_dir`, the directory of the VPNs' files:
`/run/vpn-bagpipe` by default.

| `VpnConfig` field | Meaning |
|---|---|
| `name` | Letters, digits, `_`, `.` and `-`, up to 100 characters. The namespace is `vpn-<name>`. |
| `type` | The VPN type: a loaded VPN plugin's id. |
| `settings` | The VPN type's settings, as strings by name. |
| `files` | The VPN type's files, as bytes by file name. |

| `VpnStatus` field | Meaning |
|---|---|
| `name`, `type` | As in `VpnConfig`. |
| `running` | Whether the tunnel is in place. |
| `connected` | Whether the tunnel's network interface is up. |

### Calls

`call_in_vpn(name, func, *args, timeout=None, execution_method='process', **kwargs)` returns the
result of `func(*args, **kwargs)`, executed in the VPN's namespace.

| Parameter | Meaning |
|---|---|
| `name` | The VPN's name. |
| `func` | The function. It must be defined in an importable module, not in the main one, and importing that module must have no side effects. |
| `args`, `kwargs` | The function's arguments. They and the result are copied with `pickle`. |
| `timeout` | Seconds, or `None` for no timeout. |
| `execution_method` | `process` or `thread`: see [Execution Methods](#execution-methods). |

`connect_in_vpn(name, host, port, timeout)` returns a TCP socket, in blocking mode, connected to
`host:port` through the VPN. `timeout`, in seconds, applies to connecting only. The application must
use the socket only for that VPN.

| Exception | Raised by `call_in_vpn` | Raised by `connect_in_vpn` |
|---|---|---|
| `TimeoutError` | The timeout was exceeded. | The timeout was exceeded. |
| `VpnError` | The VPN is not up. | |
| `VpnCallError` | The function could not be executed, or its result or exception could not be returned. | The VPN is not up or cannot be used. |
| `VpnConfigError` | `name` is not valid. | `name` is not valid. |
| `ValueError` | `execution_method` is not valid. | |
| `OSError` | | The connection failed. |
| Any other | The function raised it. | |

### The Request

`current_request()` returns the `VpnRequest` that the running function belongs to. It returns `None`
outside a call, and in threads that the function starts.

| `VpnRequest` member | Meaning |
|---|---|
| `vpn` | The VPN's name. |
| `timed_out` | Whether the timeout was exceeded. |
| `remaining()` | Returns the seconds left, or `None` if the call has no timeout. Raises `TimeoutError` if the timeout was exceeded. |
| `connect(host, port)` | Opens a TCP connection, registers it and returns its socket. The seconds left are its timeout. |
| `register(connection)` | Registers a connected socket and returns it. |

### Plugins

| Function | Effect |
|---|---|
| `list_plugins()` | Returns a `PluginStatus` for each VPN plugin found: `info`, its metadata, and `loaded`. |
| `load_plugin(plugin_id)` | Loads the VPN plugin in the calling process. |
| `unload_plugin(plugin_id)` | Takes down the VPNs of its type, then unloads the VPN plugin in the calling process. Meanwhile, `up()` and `reconcile()` ignore the VPNs of its type. |

`info` has the fields of [plugin.toml](WRITING-VPN-PLUGINS.md#plugintoml), and `directory`.

### Exceptions

| Exception | Meaning |
|---|---|
| `VpnError` | A VPN cannot be brought up, taken down or used. |
| `VpnConfigError` | A `VpnError`: a configuration or a name is not valid. |
| `VpnCallError` | A `VpnError`: a call failed outside the called function. |

## Execution Methods

`call_in_vpn()` can execute a function in two ways:

- `process`, the default: in a worker, a new process that executes one call and exits. Each VPN has
  a helper, a process started by the first call through that VPN. The helper imports the modules
  that calls need, once, and starts their workers.
- `thread`: in a new thread of the application, which executes one call and ends.

A helper and its workers end when the application exits. After changing a module that calls use,
restart the application. When a VPN is taken down or recreated, its helper ends once the calls in
progress have ended.

### Choosing a Method

Use `process` unless its cost is too high for the number of VPNs or the rate of calls. Use `thread`
only for functions that follow [its rules](#rules-for-thread).

| | `process` | `thread` |
|---|---|---|
| When the timeout is exceeded | The function is killed. | The function may continue to run. Its result is discarded. |
| The application's global variables | Not shared: the worker has its own. | Shared, including any open connection they contain. |
| If the function crashes the Python interpreter | The call raises `VpnCallError`. | The application terminates. |
| Memory | One helper for each VPN used, and one worker for each call in progress. | One thread for each call in progress. |

### Performance

| | `process` | `thread` |
|---|---|---|
| Time of one call | 8 to 9 ms | Less than 1 ms |
| Time of the first call through a VPN | About 100 ms | Less than 1 ms |
| CPU time of 25 simultaneous calls | About 220 ms | About 21 ms |
| Memory of 25 simultaneous calls | 418 MB, of which 299 MB for the helpers | 19 MB |
| Highest rate sustained | 100 to 150 calls per second | 1,200 calls per second |

Measured on a host with 2 CPUs, which also ran the server and other programs. Each call made one
HTTP request, through one of 25 network namespaces, to a server on the same host. The server replied
immediately, except in two tests: 100 ms later for the rate, and 5 s later for the memory, where
each call also held a TLS context. A real VPN adds its network delay equally to both methods.

### Rules for `thread`

A function executed with `thread` must not use:

- **A connection opened outside its own call.** A connection always uses the VPN it was opened
  through. For example, an HTTP library may keep connections open and identify them by address and
  port. If the application uses the same library object for two VPNs in which `10.0.0.5` is assigned
  to different servers, a call through one VPN can reuse the connection opened through the other,
  and send its data to the wrong server.
- **A thread started outside its own call**, such as those of a thread pool. It uses the host's
  network.

VPN Bagpipe cannot prevent either error.

### Stopping at the Timeout

With `thread`, a function is not killed at the timeout: it must stop by itself. [The
request](#the-request) lets it do so. The same function also works with `process`:

```python
from vpn_bagpipe import current_request


def fetch_banner(host, port):
    request = current_request()
    with request.connect(host, port) as sock:  # opened and registered
        data = b''
        while not data.endswith(b'\n'):
            sock.settimeout(request.remaining())
            chunk = sock.recv(1024)
            if not chunk:
                break
            data += chunk
    request.remaining()  # raises TimeoutError if data was cut by the timeout
    return data
```

Registered connections are shut down when the timeout is exceeded, which interrupts any operation
waiting on them, and when the function ends. They therefore cannot be used by a later call. A read
interrupted in this way may return the end of the data instead of raising an exception: call
`remaining()` before using what was read.

The request has no effect on connections that are not registered, or on computations that do not
check `timed_out` or `remaining()`.

## Configuration

VPN Bagpipe reads:

- `/etc/vpn-bagpipe/vpn-bagpipe.cnf`: the `[plugins]` and `[log]` groups. Without the file, a
  group or an option, the defaults apply; any other group or option is refused.
- `/etc/vpn-bagpipe/vpn/`, read by `load_vpn_configs()`: one directory per VPN, named after the
  VPN, holding its configuration file, `vpn.cnf`, and the VPN plugin's files. Everything in it must
  be owned by root and closed to group and others, and nothing in it may be a symbolic link.

### VPN Configuration

Each VPN's configuration file, `vpn.cnf`, has a `[vpn]` group, and nothing else, beside the
type's files:

| Option | Default | Meaning |
|---|---|---|
| `type` | Required | The VPN type: a loaded VPN plugin's id. |
| Others | | The VPN plugin's settings, listed in its README. |

### Plugin Configuration

The `[plugins]` group:

| Option | Default | Meaning |
|---|---|---|
| `load` | Every VPN plugin found | The ids of the VPN plugins loaded on first use, comma-separated. |

```ini
[plugins]
load = vettabase.openvpn
```

### Logging

The `[log]` group configures the `vpn_bagpipe` logger when the package is imported:

| Option | Default | Meaning |
|---|---|---|
| `file` | `log/vpn-bagpipe.err` | Log file, one JSON object per line; relative to `/etc/vpn-bagpipe`. |
| `level` | `NOTE` | Minimum level: `NOTE` < `WARNING` < `ERROR`. |
| `max_bytes` | `10485760` | Size at which the file is rotated. |
| `backup_count` | `10` | Old files kept: `vpn-bagpipe-err.00001`, `.00002`... |

Each line has `time` (UTC), `level`, `logger` and `message`; `vpn` or `plugin` when the record
concerns one; `exception`, with its traceback, for a failure. The file and its directory are
created when the first line is written. To log only warnings and errors, to a custom path:

```ini
[log]
file = /var/log/vpn-bagpipe.err
level = WARNING
```

## VPN Plugins

Each VPN plugin implements one VPN type, named by the VPN plugin's id. Bundled:

| Id | VPN software |
|---|---|
| [`vettabase.openvpn`](src/vpn_bagpipe/plugin/vpn/openvpn/README.md) | OpenVPN |

To write one, see [WRITING-VPN-PLUGINS.md](WRITING-VPN-PLUGINS.md).

## Limitations

The namespace has no route to the internet and cannot reach the host's DNS resolver, so
calls through a VPN use IP addresses, not names.

## Tests

`setup.sh` creates `.venv`, with this package installed from the checkout and pytest. The live
suite tests every VPN up on the host, which must be exactly the ones named in
`VPN_BAGPIPE_TEST_TARGETS`, each with a host behind it that answers ping. Each VPN must be
running and connected and reach its target, while the host's own connections bypass it; it must
be separate from the other VPNs; and it must reconnect after its connection is broken by its
VPN plugin's `testing.break_connection()`, leaving the other VPNs untouched. Run it as root:

```sh
./setup.sh
VPN_BAGPIPE_TEST_TARGETS='<vpn name>=<address>,...' tests/run_all.sh -s
```

The configuration file, VPN directory, VPN plugin and execution method suites need no VPN, and write
only in pytest's temporary directories; every suite reads its configuration file from there, never
from `/etc/vpn-bagpipe`. The execution method suite calls functions through temporary network
namespaces, which have no name on the host. Run them as root:

```sh
.venv/bin/python -m pytest tests/test_config_file.py tests/test_vpn_configs.py tests/test_plugins.py \
    tests/test_execution_methods.py
```

## Static Checks

Before each commit, Ruff checks the staged Python files and ShellCheck the staged Bash scripts.
A finding from either blocks the commit. Nothing is rewritten. Install them once per clone,
after `setup.sh`:

```sh
./pre-commit-setup.sh
```

To check every file: `.venv/bin/pre-commit run --all-files`.

## License

Copyright 2026 Vettabase Ltd.

GNU Affero General Public License, version 3: see [LICENSE](LICENSE).
