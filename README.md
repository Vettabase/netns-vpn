# VPN Bagpipe

VPN Bagpipe allows you to run several VPNs on the same host and use them via the same Python program.
It sets up a tunnel in a Linux network namespace, and it calls Python functions through the desired
tunnel. The namespaces are named `vpn-<name>`. The host's routes, addresses and firewall are never
changed, and they are used for the connections that don't run through VPN Bagpipe.

Traffic for one VPN never goes through another, and never follows the host's routes;
only the tunnel's own connection to its VPN server uses the host's network. Functions executed in a
thread must follow [two rules](#execution-methods) for this to hold.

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

## Use

### Managing VPNs

```python
from vpn_bagpipe import (
    VpnConfig,
    down,
    list_vpns,
    load_vpn_configs,
    reconcile,
    up,
)

# type is a loaded plugin's id; settings and files are the plugin's, listed in its README.
lab = VpnConfig(
    name='lab', type='vettabase.openvpn', settings=settings, files=files
)

# Each function takes state_dir, where the VPNs' files are kept: /run/vpn-bagpipe by default.
up(lab)  # bring up one VPN
print(list_vpns())  # the VPNs up on this host, with their status
down('lab')  # take one VPN down

# Bring up the VPNs passed that are missing, stopped or changed; take down the others.
reconcile([lab])

# The same, for the VPNs configured in /etc/vpn-bagpipe/vpn/ (see Configuration).
reconcile(load_vpn_configs())
```

### Managing VPN Plugins

```python
from vpn_bagpipe import list_plugins, load_plugin, unload_plugin

for plugin in list_plugins():  # every plugin found, loaded or not
    print(
        plugin.info.id,
        plugin.info.version,
        plugin.info.maturity,
        plugin.loaded,
    )
unload_plugin('vettabase.openvpn')  # takes down the VPNs of its type first
load_plugin('vettabase.openvpn')
```

VPN plugins are loaded and unloaded in the calling process only. While a VPN plugin is being
unloaded, `up()` and `reconcile()` skip the VPNs of its type; once those already being brought
up are up, every VPN of its type is taken down and the VPN plugin is unloaded.

### Calling Through a VPN

```python
from vpn_bagpipe import call_in_vpn

# fetch_version must be defined at the top level of an importable module. The positional and
# keyword arguments after it are its own; timeout, in seconds, and execution_method are
# call_in_vpn's.
version = call_in_vpn('lab', fetch_version, '10.0.0.1', port=443, timeout=30)
version = call_in_vpn(
    'lab',
    fetch_version,
    '10.0.0.1',
    port=443,
    timeout=30,
    execution_method='thread',
)
```

The function, its arguments and its result are copied with `pickle`. The function, and the types of
its arguments, must be defined in an importable module, not in the main one. Importing that module
must have no side effects.

#### Execution Methods

`execution_method` selects how the function is executed:

- `process`, the default: in a worker, a new process that executes one call and exits. Each VPN has
  a helper, a process started by the first call through that VPN. The helper imports the modules
  that calls need, once, and starts their workers.
- `thread`: in a new thread of the application, which executes one call and ends.

Both accept the same arguments, return the same results and raise the same exceptions. They differ
as follows:

| | `process` | `thread` |
|---|---|---|
| When the timeout is exceeded | `TimeoutError` is raised and the function is killed. | `TimeoutError` is raised, but the function may continue to run. Its result is discarded. |
| The application's global variables | Not shared: the worker has its own. | Shared, including any open connection they contain. |
| If the function crashes the Python interpreter | The call raises `VpnCallError`. | The application terminates. |
| Memory | One helper for each VPN used, and one worker for each call in progress. | One thread for each call in progress. |
| Time added to each call | About 10 milliseconds; about 100 for the first call through a VPN, which starts its helper. | Less than a millisecond. |

**Use `thread` only for a function that never uses a connection opened, or a thread started, outside
its own call.** A connection always uses the VPN it was opened through. For example, an HTTP library
may keep connections open and identify them by address and port. If the application uses the same
library object for two VPNs in which `10.0.0.5` is assigned to different servers, a call through one
VPN can reuse the connection opened through the other, and send its data to the wrong server.
Likewise, the function must not pass work to threads started outside its own call, such as those of
a thread pool: they use the host's network. VPN Bagpipe cannot prevent either error.

A helper and its workers end when the application exits. After changing a module that calls use,
restart the application. When a VPN is taken down or recreated, its helper ends once the calls in
progress have ended.

#### The Request

With either execution method, the function can obtain the request it belongs to. With `thread`, this
is how it stops at the timeout:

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

| Member | Meaning |
|---|---|
| `vpn` | The VPN's name. |
| `timed_out` | Whether the timeout was exceeded. |
| `remaining()` | The seconds left, or `None` if the call has no timeout. Raises `TimeoutError` if the timeout was exceeded. |
| `connect(host, port)` | Opens a TCP connection, registers it and returns its socket. The seconds left are its timeout. |
| `register(connection)` | Registers a connected socket and returns it. |

Registered connections are shut down when the timeout is exceeded, which interrupts any operation
waiting on them, and when the function ends. They therefore cannot be used by a later call. A read
interrupted in this way may return the end of the data instead of raising an exception: call
`remaining()` before using what was read.

With `thread`, the request has no effect on connections that are not registered, or on
computations that do not check `timed_out` or `remaining()`.

`current_request()` returns `None` outside a call, and in threads that the function starts.

### Connecting Through a VPN

```python
from vpn_bagpipe import connect_in_vpn

# A TCP socket connected to 10.0.0.5:22 through the VPN, used in this process: for example,
# as the sock of an SSH client. timeout bounds the connect, in seconds.
sock = connect_in_vpn('lab', '10.0.0.5', 22, timeout=10)
```

There is no `execution_method`: no function of the application is executed. The application holds
the connection, and must use it only for that VPN.

## Configuration

VPN Bagpipe reads:

- `/etc/vpn-bagpipe/vpn-bagpipe.cnf`: the `[plugins]` and `[log]` groups. Without the file, a
  group or an option, the defaults apply; any other group or option is refused.
- `/etc/vpn-bagpipe/vpn/`, read by `load_vpn_configs()`: one directory per VPN, named after the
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
