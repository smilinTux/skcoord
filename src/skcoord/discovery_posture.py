"""Host account and tooling posture: observed facts, declared policy, drift.

The CMDB knew a host's CPUs and disks but not who could log in to it, so a
2026-11-30 manual audit found leftover agent accounts with NOPASSWD root,
sudoers grants for deleted users, and an unrequested Tor plus offensive tool
kit on one builder, none of which any drift report had ever shown.

Three pieces close that gap:

* ``collect_host_posture`` (observed) records login-capable accounts,
  privileged group members, ``/etc/sudoers.d`` file names and installed
  watchlisted packages. It runs unprivileged and through ONE shell probe that
  always exits 0, so a host without dpkg or sudoers.d reports empty sections
  instead of an unavailable collector (which would refuse a governed apply).
  Raw ``getent`` output is never copied into ``fact_provenance``.
* ``collect_account_policy`` (declared) reads ``fleet/host-accounts.json``, the
  approved-accounts manifest, and puts each host's approvals on its host CI.
* ``posture_drift`` compares the two. A host with no policy entry gets only
  watchlist findings: no policy means nothing to compare accounts against,
  never "every account is unapproved".
"""

from __future__ import annotations

import json
import logging
import shlex
from pathlib import Path
from typing import Any

from .cmdb import CIType
from .discovery_base import DISCOVERED_TAG, CommandRunner, DiscoveredCI

logger = logging.getLogger("skcoord.discovery")

POLICY_RELATIVE_PATH = Path("fleet") / "host-accounts.json"
POLICY_SCHEMA = "sk.host-accounts/v1"

PRIVILEGED_GROUPS = ("sudo", "admin", "wheel", "docker", "libvirt", "lxd")
"""Membership in any of these is root or root-equivalent on a stock host."""

NON_LOGIN_SHELLS = frozenset(
    {
        "/usr/sbin/nologin",
        "/sbin/nologin",
        "/bin/false",
        "/usr/bin/false",
        "/bin/sync",
        "/sbin/halt",
        "/sbin/shutdown",
    }
)

WATCHLIST_PACKAGES = (
    "tor",
    "torsocks",
    "proxychains",
    "proxychains4",
    "metasploit-framework",
    "hydra",
    "john",
    "hashcat",
    "nikto",
    "ffuf",
    "gobuster",
    "macchanger",
    "sqlmap",
    "aircrack-ng",
    "ettercap-text-only",
    "ettercap-graphical",
    "bettercap",
    "dsniff",
    "medusa",
    "ncrack",
    "responder",
    "crackmapexec",
    "netexec",
    "wpscan",
    "wifite",
)
"""Anonymity and offensive-security packages that no fleet role needs. nmap is
deliberately absent: it is an ordinary network admin tool here. A host that
legitimately needs one of these lists it under ``approved_packages`` (a
watchlisted binary found outside the package directories is approved by its
binary name, for example ``msfconsole``)."""

WATCHLIST_BINARIES = ("msfconsole", "tor", "proxychains4", "hydra", "hashcat", "john")
"""Also looked up on PATH, so a tarball or /opt install is not invisible.
Hits under the system bin directories are left to the dpkg check, which
already names the package; reporting both would double every finding."""

_PACKAGE_BIN_DIRS = frozenset({"/usr/bin", "/usr/sbin", "/bin", "/sbin"})

_SECTIONS = ("passwd", "group", "sudoersd", "packages", "binaries")


def _probe_script() -> str:
    packages = " ".join(shlex.quote(p) for p in WATCHLIST_PACKAGES)
    binaries = " ".join(shlex.quote(b) for b in WATCHLIST_BINARIES)
    return "; ".join(
        (
            "echo '#posture:passwd'",
            "getent passwd 2>/dev/null",
            "echo '#posture:group'",
            "getent group 2>/dev/null",
            "echo '#posture:sudoersd'",
            "ls -1 /etc/sudoers.d 2>/dev/null",
            "echo '#posture:packages'",
            f"dpkg-query -W -f='${{Package}}\\t${{db:Status-Status}}\\n' {packages} 2>/dev/null",
            "echo '#posture:binaries'",
            f'for b in {binaries}; do command -v "$b" 2>/dev/null; done',
            "true",
        )
    )


def _split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in text.splitlines():
        if line.startswith("#posture:"):
            current = line.removeprefix("#posture:").strip()
            sections[current] = []
        elif current and line.strip():
            sections[current].append(line.rstrip())
    return sections


def _login_accounts(lines: list[str]) -> list[dict[str, Any]]:
    accounts = []
    for line in lines:
        parts = line.split(":")
        if len(parts) < 7 or not parts[2].isdigit():
            continue
        name, uid, shell = parts[0], int(parts[2]), parts[6]
        human_range = uid == 0 or 1000 <= uid < 60000
        if human_range or shell not in NON_LOGIN_SHELLS:
            accounts.append(
                {"name": name, "uid": uid, "shell": shell, "login": shell not in NON_LOGIN_SHELLS}
            )
    return sorted(accounts, key=lambda a: (a["uid"], a["name"]))


def _privileged_members(lines: list[str]) -> dict[str, list[str]]:
    members: dict[str, list[str]] = {}
    for line in lines:
        parts = line.split(":")
        if len(parts) >= 4 and parts[0] in PRIVILEGED_GROUPS:
            members[parts[0]] = sorted(m for m in parts[3].split(",") if m)
    return dict(sorted(members.items()))


def collect_host_posture(runner: CommandRunner) -> list[DiscoveredCI]:
    """Observed accounts, privileged groups, sudoers.d and watchlisted tools."""
    output = runner.run(["sh", "-c", _probe_script()])
    if not output or "#posture:passwd" not in output:
        return []
    sections = _split_sections(output)
    accounts = _login_accounts(sections.get("passwd", []))
    if not accounts:
        # getent printed nothing: the probe ran but saw no account database.
        # Absent facts, not an empty estate.
        return []
    packages = sorted(
        {
            line.split("\t", 1)[0]
            for line in sections.get("packages", [])
            if line.endswith("\tinstalled")
        }
    )
    attributes: dict[str, Any] = {
        "login_accounts": accounts,
        "privileged_group_members": _privileged_members(sections.get("group", [])),
        "sudoers_d_files": sorted(f for f in sections.get("sudoersd", []) if f and f != "README"),
        "watchlisted_packages": packages,
        "watchlisted_binaries": sorted(
            {
                b
                for b in sections.get("binaries", [])
                if str(Path(b).parent) not in _PACKAGE_BIN_DIRS
            }
        ),
    }
    return [
        DiscoveredCI(
            ci_type=CIType.HOST.value,
            name=runner.host,
            source="host:posture",
            observed=True,
            node=runner.host,
            attributes=attributes,
            tags=("fleet", DISCOVERED_TAG),
            canonical_name=runner.host,
            aliases=(runner.host,),
        )
    ]


def _names(value: Any) -> list[str]:
    return sorted({str(v) for v in value}) if isinstance(value, list) else []


def collect_account_policy(home: Path) -> list[DiscoveredCI]:
    """Declared approvals from ``fleet/host-accounts.json``.

    Shape::

        {"schema": "sk.host-accounts/v1",
         "default": {"approved_accounts": [...], "approved_sudoers_files": [...]},
         "hosts": {"<host>": {"approved_accounts": [...],
                              "approved_sudoers_files": [...],
                              "approved_packages": [...]}}}

    ``default`` is folded into every listed host. A host absent from
    ``hosts`` gets no policy at all.
    """
    path = Path(home).expanduser() / POLICY_RELATIVE_PATH
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("unreadable account policy: %s", path)
        return []
    if not isinstance(doc, dict) or doc.get("schema") != POLICY_SCHEMA:
        logger.warning("account policy %s does not declare schema %s", path, POLICY_SCHEMA)
        return []
    default = doc.get("default") if isinstance(doc.get("default"), dict) else {}
    hosts = doc.get("hosts") if isinstance(doc.get("hosts"), dict) else {}
    out = []
    for host, spec in sorted(hosts.items()):
        spec = spec if isinstance(spec, dict) else {}
        attributes = {
            key: sorted(set(_names(default.get(key))) | set(_names(spec.get(key))))
            for key in ("approved_accounts", "approved_sudoers_files", "approved_packages")
        }
        attributes["account_policy_source"] = str(POLICY_RELATIVE_PATH)
        out.append(
            DiscoveredCI(
                ci_type=CIType.HOST.value,
                name=str(host),
                source="fleet:host-accounts",
                observed=False,
                node=str(host),
                attributes=attributes,
                tags=("fleet", "account-policy"),
                canonical_name=str(host),
                aliases=(str(host),),
            )
        )
    return out


def posture_drift(discovered: list[DiscoveredCI]) -> list[tuple[str, str, str]]:
    """Return ``(ci_id, kind, detail)`` tuples for account and tooling drift."""
    findings: list[tuple[str, str, str]] = []
    for item in discovered:
        if item.ci_type != CIType.HOST.value:
            continue
        attributes = item.attributes
        accounts = attributes.get("login_accounts")
        if not isinstance(accounts, list):
            continue  # posture was not observed this pass
        approved_packages = set(_names(attributes.get("approved_packages")))
        for package in attributes.get("watchlisted_packages", []):
            if package not in approved_packages:
                findings.append(
                    (item.ci_id, "watchlisted_package", f"{package} installed, not approved")
                )
        for binary in attributes.get("watchlisted_binaries", []):
            if Path(binary).name not in approved_packages:
                findings.append(
                    (item.ci_id, "watchlisted_binary", f"{binary} on PATH, not approved")
                )
        if "approved_accounts" not in attributes:
            continue  # no policy entry for this host
        approved = set(_names(attributes.get("approved_accounts")))
        groups = attributes.get("privileged_group_members", {}) or {}
        for account in accounts:
            name = account.get("name", "")
            if name in approved:
                continue
            privileged = sorted(g for g, members in groups.items() if name in members)
            findings.append(
                (
                    item.ci_id,
                    "unapproved_account",
                    f"{name} (uid {account.get('uid')}, shell {account.get('shell')}"
                    + (f", in {','.join(privileged)}" if privileged else "")
                    + f") not in {POLICY_RELATIVE_PATH}",
                )
            )
        approved_files = set(_names(attributes.get("approved_sudoers_files")))
        for name in attributes.get("sudoers_d_files", []):
            if name not in approved_files:
                findings.append(
                    (item.ci_id, "unapproved_sudoers_file", f"/etc/sudoers.d/{name} not approved")
                )
    return findings
