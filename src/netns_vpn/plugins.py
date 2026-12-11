# SPDX-License-Identifier: AGPL-3.0-only
"""VPN plugins: each implements one VPN type, whose name is the VPN plugin's id.

A VPN plugin is a directory under plugin/vpn/, versioned with the package, or under
plugin/vpn/gitignored/, which is not. The directory is a Python package whose VPN_TYPE is an
instance of VpnType, and it holds plugin.toml, the plugin's metadata.

The first time VPN plugins are used, the ones CONFIG_FILE lists in [plugins] load are loaded,
or every VPN plugin found when it lists none. Afterwards, VPN plugins are loaded, unloaded and
listed at runtime, in this process.

While a VPN plugin is being unloaded, VPNs of its type are not brought up; once those being
brought up are, every VPN of its type is taken down, and then the VPN plugin is unloaded.

A plugin's code runs as root, so it is loaded only when the package's directory, the plugin
directories and everything in the plugin are owned by root or by the user running this process,
writable by no one else, and not symbolic links.

Logged to the netns_vpn logger, each record with the plugin's id as `plugin`: what
load_plugin() and unload_plugin() change, at INFO; their failures, at ERROR, with the exception.
"""

import importlib
import logging
import os
import re
import stat
import sys
import threading
import tomllib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from . import config_file
from .config import DEFAULT_STATE_DIR
from .errors import VpnConfigError, VpnError
from .vpn_type import VpnType

MATURITIES = ('experimental', 'development', 'stable')

_PACKAGE_DIR = Path(__file__).parent
_PLUGIN_DIR = _PACKAGE_DIR / 'plugin' / 'vpn'
_GITIGNORED = 'gitignored'
_MODULE_PREFIX = f'{__package__}.plugin.vpn'
_METADATA_FILE = 'plugin.toml'

# The id names the VPN type, which the core records in each VPN's directory.
_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
_TEXT_FIELDS = (
    'name',
    'description',
    'version',
    'author',
    'license',
    'maturity',
)

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PluginInfo:
    """A plugin's metadata, from its plugin.toml, where only id is required.

    id: unique among plugins; a VPN plugin's id names the VPN type it implements. Best started
        with the name of the organisation that writes it: <organisation>.<name>.
    name, description, version, author: free text.
    license: an SPDX license expression.
    maturity: one of MATURITIES.
    links: URLs by name, such as source or documentation.
    directory: the plugin's directory.
    """

    id: str
    directory: Path
    name: str = ''
    description: str = ''
    version: str = ''
    author: str = ''
    license: str = ''
    maturity: str = ''
    links: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PluginStatus:
    """info: the VPN plugin's metadata. loaded: its VPN type can be used in this process."""

    info: PluginInfo
    loaded: bool


@dataclass(frozen=True)
class _Found:
    info: PluginInfo
    module: str


@dataclass(frozen=True)
class _Loaded:
    info: PluginInfo
    module: str
    vpn_type: VpnType


_lock = threading.RLock()
# Notified when a VPN plugin stops being used to bring a VPN up, or stops being unloaded.
_changed = threading.Condition(_lock)
_loaded: dict[str, _Loaded] = {}
_started = False
# The VPN plugins being unloaded.
_unloading: set[str] = set()
# For each VPN plugin, how many VPNs of its type are being brought up.
_bringing_up: dict[str, int] = {}


def list_plugins() -> list[PluginStatus]:
    """The VPN plugins found, and those loaded whose directory has since been removed. A loaded
    VPN plugin's metadata is the one read when it was loaded.
    """
    try:
        with _lock:
            _start()
            found = _discover()
            infos = {
                plugin_id: plugin.info for plugin_id, plugin in found.items()
            }
            infos.update(
                {
                    plugin_id: plugin.info
                    for plugin_id, plugin in _loaded.items()
                }
            )
            return [
                PluginStatus(
                    info=infos[plugin_id], loaded=plugin_id in _loaded
                )
                for plugin_id in sorted(infos)
            ]
    except Exception:
        _log.exception('Cannot list the plugins')
        raise


def load_plugin(plugin_id: str) -> None:
    """Load the VPN plugin, unless it is loaded already."""
    try:
        with _lock:
            _start()
            if plugin_id in _loaded:
                _log.info(
                    'Plugin %s: loaded already',
                    plugin_id,
                    extra={'plugin': plugin_id},
                )
                return
            found = _discover()
            if plugin_id not in found:
                raise VpnError(
                    f'No plugin {plugin_id!r}; found: {", ".join(sorted(found))}'
                )
            _load(found[plugin_id])
    except Exception:
        _log.exception(
            'Plugin %s: cannot load it', plugin_id, extra={'plugin': plugin_id}
        )
        raise


def unload_plugin(plugin_id: str, state_dir: Path = DEFAULT_STATE_DIR) -> None:
    """Unload the VPN plugin, unless it is not loaded. From now on, VPNs of its type are not
    brought up; once those being brought up are, every VPN of its type with a directory under
    state_dir is taken down, and the VPN plugin is unloaded.
    """
    try:
        with _lock:
            _start()
            while plugin_id in _unloading:
                _changed.wait()
            if plugin_id not in _loaded:
                if plugin_id not in _discover():
                    raise VpnError(f'No plugin {plugin_id!r}')
                _log.info(
                    'Plugin %s: not loaded',
                    plugin_id,
                    extra={'plugin': plugin_id},
                )
                return
            _unloading.add(plugin_id)
        try:
            with _lock:
                while _bringing_up.get(plugin_id):
                    _changed.wait()
            # Imported here: the manager imports this module.
            from .manager import down_vpns_of_type

            down_vpns_of_type(plugin_id, state_dir)
            with _lock:
                _forget_modules(_loaded.pop(plugin_id).module)
        finally:
            with _lock:
                _unloading.discard(plugin_id)
                _changed.notify_all()
    except Exception:
        _log.exception(
            'Plugin %s: cannot unload it',
            plugin_id,
            extra={'plugin': plugin_id},
        )
        raise
    _log.info('Plugin %s: unloaded', plugin_id, extra={'plugin': plugin_id})


@contextmanager
def vpn_type_to_bring_up(plugin_id: str) -> Iterator[VpnType | None]:
    """The VPN type of a loaded VPN plugin, to bring a VPN up within the block: the VPN plugin is
    not unloaded before the block ends. None while the VPN plugin is being unloaded: the VPN is
    not to be brought up.
    """
    with _lock:
        if plugin_id in _unloading:
            vpn_type = None
        else:
            vpn_type = get_vpn_type(plugin_id)
            _bringing_up[plugin_id] = _bringing_up.get(plugin_id, 0) + 1
    try:
        yield vpn_type
    finally:
        if vpn_type is not None:
            with _lock:
                _bringing_up[plugin_id] -= 1
                if not _bringing_up[plugin_id]:
                    del _bringing_up[plugin_id]
                _changed.notify_all()


def get_vpn_type(plugin_id: str) -> VpnType:
    """The VPN type of a loaded VPN plugin."""
    with _lock:
        _start()
        loaded = _loaded.get(plugin_id)
        if loaded is None:
            raise VpnConfigError(
                f'Unknown VPN type {plugin_id!r}; loaded plugins: '
                f'{", ".join(sorted(_loaded))}'
            )
        return loaded.vpn_type


def _start() -> None:
    """Load the VPN plugins CONFIG_FILE lists, or every VPN plugin found, the first time VPN
    plugins are used.
    """
    global _started
    if _started:
        return
    found = _discover()
    wanted = _configured()
    if wanted is None:
        wanted = list(found)
    unknown = [plugin_id for plugin_id in wanted if plugin_id not in found]
    if unknown:
        raise VpnConfigError(
            f'{config_file.CONFIG_FILE}: [plugins] load lists '
            f'{", ".join(unknown)}, not found; found: {", ".join(sorted(found))}'
        )
    for plugin_id in wanted:
        if plugin_id not in _loaded:
            _load(found[plugin_id])
    _started = True


def _configured() -> list[str] | None:
    """The ids CONFIG_FILE lists in [plugins] load; None when it lists none."""
    parser = config_file.read_config_file()
    if not parser.has_option('plugins', 'load'):
        return None
    return [
        plugin_id.strip()
        for plugin_id in parser['plugins']['load'].split(',')
        if plugin_id.strip()
    ]


def _discover() -> dict[str, _Found]:
    """The VPN plugins in the VPN plugin directories, by id."""
    found: dict[str, _Found] = {}
    for parent, prefix in (
        (_PLUGIN_DIR, _MODULE_PREFIX),
        (_PLUGIN_DIR / _GITIGNORED, f'{_MODULE_PREFIX}.{_GITIGNORED}'),
    ):
        if not parent.is_dir():
            continue
        for directory in sorted(parent.iterdir()):
            if (
                not directory.is_dir()
                or directory.name.startswith('.')
                or directory.name == '__pycache__'
                or (parent == _PLUGIN_DIR and directory.name == _GITIGNORED)
            ):
                continue
            if not directory.name.isidentifier():
                raise VpnError(
                    f'{directory}: a plugin directory is named as a Python package'
                )
            info = _read_metadata(directory)
            if info.id in found:
                raise VpnError(
                    f'{found[info.id].info.directory} and {directory} are both '
                    f'plugin {info.id}'
                )
            found[info.id] = _Found(
                info=info, module=f'{prefix}.{directory.name}'
            )
    return found


def _read_metadata(directory: Path) -> PluginInfo:
    path = directory / _METADATA_FILE
    try:
        with path.open('rb') as file:
            data = tomllib.load(file)
    except FileNotFoundError:
        raise VpnError(
            f'{directory} has no {_METADATA_FILE}: it is not a plugin'
        ) from None
    except tomllib.TOMLDecodeError as exc:
        raise VpnError(f'{path}: {exc}') from None

    unknown = data.keys() - {'id', 'links', *_TEXT_FIELDS}
    if unknown:
        raise VpnError(f'{path}: unknown keys {", ".join(sorted(unknown))}')
    plugin_id = data.get('id')
    if not isinstance(plugin_id, str) or not _ID_RE.match(plugin_id):
        raise VpnError(f'{path}: invalid or missing id')
    for key in _TEXT_FIELDS:
        if not isinstance(data.get(key, ''), str):
            raise VpnError(f'{path}: {key} is not a string')
    if data.get('maturity', '') not in ('', *MATURITIES):
        raise VpnError(f'{path}: maturity is one of {", ".join(MATURITIES)}')
    links = data.get('links', {})
    if not isinstance(links, dict) or not all(
        isinstance(value, str) for value in links.values()
    ):
        raise VpnError(f'{path}: links is a table of URLs by name')

    return PluginInfo(
        id=plugin_id,
        directory=directory,
        links=MappingProxyType(dict(links)),
        **{key: data.get(key, '') for key in _TEXT_FIELDS},
    )


def _load(plugin: _Found) -> None:
    plugin_id = plugin.info.id
    _check_trusted(plugin.info.directory)
    # A VPN plugin added since the last import is otherwise not seen.
    importlib.invalidate_caches()
    try:
        module = importlib.import_module(plugin.module)
        vpn_type = getattr(module, 'VPN_TYPE', None)
        if not isinstance(vpn_type, VpnType):
            raise VpnError(
                f'Plugin {plugin_id}: {plugin.module}.VPN_TYPE is not a VpnType'
            )
    except BaseException:
        _forget_modules(plugin.module)
        raise
    _loaded[plugin_id] = _Loaded(
        info=plugin.info, module=plugin.module, vpn_type=vpn_type
    )
    _log.info(
        'Plugin %s: loaded, version %s, from %s',
        plugin_id,
        plugin.info.version or '-',
        plugin.info.directory,
        extra={'plugin': plugin_id},
    )


def _check_trusted(directory: Path) -> None:
    """Refuse a plugin that someone other than root or this process's user could change."""
    paths = [_PACKAGE_DIR, _PACKAGE_DIR / 'plugin', _PLUGIN_DIR]
    if directory.parent != _PLUGIN_DIR:
        paths.append(directory.parent)
    paths.append(directory)
    for root, dir_names, file_names in os.walk(directory):
        paths.extend(Path(root, name) for name in (*dir_names, *file_names))

    owners = {0, os.geteuid()}
    for path in paths:
        mode = os.lstat(path)
        if stat.S_ISLNK(mode.st_mode):
            raise VpnError(
                f'{path} is a symbolic link: plugin {directory.name} is not loaded'
            )
        if mode.st_uid not in owners:
            raise VpnError(
                f'{path} is owned by uid {mode.st_uid}: plugin {directory.name} is '
                'not loaded'
            )
        if mode.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise VpnError(
                f'{path} is writable by its group or others: plugin '
                f'{directory.name} is not loaded'
            )


def _forget_modules(module: str) -> None:
    """Remove the plugin's modules from sys.modules, so that the next load imports them
    again.
    """
    for name in [
        name
        for name in sys.modules
        if name == module or name.startswith(f'{module}.')
    ]:
        del sys.modules[name]
