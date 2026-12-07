# SPDX-License-Identifier: AGPL-3.0-only
"""The configuration of a VPN, and the OpenVPN file generated from it.

The .ovpn file comes from the VPN's provider and is not trusted: only the directives that
describe the connection are kept, with the values the file gives. Everything that could run
a command, change the host or redirect files elsewhere is dropped.
"""

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .errors import VpnConfigError

NAMESPACE_PREFIX = 'vpn-'

# The namespace is named NAMESPACE_PREFIX + name; a UUID fits.
_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
_FILE_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$')

# Directives that describe the connection, kept with the values the file gives.
_KEPT = frozenset({
    # server and transport
    'client', 'tls-client', 'pull', 'remote', 'port', 'proto', 'nobind', 'remote-random',
    'resolv-retry', 'connect-timeout',
    'server-poll-timeout', 'float', 'ping', 'tun-mtu', 'mssfix',
    'fragment', 'sndbuf', 'rcvbuf',
    # authentication and encryption
    'ca', 'cert', 'key', 'pkcs12', 'extra-certs', 'tls-auth', 'tls-crypt', 'tls-crypt-v2',
    'key-direction', 'remote-cert-tls', 'verify-x509-name', 'tls-version-min',
    'tls-version-max', 'tls-cipher', 'tls-ciphersuites', 'tls-groups', 'cipher', 'data-ciphers',
    'data-ciphers-fallback', 'auth', 'reneg-sec', 'persist-key', 'auth-nocache',
    # compression framing
    'comp-lzo', 'compress',
})

# Kept directives whose first argument is a file, which can also be given inline.
_FILE_DIRECTIVES = frozenset({
    'ca', 'cert', 'key', 'pkcs12', 'extra-certs', 'tls-auth', 'tls-crypt', 'tls-crypt-v2',
})

# The longest pause between two attempts to connect, in seconds. OpenVPN doubles the pause
# after each failed attempt, up to 300 s by default.
_MAX_RETRY_INTERVAL = 60
# OpenVPN's first pause when the file gives none.
_DEFAULT_RETRY_INTERVAL = 1

# Seconds without a packet from the server after which OpenVPN reconnects, unless the VPN's
# configuration gives another value.
DEFAULT_PING_RESTART = 60


@dataclass(frozen=True)
class VpnConfig:
    """An OpenVPN VPN, as the caller configures it.

    name: names the namespace, vpn-<name>.
    ovpn: the text of the .ovpn file supplied by the provider.
    files: the files the .ovpn file names by path, keyed by file name.
    username, password: given together, when the VPN asks for them.
    key_passphrase: when the private key is protected by one.
    ping_restart: seconds without a packet from the server after which OpenVPN reconnects.
        It replaces whatever the server pushes or the .ovpn file sets.
    """

    name: str
    ovpn: str
    files: dict[str, bytes] = field(default_factory=dict)
    username: str | None = None
    password: str | None = None
    key_passphrase: str | None = None
    ping_restart: int = DEFAULT_PING_RESTART

    def __post_init__(self):
        if not _NAME_RE.match(self.name):
            raise VpnConfigError(f'Invalid VPN name: {self.name!r}')
        if type(self.ping_restart) is not int or self.ping_restart < 1:
            raise VpnConfigError(f'VPN {self.name}: ping_restart must be a positive integer')
        if (self.username is None) != (self.password is None):
            raise VpnConfigError(f'VPN {self.name}: username and password go together')
        for label, value in (('username', self.username), ('password', self.password),
                             ('key_passphrase', self.key_passphrase)):
            if value is not None and ('\n' in value or '\r' in value or not value):
                raise VpnConfigError(f'VPN {self.name}: invalid {label}')
        for file_name in self.files:
            if not _FILE_NAME_RE.match(file_name):
                raise VpnConfigError(f'VPN {self.name}: invalid file name {file_name!r}')

    @property
    def namespace(self) -> str:
        return NAMESPACE_PREFIX + self.name


def validate_name(name: str) -> None:
    if not _NAME_RE.match(name):
        raise VpnConfigError(f'Invalid VPN name: {name!r}')


@dataclass(frozen=True)
class RenderedConfig:
    """The OpenVPN configuration, and the files it uses, to write in the VPN's directory.

    files maps a path relative to that directory to its content; all are private to root.
    """

    text: str
    files: dict[str, bytes]


def render(config: VpnConfig, *, vpn_dir: Path, up_command: list[str],
           pid_file: Path, log_file: Path) -> RenderedConfig:
    """Generate the OpenVPN configuration for config, to be written in vpn_dir."""
    directives, inline = _parse(config)
    lines = []
    files = {}
    retry_interval = _DEFAULT_RETRY_INTERVAL
    max_retry_interval = _MAX_RETRY_INTERVAL

    for tokens in directives:
        directive = tokens[0]
        if directive == 'connect-retry':
            # The provider's pauses are kept, within the cap.
            try:
                retry_interval = int(tokens[1])
                if len(tokens) > 2:
                    max_retry_interval = min(int(tokens[2]), _MAX_RETRY_INTERVAL)
            except (IndexError, ValueError):
                raise VpnConfigError(f'VPN {config.name}: invalid connect-retry') from None
            continue
        if directive == 'keepalive':
            # keepalive <ping> <ping-restart>: ping-restart is the VPN configuration's.
            if len(tokens) != 3:
                raise VpnConfigError(f'VPN {config.name}: invalid keepalive')
            lines.append(_join(['ping', tokens[1]]))
            continue
        if directive in ('dev', 'dev-type'):
            # Only a tun device can carry the namespace's routes; 'dev tun' is added below.
            if len(tokens) != 2 or not tokens[1].startswith('tun'):
                raise VpnConfigError(f'VPN {config.name}: only tun devices are supported')
            continue
        if directive not in _KEPT:
            continue
        if directive in _FILE_DIRECTIVES:
            if len(tokens) < 2:
                raise VpnConfigError(f'VPN {config.name}: {directive} names no file')
            if tokens[1] == '[inline]':
                # The <directive> block is the directive; a direction becomes key-direction.
                if len(tokens) > 2:
                    lines.append(_join(['key-direction', *tokens[2:]]))
                continue
            file_name = Path(tokens[1]).name
            if file_name not in config.files:
                raise VpnConfigError(f'VPN {config.name}: {directive} names {file_name}, '
                                     'which was not passed')
            files[f'files/{file_name}'] = config.files[file_name]
            tokens = [directive, str(vpn_dir / 'files' / file_name), *tokens[2:]]
        lines.append(_join(tokens))

    for tag, body in inline.items():
        if tag in _FILE_DIRECTIVES:
            lines.append(f'<{tag}>\n{body}\n</{tag}>')

    if not any(tokens[0] == 'remote' for tokens in directives):
        raise VpnConfigError(f'VPN {config.name}: no remote')

    lines += [
        'dev tun',
        'disable-dco',
        'ifconfig-noexec',
        'route-noexec',
        # Unattended: an authentication failure, such as a server still holding the session
        # a restart left, is retried rather than ending OpenVPN.
        'auth-retry nointeract',
        _join(['connect-retry', str(min(retry_interval, max_retry_interval)),
               str(max_retry_interval)]),
        'script-security 2',
        _join(['up', ' '.join(_quote(arg) for arg in up_command)]),
        'pull-filter ignore "dhcp-option"',
        'pull-filter ignore "dns"',
        'pull-filter ignore "ping-restart"',
        _join(['ping-restart', str(config.ping_restart)]),
        'verb 3',
        _join(['daemon', f'openvpn-{config.namespace}']),
        _join(['writepid', str(pid_file)]),
        _join(['log-append', str(log_file)]),
    ]
    if config.username is not None:
        files['auth'] = f'{config.username}\n{config.password}\n'.encode()
        lines.append(_join(['auth-user-pass', str(vpn_dir / 'auth')]))
    if config.key_passphrase is not None:
        files['askpass'] = f'{config.key_passphrase}\n'.encode()
        lines.append(_join(['askpass', str(vpn_dir / 'askpass')]))

    return RenderedConfig(text='\n'.join(lines) + '\n', files=files)


def _parse(config: VpnConfig) -> tuple[list[list[str]], dict[str, str]]:
    """The directives of the .ovpn file, as token lists, and its inline blocks by tag."""
    directives = []
    inline = {}
    lines = iter(config.ovpn.splitlines())
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped[0] in '#;':
            continue
        block = re.fullmatch(r'<([A-Za-z0-9-]+)>', stripped)
        if block:
            tag = block.group(1)
            if tag == 'connection':
                raise VpnConfigError(f'VPN {config.name}: <connection> blocks are not supported')
            body = []
            for inner in lines:
                if inner.strip() == f'</{tag}>':
                    break
                body.append(inner)
            else:
                raise VpnConfigError(f'VPN {config.name}: <{tag}> is not closed')
            inline[tag] = '\n'.join(body)
            continue
        try:
            directives.append(shlex.split(stripped))
        except ValueError as exc:
            raise VpnConfigError(f'VPN {config.name}: cannot parse {stripped!r}: {exc}') from exc
    return directives, inline


def _quote(token: str) -> str:
    """A token as OpenVPN reads it back: double-quoted when it holds spaces or quotes."""
    if token and not re.search(r'[\s"\'\\#;]', token):
        return token
    return '"' + token.replace('\\', '\\\\').replace('"', '\\"') + '"'


def _join(tokens: list[str]) -> str:
    return ' '.join(_quote(token) for token in tokens)
