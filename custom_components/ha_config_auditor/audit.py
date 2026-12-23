"""Server-side configuration checks for Config Auditor.

Every check reads real Home Assistant state (auth providers, users, the running
HTTP server, configuration files) and returns an explicit status. A check that
cannot run returns ``skipped`` with the reason instead of a silent pass.
Secret values are never read into a result: the YAML scan reports file, line
and key only.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import ipaddress
import logging
import os
from pathlib import Path
import re
import stat
from typing import Any
import unicodedata
from urllib.parse import unquote_to_bytes, urlparse

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    SCAN_MAX_DEPTH,
    SCAN_MAX_FILE_BYTES,
    SCAN_MAX_FILES,
    SCAN_MAX_REPORTED,
    VERSION,
)

_LOGGER = logging.getLogger(__name__)

STATUS_PASS = "pass"
STATUS_WARNING = "warning"
STATUS_FAIL = "fail"
STATUS_INFO = "info"
STATUS_SKIPPED = "skipped"

_SKIP_DIRS = frozenset(
    {
        "custom_components",
        "deps",
        "www",
        "tts",
        "backups",
        "node_modules",
        "blueprints",
        "__pycache__",
    }
)
_SECRET_KEY_RE = re.compile(
    r"^\s*(?:-\s+)?(?P<key>[A-Za-z0-9_]*?(?:password|passwd|api_key|apikey|token|"
    r"client_secret|secret|access_key|private_key|auth_key))\s*:\s*(?P<value>.*?)\s*$",
    re.IGNORECASE,
)
_SAFE_VALUE_PREFIXES = ("!secret", "!env_var", "!include", "{{", "{%", "\"{{", "'{{", "#")
_EMPTY_VALUES = frozenset({"", '""', "''", "null", "~", "[]", "{}", "|", ">", "|-", ">-"})


@dataclass(slots=True)
class Finding:
    """One audit result."""

    id: str
    status: str
    title: str
    detail: str
    fix: str | None = None
    category: str = "security"
    evidence: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict."""
        return {
            "id": self.id,
            "status": self.status,
            "title": self.title,
            "detail": self.detail,
            "fix": self.fix,
            "category": self.category,
            "evidence": self.evidence,
        }


def _count(count, one: str, other: str) -> str:
    """English count with the right noun: "1 file", "3 files" (6.2.6)."""
    return f"{count} {one if count == 1 else other}"


_LOCAL_NETWORKS = tuple(ipaddress.ip_network(net) for net in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.168.0.0/16", "::1/128", "fc00::/7", "fe80::/10"))
# *.ts.net is a name in the user's own Tailscale network, like its 100.64.0.0/10 addresses.
_LOCAL_SUFFIXES = (".local", ".localdomain", ".lan", ".home", ".internal", ".home.arpa", ".ts.net")
# What a browser does not accept in a host name.
_NOT_IN_HOST = re.compile(r"[\x00-\x20\x7f#%/:<>?@\[\\\]^|]")


def _browser_host(url: str) -> str:
    """The host of an http(s) URL as a browser reads it; ValueError when it reads none.

    A browser takes "\\" for "/", any number of slashes after the scheme, percent
    codes and full-width characters in the host, and no port above 65535.
    """
    text = re.sub(r"[\t\r\n]", "", url.strip("".join(map(chr, range(33))))).replace("\\", "/")
    match = re.match(r"https?:/*([^/?#]*)", text, re.IGNORECASE)
    if match is None:
        raise ValueError("not an http address")
    authority = match[1].rpartition("@")[2]
    parts = re.fullmatch(r"(\[[^\]]*\]|[^:]*)(?::([0-9]*))?", authority)
    if parts is None or int(parts[2] or 0) > 65535:
        raise ValueError("not a host and a port")
    if parts[1].startswith("["):
        if "%" in parts[1]:
            raise ValueError("a browser takes no zone")
        return str(ipaddress.IPv6Address(parts[1][1:-1]))
    host = unicodedata.normalize("NFKC", unquote_to_bytes(parts[1]).decode("utf-8"))
    host = host.replace("\u3002", ".").replace("\u00ad", "").lower()
    if not host or _NOT_IN_HOST.search(host):
        raise ValueError("not a host name")
    return host


def _ipv4_from_numbers(host: str) -> str:
    """One to four decimal, octal or hexadecimal numbers as an IPv4 address."""
    parts = host.split(".")
    if len(parts) > 4:
        raise ValueError("too many numbers")
    numbers = []
    for part in parts:
        if re.fullmatch(r"0x[0-9a-f]*", part):
            numbers.append(int(part[2:] or "0", 16))
        elif re.fullmatch(r"[0-9]+", part):
            numbers.append(int(part, 8 if len(part) > 1 and part[0] == "0" else 10))
        else:
            raise ValueError("not a number")
    *first, last = numbers
    if any(number > 255 for number in first) or last >= 256 ** (4 - len(first)):
        raise ValueError("number too large")
    return str(ipaddress.IPv4Address(sum(number << (24 - 8 * at) for at, number in enumerate(first)) + last))


def is_local_url(url: str) -> bool:
    """Whether the host of a URL is only reachable at home (or in a private overlay network).

    The same rules as caLocalUrl in the card; both are tested on
    tests/fixtures/local-addresses.json (6.2.7).
    """
    try:
        host = _browser_host(url).removesuffix(".")
    except ValueError:
        return False
    if not host:
        return False
    if ":" not in host and re.fullmatch(r"[0-9]+|0x[0-9a-f]*", host.rpartition(".")[2]):
        # An IPv4 address, also in its short forms: 127.1, 0x7f000001, 2130706433.
        try:
            host = _ipv4_from_numbers(host)
        except ValueError:
            return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return ":" not in host and ("." not in host or host == "home.arpa" or host.endswith(_LOCAL_SUFFIXES))
    address = getattr(address, "ipv4_mapped", None) or address
    return any(address in network for network in _LOCAL_NETWORKS)


async def _check_auth_providers(hass: HomeAssistant) -> list[Finding]:
    providers = list(hass.auth.auth_providers)
    types = sorted({provider.type for provider in providers})
    findings: list[Finding] = []
    if not providers:
        return [Finding("auth_providers", STATUS_SKIPPED, "Login providers could not be assessed", "No active provider was visible when this audit ran.", evidence={"providers": types})]
    for provider in providers:
        if provider.type == "legacy_api_password":
            findings.append(
                Finding(
                    "auth_legacy_api_password",
                    STATUS_FAIL,
                    "Legacy API password login is enabled",
                    "The legacy_api_password auth provider lets anyone who knows one shared password log in.",
                    "Remove the legacy_api_password provider from homeassistant: auth_providers and use user accounts with long-lived tokens.",
                    evidence={"providers": types},
                )
            )
        elif provider.type == "trusted_networks":
            bypass = bool(provider.config.get("allow_bypass_login"))
            networks = [str(net) for net in provider.config.get("trusted_networks", [])]
            findings.append(
                Finding(
                    "auth_trusted_networks",
                    STATUS_FAIL if bypass else STATUS_WARNING,
                    "Trusted networks login is enabled"
                    + (" with login bypass" if bypass else ""),
                    "Devices in these networks can log in without a password"
                    + (" and skip the login screen." if bypass else "."),
                    "Limit trusted_networks to single, fixed addresses (for example a wall tablet) and avoid allow_bypass_login.",
                    evidence={"networks": networks, "allow_bypass_login": bypass},
                )
            )
    if not findings:
        findings.append(
            Finding(
                "auth_providers",
                STATUS_PASS,
                "No legacy API password or trusted-network login provider detected",
                "Enabled auth providers: " + (", ".join(types) or "none") + ".",
                evidence={"providers": types},
            )
        )
    return findings


async def _check_admin_mfa(hass: HomeAssistant) -> list[Finding]:
    users = await hass.auth.async_get_users()
    admins = [
        user
        for user in users
        if user.is_active and not user.system_generated and user.is_admin
    ]
    remote_admins = [user for user in admins if not getattr(user, "local_only", False)]
    missing: list[str] = []
    for user in remote_admins:
        enabled = await hass.auth.async_get_enabled_mfa(user)
        if not enabled:
            missing.append(user.name or user.id)
    evidence = {
        "admins": len(admins),
        "remote_admins": len(remote_admins),
        "without_mfa": missing,
        "mfa_modules": [module.id for module in hass.auth.auth_mfa_modules],
    }
    if not remote_admins:
        return [
            Finding(
                "auth_admin_mfa",
                STATUS_PASS,
                "No administrator can log in from outside the local network",
                "All active administrators are restricted to local access.",
                evidence=evidence,
            )
        ]
    if missing:
        return [
            Finding(
                "auth_admin_mfa",
                STATUS_WARNING,
                _count(len(missing), "administrator", "administrators") + " without two-factor authentication",
                "Administrators without MFA: " + ", ".join(missing) + ".",
                "Each administrator can enable two-factor authentication in their profile (Security → Multi-factor authentication modules).",
                evidence=evidence,
            )
        ]
    return [
        Finding(
            "auth_admin_mfa",
            STATUS_PASS,
            "All administrators use two-factor authentication",
            _count(len(remote_admins), "administrator has", "administrators have") + " an MFA module enabled.",
            evidence=evidence,
        )
    ]


def _remote_ui_url(hass: HomeAssistant) -> str | None:
    """Return the Home Assistant Cloud remote UI URL when remote access is on."""
    if "cloud" not in hass.config.components:
        return None
    try:
        from homeassistant.components.cloud import async_remote_ui_url  # noqa: PLC0415

        return async_remote_ui_url(hass)
    except Exception:  # noqa: BLE001 - CloudNotAvailable or an older cloud API
        return None


async def _check_transport(hass: HomeAssistant) -> list[Finding]:
    api = hass.config.api
    use_ssl = bool(api and api.use_ssl)
    external = hass.config.external_url
    parsed = urlparse(external) if external else None
    remote_ui = _remote_ui_url(hass)
    evidence = {
        "serves_https": use_ssl,
        "external_url_scheme": parsed.scheme if parsed else None,
        "cloud_remote_ui": bool(remote_ui),
    }
    if use_ssl:
        return [
            Finding(
                "http_transport",
                STATUS_PASS,
                "Home Assistant serves HTTPS",
                "The built-in web server uses a TLS certificate.",
                category="network",
                evidence=evidence,
            )
        ]
    if parsed and parsed.scheme == "https":
        return [
            Finding(
                "http_transport",
                STATUS_INFO,
                "External URL is configured for HTTPS",
                "The configured external URL uses HTTPS; this check did not test the proxy or certificate from outside the network.",
                category="network",
                evidence=evidence,
            )
        ]
    if remote_ui and not (parsed and parsed.scheme == "http" and not is_local_url(external)):
        return [
            Finding(
                "http_transport",
                STATUS_PASS,
                "Remote access uses Home Assistant Cloud (HTTPS)",
                "Remote access goes through the encrypted Home Assistant Cloud connection; the local network uses plain HTTP.",
                category="network",
                evidence=evidence,
            )
        ]
    if parsed and parsed.scheme == "http" and not is_local_url(external):
        return [
            Finding(
                "http_transport",
                STATUS_FAIL,
                "External URL uses plain HTTP",
                "Logins and tokens sent to the external URL are not encrypted.",
                "Put Home Assistant behind HTTPS (reverse proxy, Home Assistant Cloud or a certificate) and update the external URL.",
                category="network",
                evidence=evidence,
            )
        ]
    return [
        Finding(
            "http_transport",
            STATUS_INFO,
            "Home Assistant is served over plain HTTP on the local network",
            "No external HTTPS URL is configured. This is fine for local-only use.",
            "If you open Home Assistant to the internet, use HTTPS.",
            category="network",
            evidence=evidence,
        )
    ]


async def _check_trusted_proxies(hass: HomeAssistant) -> list[Finding]:
    server = getattr(hass, "http", None)
    if server is None or not hasattr(server, "trusted_proxies"):
        return [
            Finding(
                "http_trusted_proxies",
                STATUS_SKIPPED,
                "Trusted proxies could not be read",
                "The HTTP server is not available yet.",
                category="network",
            )
        ]
    proxies = [ipaddress.ip_network(net) for net in server.trusted_proxies or []]
    listed = [str(net) for net in proxies]
    if not proxies:
        return [
            Finding(
                "http_trusted_proxies",
                STATUS_PASS,
                "No reverse proxy is trusted",
                "X-Forwarded-For headers are not trusted from any address.",
                category="network",
                evidence={"trusted_proxies": listed},
            )
        ]
    everyone = [str(net) for net in proxies if net.prefixlen == 0]
    broad_public = [
        str(net)
        for net in proxies
        if net.prefixlen and not net.is_private and net.prefixlen < (24 if net.version == 4 else 64)
    ]
    if everyone:
        return [
            Finding(
                "http_trusted_proxies",
                STATUS_FAIL,
                "Every address is trusted as a proxy",
                "trusted_proxies contains " + ", ".join(everyone) + ", so any client can fake its IP address and bypass IP bans.",
                "List only the address of your reverse proxy in trusted_proxies.",
                category="network",
                evidence={"trusted_proxies": listed},
            )
        ]
    if broad_public:
        return [
            Finding(
                "http_trusted_proxies",
                STATUS_WARNING,
                "Large public networks are trusted as proxies",
                "trusted_proxies includes " + ", ".join(broad_public) + ".",
                "Narrow trusted_proxies to the exact proxy addresses.",
                category="network",
                evidence={"trusted_proxies": listed},
            )
        ]
    return [
        Finding(
            "http_trusted_proxies",
            STATUS_PASS,
            "Trusted proxies are limited to bounded networks or addresses",
            "Trusted proxies: " + ", ".join(listed) + ".",
            category="network",
            evidence={"trusted_proxies": listed},
        )
    ]


def _ban_state(app: Any) -> tuple[bool, int | None, int | None]:
    """Return (ban_enabled, login_threshold, banned_count) across HA versions."""
    manager_key: Any = "ha_banned_ips_manager"
    threshold_key: Any = "ban_manager.ip_bans_lookup"
    try:
        from homeassistant.components.http.ban import (  # noqa: PLC0415
            KEY_BAN_MANAGER,
            KEY_LOGIN_THRESHOLD,
        )

        manager_key, threshold_key = KEY_BAN_MANAGER, KEY_LOGIN_THRESHOLD
    except ImportError:  # pragma: no cover - very old cores used string keys
        pass
    if manager_key not in app:
        return False, None, None
    manager = app[manager_key]
    threshold = app.get(threshold_key)
    banned = len(getattr(manager, "ip_bans_lookup", {}) or {})
    return True, threshold, banned


async def _check_ip_ban(hass: HomeAssistant) -> list[Finding]:
    server = getattr(hass, "http", None)
    app = getattr(server, "app", None)
    if app is None:
        return [
            Finding(
                "http_ip_ban",
                STATUS_SKIPPED,
                "IP ban settings could not be read",
                "The HTTP server is not available yet.",
                category="network",
            )
        ]
    enabled, threshold, banned = _ban_state(app)
    exposed = bool(hass.config.external_url) or bool(_remote_ui_url(hass))
    evidence = {"enabled": enabled, "login_attempts_threshold": threshold, "banned_ips": banned, "reachable_remotely": exposed}
    if enabled and threshold is not None and threshold >= 1:
        return [
            Finding(
                "http_ip_ban",
                STATUS_PASS,
                "Failed logins lead to an IP ban",
                f"An address is banned after {_count(threshold, 'failed login attempt', 'failed login attempts')}. Banned addresses: {banned}.",
                category="network",
                evidence=evidence,
            )
        ]
    return [
        Finding(
            "http_ip_ban",
            STATUS_WARNING if exposed else STATUS_INFO,
            "Failed logins do not lead to an IP ban",
            "ip_ban_enabled is off or login_attempts_threshold is not set, so password guessing is not throttled.",
            "Set ip_ban_enabled: true and login_attempts_threshold (for example 5) in the http: section.",
            category="network",
            evidence=evidence,
        )
    ]


def _scan_plaintext_secrets(config_dir: str) -> dict[str, Any]:
    root = Path(config_dir)
    matches: list[dict[str, Any]] = []
    total = 0
    scanned = 0
    skipped_files = 0
    truncated = False
    if not root.is_dir():
        return {"files_scanned": 0, "files_skipped": 0, "total": 0, "matches": [], "truncated": False, "complete": False}
    def on_directory_read_error(_error: OSError) -> None:
        nonlocal skipped_files
        # os.walk otherwise silently drops unreadable selected subtrees.
        skipped_files += 1

    for current, dirs, files in os.walk(root, onerror=on_directory_read_error, followlinks=False):
        rel_dir = Path(current).relative_to(root)
        depth = 0 if str(rel_dir) == "." else len(rel_dir.parts)
        eligible = sorted(
            d for d in dirs if not d.startswith(".") and d not in _SKIP_DIRS and depth < SCAN_MAX_DEPTH
        )
        dirs[:] = []
        for dirname in eligible:
            # os.walk(followlinks=False) intentionally does not enter linked
            # directories. Count each omitted selected entry, otherwise
            # the audit can incorrectly claim complete coverage.
            try:
                info = os.stat(Path(current) / dirname, follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode):
                    skipped_files += 1
                    continue
            except OSError:
                skipped_files += 1
                continue
            dirs.append(dirname)
        for name in sorted(files):
            if not name.endswith((".yaml", ".yml")) or name.startswith("secrets."):
                continue
            if scanned >= SCAN_MAX_FILES:
                truncated = True
                break
            path = Path(current) / name
            try:
                # A pathname pre-check followed by read_text() can follow a
                # replacement symlink, block on a FIFO or read without limit.
                no_follow = getattr(os, "O_NOFOLLOW", None)
                if no_follow is None:
                    skipped_files += 1
                    continue
                flags = os.O_RDONLY | no_follow | getattr(os, "O_NONBLOCK", 0)
                with os.fdopen(os.open(path, flags), "rb") as handle:
                    before = os.fstat(handle.fileno())
                    if not stat.S_ISREG(before.st_mode) or before.st_size > SCAN_MAX_FILE_BYTES:
                        skipped_files += 1
                        continue
                    raw = handle.read(SCAN_MAX_FILE_BYTES + 1)
                    after = os.fstat(handle.fileno())
                # Do not declare a complete scan when the file grew, changed
                # during reading, or its pathname was replaced after open.
                path_after_read = os.stat(path, follow_symlinks=False)
                identity = lambda info: (info.st_dev, info.st_ino)
                revision = lambda info: (info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                if (len(raw) != before.st_size or len(raw) > SCAN_MAX_FILE_BYTES or identity(before) != identity(path_after_read)
                    or identity(before) != identity(after) or revision(before) != revision(after)
                    or revision(before) != revision(path_after_read)):
                    skipped_files += 1
                    continue
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                # Malformed bytes must not become a false "no secrets" PASS.
                skipped_files += 1
                continue
            scanned += 1
            for number, line in enumerate(text.splitlines(), start=1):
                stripped = line.lstrip()
                if stripped.startswith("#"):
                    continue
                match = _SECRET_KEY_RE.match(line)
                if not match:
                    continue
                value = match.group("value")
                if value.lower() in _EMPTY_VALUES or value.startswith(_SAFE_VALUE_PREFIXES):
                    continue
                total += 1
                if len(matches) < SCAN_MAX_REPORTED:
                    matches.append(
                        {"file": str(path.relative_to(root)), "line": number, "key": match.group("key")}
                    )
        if truncated:
            break
    return {"files_scanned": scanned, "files_skipped": skipped_files, "total": total, "matches": matches, "truncated": truncated, "complete": not truncated and skipped_files == 0}


async def _check_plaintext_secrets(hass: HomeAssistant) -> list[Finding]:
    result = await hass.async_add_executor_job(_scan_plaintext_secrets, hass.config.config_dir)
    if result["total"]:
        where = ", ".join(f"{m['file']}:{m['line']} ({m['key']})" for m in result["matches"])
        more = result["total"] - len(result["matches"])
        return [
            Finding(
                "yaml_plaintext_secrets",
                STATUS_WARNING,
                _count(result['total'], "secret-looking value", "secret-looking values") + " written directly in YAML",
                "Found in " + where + (f" and {more} more" if more > 0 else "") + ". Values are not shown."
                + (" Scan incomplete; more findings may exist." if not result["complete"] else ""),
                "Move each value to secrets.yaml and reference it with !secret.",
                category="configuration",
                evidence=result,
            )
        ]
    if not result["complete"]:
        return [
            Finding(
                "yaml_plaintext_secrets",
                STATUS_SKIPPED,
                "YAML secret scan incomplete",
                f"Scan incomplete: {_count(result['files_scanned'], 'file', 'files')} checked, {result['files_skipped']} skipped"
                + ("; the scan limit was reached." if result["truncated"] else "."),
                "Check unreadable or oversized YAML files and rerun the audit.",
                category="configuration",
                evidence=result,
            )
        ]
    return [
        Finding(
            "yaml_plaintext_secrets",
            STATUS_INFO,
            "No match in the heuristic YAML secret scan",
            f"Scanned {_count(result['files_scanned'], 'YAML file', 'YAML files')} in the bounded configuration scope; no matching key/value line found. This does not prove all secrets use !secret.",
            category="configuration",
            evidence=result,
        )
    ]


CHECKS: tuple[tuple[str, Callable[[HomeAssistant], Awaitable[list[Finding]]]], ...] = (
    ("auth_providers", _check_auth_providers),
    ("auth_admin_mfa", _check_admin_mfa),
    ("http_transport", _check_transport),
    ("http_trusted_proxies", _check_trusted_proxies),
    ("http_ip_ban", _check_ip_ban),
    ("yaml_plaintext_secrets", _check_plaintext_secrets),
)


async def async_run_audit(hass: HomeAssistant) -> dict[str, Any]:
    """Run every server-side check and return a serialisable report."""
    findings: list[Finding] = []
    for check_id, check in CHECKS:
        try:
            findings.extend(await check(hass))
        except Exception as err:  # noqa: BLE001 - one broken check must not hide the rest
            _LOGGER.warning("Config Auditor check %s failed (%s)", check_id, type(err).__name__)
            findings.append(
                Finding(
                    check_id,
                    STATUS_SKIPPED,
                    "Check could not run",
                    f"{type(err).__name__}; check did not complete.",
                )
            )
    return {
        "version": VERSION,
        "generated_at": dt_util.utcnow().isoformat(),
        "findings": [finding.as_dict() for finding in findings],
    }
