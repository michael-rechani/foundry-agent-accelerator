"""Offline verification and PyPI hash refresh for SHA256-pinned pip lockfiles."""

from __future__ import annotations

import argparse
import http.client
import json
import re
import shlex
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;\\#]+)$")
LOCK_OPTIONS_RE = re.compile(r"\s+(?=--)")
PLATFORM_MARKER_RE = re.compile(r'^sys_platform == "[a-z0-9_]+"$')
UNPINNED_NPM_SUBCOMMANDS = frozenset({"install", "i", "install-test", "update"})
LockedPackage = tuple[str, str, tuple[str, ...], str]


@dataclass(frozen=True)
class LockSpec:
    path: str
    sources: tuple[str, ...] = ()
    direct: tuple[str, ...] = ()


CI_PYTHON_SOURCES = (
    "hosted-agents/basic-responses-agent/requirements-deploy.txt",
    "hosted-agents/basic-responses-agent/requirements.txt",
    "workbench/agent_runtime/requirements.txt",
    "workbench/requirements.txt",
)

LOCK_SPECS: tuple[LockSpec, ...] = (
    LockSpec(path="workbench/requirements.lock", sources=("workbench/requirements.txt",)),
    LockSpec(path="evaluations/requirements.lock", sources=("evaluations/requirements.txt",)),
    LockSpec(path=".github/locks/pip.lock", direct=("pip==26.3",)),
    LockSpec(path=".github/locks/validation.lock", sources=(".github/requirements-validation.txt",)),
    LockSpec(path=".github/locks/ci-python.lock", sources=CI_PYTHON_SOURCES),
    LockSpec(path=".github/locks/pip-audit.lock", direct=("pip-audit==2.10.1",)),
)

SHARED_CI_LOCKS = (
    ".github/locks/pip.lock",
    ".github/locks/ci-python.lock",
    ".github/locks/validation.lock",
    ".github/locks/pip-audit.lock",
)


def normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def strip_comment(line: str) -> str:
    return line.split("#", 1)[0].strip()


def join_continuations(text: str) -> list[str]:
    entries: list[str] = []
    parts: list[str] = []
    for raw_line in text.splitlines():
        line = strip_comment(raw_line)
        if not line:
            if parts:
                entries.append(" ".join(parts))
                parts = []
            continue
        if line.endswith("\\"):
            parts.append(line[:-1].strip())
        else:
            parts.append(line)
            entries.append(" ".join(parts))
            parts = []
    if parts:
        entries.append(" ".join(parts))
    return entries


def parse_exact_pins(text: str, source_label: str) -> dict[str, tuple[str, str]]:
    pins: dict[str, tuple[str, str]] = {}
    for entry in join_continuations(text):
        match = PIN_RE.match(entry)
        if not match:
            raise ValueError(f"{source_label}: expected exact pin 'name==version', got {entry!r}")
        name, version = match.group(1), match.group(2)
        key = normalize_name(name)
        if key in pins and pins[key][1] != version:
            raise ValueError(f"{source_label}: conflicting versions for {name}: {pins[key][1]} vs {version}")
        pins[key] = (name, version)
    return pins


def parse_lockfile(text: str, lock_label: str) -> dict[str, LockedPackage]:
    entries: dict[str, LockedPackage] = {}
    for entry in join_continuations(text):
        requirement, *options = LOCK_OPTIONS_RE.split(entry, maxsplit=1)
        pin, separator, marker = requirement.partition(";")
        marker = marker.strip()
        if separator and not PLATFORM_MARKER_RE.fullmatch(marker):
            raise ValueError(f"{lock_label}: unsupported platform marker {marker!r}")
        match = PIN_RE.fullmatch(pin.strip())
        if not match:
            raise ValueError(f"{lock_label}: expected exact pin 'name==version', got {pin.strip()!r}")
        name, version = match.group(1), match.group(2)
        key = normalize_name(name)
        if key in entries:
            raise ValueError(f"{lock_label}: duplicate package entry for {name}")
        hashes: list[str] = []
        seen_hashes: set[str] = set()
        for token in options[0].split() if options else ():
            if not token.startswith("--hash=sha256:"):
                raise ValueError(f"{lock_label}: unexpected token for {name}=={version}: {token!r}")
            digest = token.removeprefix("--hash=sha256:")
            if not SHA256_RE.match(digest):
                raise ValueError(f"{lock_label}: invalid sha256 digest for {name}=={version}: {digest!r}")
            if digest in seen_hashes:
                raise ValueError(f"{lock_label}: duplicate sha256 digest for {name}=={version}: {digest}")
            seen_hashes.add(digest)
            hashes.append(digest)
        if not hashes:
            raise ValueError(f"{lock_label}: missing --hash=sha256:... for {name}=={version}")
        entries[key] = (name, version, tuple(hashes), marker)
    return entries


def _split_shell_commands(script: str) -> list[list[str]]:
    """Split a shell snippet into simple commands, recursively inspecting bash/sh -c strings."""
    commands: list[list[str]] = []
    lexer = shlex.shlex(script, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    current: list[str] = []
    separators = {";", "&&", "||", "|", "&", "(", ")", "\n"}
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = script.split()
    for token in tokens:
        if token in separators or token.endswith(";"):
            if token not in separators and token.endswith(";"):
                current.append(token[:-1])
            if current:
                commands.append(current)
                current = []
        else:
            current.append(token)
    if current:
        commands.append(current)

    expanded: list[list[str]] = []
    for cmd in commands:
        expanded.append(cmd)
        for index, arg in enumerate(cmd[:-1]):
            if arg == "-c" and index > 0 and Path(cmd[index - 1]).name in {"sh", "bash"}:
                expanded.extend(_split_shell_commands(cmd[index + 1]))
    return expanded


def _is_pip_install(cmd: list[str]) -> bool:
    if len(cmd) < 2:
        return False
    base = Path(cmd[0]).name
    if base in {"pip", "pip3"} and "install" in cmd[1:]:
        return True
    if base.startswith("python"):
        for index in range(len(cmd) - 2):
            if cmd[index] == "-m" and cmd[index + 1] == "pip" and "install" in cmd[index + 2 :]:
                return True
    return False


def _is_unpinned_npm(cmd: list[str]) -> bool:
    if not cmd or Path(cmd[0]).name != "npm":
        return False
    args = set(cmd[1:])
    if "ci" in args:
        return False
    return bool(args & UNPINNED_NPM_SUBCOMMANDS)


def extract_workflow_run_blocks(text: str) -> list[tuple[int, str]]:
    """Extract step `run:` scripts from a GitHub Actions workflow YAML without third-party parsers."""
    lines = text.splitlines()
    blocks: list[tuple[int, str]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        match = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", line)
        if not match:
            index += 1
            continue
        indent = len(match.group(1))
        rest = match.group(2).strip()
        start_line = index + 1
        if rest in {"|", "|-", "|+", ">", ">-", ">+"}:
            body: list[str] = []
            index += 1
            block_indent: int | None = None
            while index < len(lines):
                raw = lines[index]
                if not raw.strip():
                    body.append("")
                    index += 1
                    continue
                cur_indent = len(raw) - len(raw.lstrip(" "))
                if cur_indent <= indent:
                    break
                if block_indent is None:
                    block_indent = cur_indent
                body.append(raw[min(block_indent, cur_indent) :])
                index += 1
            script = " ".join(part.strip() for part in body if part.strip()) if rest.startswith(">") else "\n".join(body)
            blocks.append((start_line, script))
        else:
            blocks.append((start_line, rest))
            index += 1
    return blocks


def extract_dockerfile_run_blocks(text: str) -> list[tuple[int, str]]:
    blocks: list[tuple[int, str]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.upper().startswith("RUN "):
            start_line = index + 1
            parts = [stripped[4:].strip()]
            while parts[-1].endswith("\\") and index + 1 < len(lines):
                parts[-1] = parts[-1][:-1].strip()
                index += 1
                parts.append(lines[index].strip())
            blocks.append((start_line, " ".join(parts)))
        index += 1
    return blocks


def find_unpinned_commands(text: str, *, is_dockerfile: bool) -> list[tuple[int, str]]:
    blocks = extract_dockerfile_run_blocks(text) if is_dockerfile else extract_workflow_run_blocks(text)
    findings: list[tuple[int, str]] = []
    for line_no, script in blocks:
        joined = re.sub(r"\\\r?\n", " ", script)
        for line_offset, raw_line in enumerate(joined.splitlines()):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            for cmd in _split_shell_commands(stripped):
                if _is_pip_install(cmd):
                    if "--require-hashes" not in cmd or "-e" in cmd or "--editable" in cmd:
                        findings.append((line_no + line_offset, f"unpinned pip install: {' '.join(cmd)}"))
                elif _is_unpinned_npm(cmd):
                    findings.append((line_no + line_offset, f"unpinned npm command: {' '.join(cmd)}"))
    return findings


def check_repo(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    parsed_locks: dict[str, dict[str, LockedPackage]] = {}

    for spec in LOCK_SPECS:
        lock_path = root / spec.path
        if not lock_path.is_file():
            errors.append(f"Missing lockfile: {spec.path}")
            continue
        try:
            locked = parse_lockfile(lock_path.read_text(encoding="utf-8"), spec.path)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if not locked:
            errors.append(f"Empty lockfile: {spec.path}")
            continue
        parsed_locks[spec.path] = locked

        expected_pins: dict[str, tuple[str, str, str]] = {}
        for source in spec.sources:
            source_path = root / source
            if not source_path.is_file():
                errors.append(f"{spec.path}: missing source file {source}")
                continue
            try:
                pins = parse_exact_pins(source_path.read_text(encoding="utf-8"), source)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            for key, (name, version) in pins.items():
                if key in expected_pins and expected_pins[key][1] != version:
                    errors.append(
                        f"{spec.path}: conflicting pin for {name} between {expected_pins[key][2]} ({expected_pins[key][1]}) "
                        f"and {source} ({version})"
                    )
                expected_pins[key] = (name, version, source)
        for pin in spec.direct:
            for key, (name, version) in parse_exact_pins(pin, spec.path).items():
                expected_pins[key] = (name, version, spec.path)

        for key, (name, version, source) in sorted(expected_pins.items()):
            if key not in locked:
                errors.append(f"{spec.path}: missing required package {name}=={version} from {source}")
            elif locked[key][1] != version:
                errors.append(
                    f"{spec.path}: version mismatch for {name}: lockfile has {locked[key][1]}, {source} requires {version}"
                )
            elif locked[key][3]:
                errors.append(f"{spec.path}: required package {name} from {source} must not have a platform marker")

    seen_shared: dict[str, tuple[str, str]] = {}
    for lock_rel in SHARED_CI_LOCKS:
        for key, (name, version, _, _) in parsed_locks.get(lock_rel, {}).items():
            if key in seen_shared and seen_shared[key][0] != version:
                errors.append(
                    f"Shared CI lock mismatch for {name}: {seen_shared[key][1]} has {seen_shared[key][0]}, "
                    f"{lock_rel} has {version}"
                )
            seen_shared[key] = (version, lock_rel)

    for workflow in sorted((root / ".github" / "workflows").glob("*.yml")):
        rel = workflow.relative_to(root).as_posix()
        for line_no, message in find_unpinned_commands(workflow.read_text(encoding="utf-8"), is_dockerfile=False):
            errors.append(f"{rel}:{line_no}: {message}")

    dockerfile = root / "workbench" / "Dockerfile"
    if dockerfile.is_file():
        for line_no, message in find_unpinned_commands(dockerfile.read_text(encoding="utf-8"), is_dockerfile=True):
            errors.append(f"workbench/Dockerfile:{line_no}: {message}")

    return errors


def fetch_pypi_hashes(name: str, version: str) -> tuple[str, ...]:
    safe_name = urllib.parse.quote(name, safe="")
    safe_version = urllib.parse.quote(version, safe="")
    conn = http.client.HTTPSConnection("pypi.org", timeout=30)
    try:
        conn.request("GET", f"/pypi/{safe_name}/{safe_version}/json", headers={"Accept": "application/json"})
        response = conn.getresponse()
        body = response.read()
        if response.status != 200:
            raise RuntimeError(f"PyPI returned HTTP {response.status} for {name}=={version}")
    finally:
        conn.close()
    payload = json.loads(body)
    urls = payload.get("urls", [])
    hashes = sorted(
        {
            item["digests"]["sha256"]
            for item in urls
            if item.get("digests", {}).get("sha256") and not item.get("yanked")
        }
    )
    if not hashes:
        hashes = sorted({item["digests"]["sha256"] for item in urls if item.get("digests", {}).get("sha256")})
    if not hashes:
        raise RuntimeError(f"PyPI returned no SHA256 hashes for {name}=={version}")
    return tuple(hashes)


def format_lockfile(spec: LockSpec, packages: list[LockedPackage]) -> str:
    sources = ", ".join(spec.sources) if spec.sources else ", ".join(spec.direct)
    lines = [
        f"# Hash-pinned pip lockfile for: {sources}",
        "# Refresh hashes with: python .github/scripts/pip_locks.py --refresh-hashes",
    ]
    for name, version, hashes, marker in sorted(packages, key=lambda item: normalize_name(item[0])):
        unique_hashes = sorted(set(hashes))
        requirement = f"{name}=={version}"
        if marker:
            requirement += f" ; {marker}"
        lines.append(f"{requirement} \\")
        for index, digest in enumerate(unique_hashes):
            suffix = " \\" if index < len(unique_hashes) - 1 else ""
            lines.append(f"    --hash=sha256:{digest}{suffix}")
    return "\n".join(lines) + "\n"


def refresh_hashes(root: Path = ROOT, targets: list[str] | None = None) -> None:
    target_set = set(targets) if targets else None
    cache: dict[tuple[str, str], tuple[str, ...]] = {}
    for spec in LOCK_SPECS:
        if target_set and spec.path not in target_set:
            continue
        lock_path = root / spec.path
        parsed = parse_lockfile(lock_path.read_text(encoding="utf-8"), spec.path)
        updated: list[LockedPackage] = []
        for _, (name, version, _, marker) in sorted(parsed.items()):
            cache_key = (normalize_name(name), version)
            if cache_key not in cache:
                cache[cache_key] = fetch_pypi_hashes(name, version)
            updated.append((name, version, cache[cache_key], marker))
        lock_path.write_text(format_lockfile(spec, updated), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify or refresh SHA256-pinned pip lockfiles.")
    parser.add_argument("--refresh-hashes", action="store_true", help="Refresh SHA256 hashes from PyPI JSON metadata.")
    parser.add_argument("locks", nargs="*", help="Optional lockfile paths to refresh.")
    args = parser.parse_args(argv)
    if args.refresh_hashes:
        refresh_hashes(ROOT, args.locks or None)
        return 0
    errors = check_repo(ROOT)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(f"Verified {len(LOCK_SPECS)} hash-pinned pip lockfiles and all workflow/Dockerfile package commands.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
