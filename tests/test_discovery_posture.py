"""Host account and tooling posture: collector, declared policy, drift."""

from __future__ import annotations

import json
from pathlib import Path

from skcoord.cmdb_reconcile import _CoverageRunner
from skcoord.discovery import (
    collect_account_policy,
    collect_host_posture,
    drift,
    merge,
    posture_drift,
)
from skcoord.discovery_scan import DECLARED_COLLECTORS, OBSERVED_COLLECTORS


class FakeRunner:
    def __init__(self, host: str = "node-alpha", answers: dict | None = None) -> None:
        self.host = host
        self.answers = answers or {}
        self.calls: list[list[str]] = []

    def run(self, argv):
        self.calls.append(list(argv))
        for key, value in self.answers.items():
            if key in " ".join(argv):
                return value
        return None


PROBE = """#posture:passwd
root:x:0:0:root:/root:/bin/bash
daemon:x:1:1:daemon:/usr/sbin:/usr/sbin/nologin
mail-svc:x:986:986::/home/mail-svc:/usr/sbin/nologin
olduser:x:1000:1000:olduser:/home/olduser:/bin/bash
operator:x:1001:1001::/home/operator:/bin/bash
nfsuser:x:1002:1002::/home/nfsuser:/usr/sbin/nologin
nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin
#posture:group
sudo:x:27:olduser,operator
docker:x:984:operator,ci-runner
users:x:100:olduser
#posture:sudoersd
README
olduser
patcher
operator
#posture:packages
tor\tinstalled
hydra\tconfig-files
#posture:binaries
/usr/bin/tor
/opt/msf/bin/msfconsole
"""


def _write_policy(home: Path, doc: dict) -> None:
    (home / "fleet").mkdir(parents=True, exist_ok=True)
    (home / "fleet" / "host-accounts.json").write_text(json.dumps(doc), encoding="utf-8")


POLICY = {
    "schema": "sk.host-accounts/v1",
    "default": {
        "approved_accounts": ["root", "operator"],
        "approved_sudoers_files": ["patcher", "operator"],
    },
    "hosts": {"node-alpha": {"approved_accounts": ["nfsuser"]}},
}


def test_posture_collects_login_accounts_groups_sudoers_and_watchlist() -> None:
    host = collect_host_posture(FakeRunner(answers={"#posture:passwd": PROBE}))[0]
    names = [a["name"] for a in host.attributes["login_accounts"]]
    # uid 0 and 1000..59999 plus any login shell; service and nobody accounts excluded
    assert names == ["root", "olduser", "operator", "nfsuser"]
    assert host.attributes["privileged_group_members"] == {
        "docker": ["ci-runner", "operator"],
        "sudo": ["olduser", "operator"],
    }
    assert host.attributes["sudoers_d_files"] == ["olduser", "operator", "patcher"]
    # config-files (removed, not purged) is not installed
    assert host.attributes["watchlisted_packages"] == ["tor"]
    # /usr/bin hits are left to the dpkg check
    assert host.attributes["watchlisted_binaries"] == ["/opt/msf/bin/msfconsole"]
    assert "fact_provenance" not in host.attributes


def test_posture_is_one_probe_that_counts_complete_even_without_dpkg() -> None:
    bare = "#posture:passwd\nroot:x:0:0::/root:/bin/sh\n#posture:group\n#posture:sudoersd\n#posture:packages\n#posture:binaries\n"
    covered = _CoverageRunner(FakeRunner(answers={"#posture:passwd": bare}))
    host = collect_host_posture(covered)[0]
    assert covered.commands_attempted == 1
    assert covered.record("collect_host_posture", 1).status == "complete"
    assert host.attributes["watchlisted_packages"] == []


def test_posture_failure_is_absent_not_empty() -> None:
    assert collect_host_posture(FakeRunner(answers={})) == []
    assert collect_host_posture(FakeRunner(answers={"#posture:passwd": "#posture:passwd\n"})) == []


def test_policy_folds_default_into_listed_hosts_only(tmp_path: Path) -> None:
    _write_policy(tmp_path, POLICY)
    (policy,) = collect_account_policy(tmp_path)
    assert policy.name == "node-alpha" and policy.declared and not policy.observed
    assert policy.attributes["approved_accounts"] == ["nfsuser", "operator", "root"]
    assert policy.attributes["approved_sudoers_files"] == ["operator", "patcher"]


def test_policy_missing_or_wrong_schema_is_ignored(tmp_path: Path) -> None:
    assert collect_account_policy(tmp_path) == []
    _write_policy(tmp_path, {**POLICY, "schema": "other/v9"})
    assert collect_account_policy(tmp_path) == []
    (tmp_path / "fleet" / "host-accounts.json").write_text("{not json", encoding="utf-8")
    assert collect_account_policy(tmp_path) == []


def test_drift_flags_unapproved_accounts_sudoers_files_and_tools(tmp_path: Path) -> None:
    _write_policy(tmp_path, POLICY)
    observed = collect_host_posture(FakeRunner(answers={"#posture:passwd": PROBE}))
    merged = merge([*collect_account_policy(tmp_path), *observed])
    assert len(merged) == 1
    findings = {(kind, detail) for _, kind, detail in posture_drift(merged)}
    assert (
        "unapproved_account",
        "olduser (uid 1000, shell /bin/bash, in sudo) not in fleet/host-accounts.json",
    ) in findings
    assert ("unapproved_sudoers_file", "/etc/sudoers.d/olduser not approved") in findings
    assert ("watchlisted_package", "tor installed, not approved") in findings
    assert ("watchlisted_binary", "/opt/msf/bin/msfconsole on PATH, not approved") in findings
    assert len(findings) == 4
    # and the public drift() reports them too
    assert {f.kind for f in drift(merged)} >= {"unapproved_account", "watchlisted_package"}


def test_host_without_policy_gets_only_watchlist_findings() -> None:
    observed = collect_host_posture(FakeRunner(answers={"#posture:passwd": PROBE}))
    kinds = {kind for _, kind, _ in posture_drift(observed)}
    assert kinds == {"watchlisted_package", "watchlisted_binary"}


def test_approved_packages_silence_watchlist(tmp_path: Path) -> None:
    doc = json.loads(json.dumps(POLICY))
    doc["hosts"]["node-alpha"]["approved_packages"] = ["tor", "msfconsole"]
    _write_policy(tmp_path, doc)
    observed = collect_host_posture(FakeRunner(answers={"#posture:passwd": PROBE}))
    kinds = {
        kind for _, kind, _ in posture_drift(merge([*collect_account_policy(tmp_path), *observed]))
    }
    assert "watchlisted_package" not in kinds and "watchlisted_binary" not in kinds


def test_collectors_are_registered() -> None:
    assert collect_host_posture in OBSERVED_COLLECTORS
    assert collect_account_policy in DECLARED_COLLECTORS
