#!/usr/bin/env python3
"""Offline conda env-spec audit for oxo-flow-tcasia.

Checks every envs/*.yaml:
  * channels are conda-forge/bioconda only
  * every direct conda dependency is an exact `name=version` pin; the only
    documented exceptions are the `pip` driver + C/C++ build toolchain of the
    two commit-pinned git-source envs (MAJIQ, SplAdder), recorded and printed
  * every git+pip dependency is pinned to a full 40-hex commit SHA, and no
    mutable tags/branches or PyPI/unpinned pip requirements are present
  * every rule's tool is present in its declared env (including perl in SUPPA2)
  * no docker/singularity/container directives
"""
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ALLOWED_CHANNELS = {"conda-forge", "bioconda"}
EXACT_PIN = re.compile(r"^(?:[A-Za-z0-9_.-]+::)?[A-Za-z0-9_.+-]+=[0-9][A-Za-z0-9_.+-]*$")
GIT_COMMIT = re.compile(r"^git\+https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$")
# Documented direct-dep exceptions: pip driver and native build toolchain for
# the two git-source envs (spladder builds its C extensions; MAJIQ needs pip
# for the commit-pinned majiq_academic fork). The installed git content is
# commit-pinned; these are build/driver tools, not analytical packages.
UNPINNED_ALLOWLIST = {
    ("envs/MAJIQ.yaml", "pip"),
    ("envs/spladder.yaml", "pip"),
    ("envs/spladder.yaml", "make"),
    ("envs/spladder.yaml", "gxx_linux-64"),
}
REQUIRED_TOOLS = {
    "envs/fastp.yaml": ["fastp"],
    "envs/ega.yaml": ["star"],
    "envs/samtools1.yaml": ["samtools"],
    "envs/subread.yaml": ["subread"],
    "envs/SUPPA2.yaml": ["python", "salmon", "suppa", "perl"],
    "envs/rmats.yaml": ["rmats"],
    "envs/MAJIQ.yaml": ["majiq_academic"],
    "envs/spladder.yaml": ["spladder"],
}


class AuditError(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise AuditError(msg)


def parse_env(path):
    name = None
    channels = []
    deps = []
    pip_deps = []
    section = None
    in_pip = False
    for raw in path.read_text().splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if line.startswith("name:"):
            name = line.split(":", 1)[1].strip()
            section = None
        elif line.startswith("channels:"):
            section = "channels"
            in_pip = False
        elif line.startswith("dependencies:"):
            section = "dependencies"
            in_pip = False
        elif line.startswith("  - pip:"):
            in_pip = True
        elif in_pip and re.match(r"^\s+-\s+", raw):
            pip_deps.append(re.sub(r"^\s+-\s+", "", raw.split("#", 1)[0]).strip())
        elif line.startswith("  - "):
            item = line.strip()[2:].strip()
            if section == "channels":
                channels.append(item)
            elif section == "dependencies":
                deps.append(item)
    return name, channels, deps, pip_deps


def main():
    errors = []
    env_files = sorted((REPO / "envs").glob("*.yaml"))
    check(env_files, "no envs/*.yaml files found")
    referenced = set()
    for f in [REPO / "main.oxoflow", *sorted((REPO / "modules").glob("*.oxoflow"))]:
        for m in re.finditer(r'conda\s*=\s*"([^"]+)"', f.read_text()):
            referenced.add(m.group(1))
    env_set = {f"envs/{p.name}" for p in env_files}
    if referenced != env_set:
        errors.append(f"env reference mismatch: unused={sorted(env_set - referenced)} missing={sorted(referenced - env_set)}")

    total_deps = exact_deps = 0
    exceptions = []
    git_pins = []
    for path in env_files:
        rel = f"envs/{path.name}"
        name, channels, deps, pip_deps = parse_env(path)
        if not name or not name.startswith("tcasia-"):
            errors.append(f"{rel}: env name must be set and tcasia-*: {name!r}")
        if not channels or any(c not in ALLOWED_CHANNELS for c in channels):
            errors.append(f"{rel}: invalid channels {channels}")
        if not deps:
            errors.append(f"{rel}: no dependencies")
        text = path.read_text()
        for banned in ("docker", "singularity", "apptainer", "http://"):
            if banned in text.lower():
                errors.append(f"{rel}: banned directive/URL {banned!r}")
        for dep in deps:
            total_deps += 1
            if EXACT_PIN.match(dep):
                exact_deps += 1
            elif (rel, dep) in UNPINNED_ALLOWLIST:
                exceptions.append(f"{rel}:{dep}")
            else:
                errors.append(f"{rel}: direct dependency is not an exact pin: {dep!r}")
        for pdep in pip_deps:
            if not GIT_COMMIT.match(pdep):
                errors.append(f"{rel}: pip dependency is not a full-commit git pin: {pdep!r}")
            else:
                git_pins.append((rel, pdep.split("@", 1)[1]))
        if "git+" in text.lower() and not pip_deps:
            errors.append(f"{rel}: git+ dependency outside pip section")
        low = text.lower()
        for tool in REQUIRED_TOOLS.get(rel, []):
            if tool.lower() not in low:
                errors.append(f"{rel}: required tool {tool!r} missing from env spec")
        if rel not in REQUIRED_TOOLS:
            errors.append(f"{rel}: no required-tool mapping in audit")

    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    exc = ", ".join(sorted(exceptions))
    print(f"PASS env-pin audit: {len(env_files)} specs, {total_deps} direct deps "
          f"({exact_deps} exact pins, {len(exceptions)} documented build/driver exceptions: {exc}); "
          f"{len(git_pins)} git deps pinned to full 40-hex commits; "
          f"SUPPA2 contains perl; 0 container directives")
    return 0


if __name__ == "__main__":
    sys.exit(main())
