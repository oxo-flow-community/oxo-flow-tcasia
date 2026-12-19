#!/usr/bin/env python3
"""Offline conda env-spec audit for oxo-flow-tcasia.

Parses only actual dependency entries (never comments or env names):
  * channels are conda-forge/bioconda only
  * every direct conda dependency is a single exact `name=version` pin,
    matching the explicit EXPECTED_CONDA map; versions must have three
    numeric components (e.g. 3.8.20) unless listed in the explicit
    TWO_COMPONENT_VERSIONS allowlist for genuinely 2-component releases
    (e.g. suppa=2.3, samtools=1.13, make=4.3, pip=24.0)
  * every pip dependency is a git+https commit pin with full 40-hex SHA in
    EXPECTED_PIP (no mutable tags/branches or unpinned PyPI requirements)
  * required packages for each rule's tool are verified from parsed deps
    (e.g. SUPPA2 must list perl=5.32.1; comments/env names do not count)
  * no docker/singularity/container directives
"""
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ALLOWED_CHANNELS = {"conda-forge", "bioconda"}
DEP_RE = re.compile(r"^(?:([A-Za-z0-9_.-]+)::)?([A-Za-z0-9_.+-]+)=([0-9][0-9A-Za-z.+_-]*)$")
THREE_COMPONENT = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+[0-9A-Za-z]*$")
TWO_COMPONENT = re.compile(r"^[0-9]+\.[0-9]+$")
GIT_COMMIT = re.compile(r"^git\+https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$")

EXPECTED_CONDA = {
    "envs/ega.yaml": {"star": "2.7.7a", "samtools": "1.13", "python": "3.8.12"},
    "envs/fastp.yaml": {"fastp": "0.23.4"},
    "envs/MAJIQ.yaml": {"python": "3.10.14", "htslib": "1.19.1", "numpy": "1.26.4",
                        "setuptools": "75.8.2", "pip": "24.0"},
    "envs/rmats.yaml": {"rmats": "4.3.0", "python": "3.10.14", "numpy": "1.26.4"},
    "envs/samtools1.yaml": {"samtools": "1.15"},
    "envs/spladder.yaml": {"python": "3.10.14", "pip": "24.0", "make": "4.3",
                           "gxx_linux-64": "11.4.0"},
    "envs/subread.yaml": {"subread": "2.0.1"},
    "envs/SUPPA2.yaml": {"python": "3.8.20", "salmon": "1.10.3", "suppa": "2.3",
                         "perl": "5.32.1"},
}
# Genuine upstream package versions with two numeric components. Any other
# 2-component pin is rejected as a fuzzy series pin.
TWO_COMPONENT_VERSIONS = {
    ("envs/ega.yaml", "samtools", "1.13"),
    ("envs/MAJIQ.yaml", "pip", "24.0"),
    ("envs/samtools1.yaml", "samtools", "1.15"),
    ("envs/spladder.yaml", "make", "4.3"),
    ("envs/spladder.yaml", "pip", "24.0"),
    ("envs/SUPPA2.yaml", "suppa", "2.3"),
}
EXPECTED_PIP = {
    "envs/MAJIQ.yaml": ["git+https://github.com/OncoHarmony-Network/majiq_academic@7612a7f481c648baba7468db6c275a49826319e5"],
    "envs/spladder.yaml": ["git+https://github.com/ratschlab/spladder@65ceec839b9ff0cf96703c1605ee43667662f410"],
}
REQUIRED_CONDA_PACKAGES = {
    "envs/ega.yaml": ["star"],
    "envs/fastp.yaml": ["fastp"],
    "envs/samtools1.yaml": ["samtools"],
    "envs/subread.yaml": ["subread"],
    "envs/SUPPA2.yaml": ["python", "salmon", "suppa", "perl"],
    "envs/rmats.yaml": ["rmats"],
    "envs/MAJIQ.yaml": ["python"],
    "envs/spladder.yaml": ["python"],
}
REQUIRED_GIT_REPOS = {
    "envs/MAJIQ.yaml": "OncoHarmony-Network/majiq_academic",
    "envs/spladder.yaml": "ratschlab/spladder",
}


class AuditError(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise AuditError(msg)


def parse_env(path):
    """Parse actual entries from an env YAML: name, channels, conda deps, pip deps."""
    name = None
    channels = []
    conda_deps = []
    pip_deps = []
    section = None
    in_pip = False
    for lineno, raw in enumerate(path.read_text().splitlines(), 1):
        # Strip YAML comments; dependency values here never contain '#'.
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith(" "):
            section = None
            in_pip = False
            if line.startswith("name:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("channels:"):
                section = "channels"
            elif line.startswith("dependencies:"):
                section = "dependencies"
            else:
                raise AuditError(f"{path}: unexpected top-level line {lineno}: {raw!r}")
            continue
        if section == "channels":
            m = re.match(r"^\s+-\s+(\S+)\s*$", line)
            check(m is not None, f"{path}:{lineno}: malformed channel entry {raw!r}")
            channels.append(m.group(1))
        elif section == "dependencies":
            if raw.startswith("  - pip:"):
                check(re.match(r"^\s+-\s+pip:\s*$", raw) is not None,
                      f"{path}:{lineno}: pip entry must be bare `- pip:`")
                in_pip = True
                continue
            m = re.match(r"^  -\s+(.*)$", line)
            if m:
                check(not in_pip, f"{path}:{lineno}: conda dep after pip block")
                conda_deps.append(m.group(1).strip())
                continue
            if in_pip:
                m = re.match(r"^\s+-\s+(.*)$", line)
                check(m is not None, f"{path}:{lineno}: malformed pip entry {raw!r}")
                pip_deps.append(m.group(1).strip())
                continue
            raise AuditError(f"{path}:{lineno}: malformed dependency line {raw!r}")
        else:
            raise AuditError(f"{path}:{lineno}: entry outside name/channels/dependencies")
    return name, channels, conda_deps, pip_deps


def audit(root=REPO):
    root = Path(root)
    errors = []
    env_files = sorted((root / "envs").glob("*.yaml"))
    if not env_files:
        return ["no envs/*.yaml files found"]
    referenced = set()
    for f in [root / "main.oxoflow", *sorted((root / "modules").glob("*.oxoflow"))]:
        for m in re.finditer(r'conda\s*=\s*"([^"]+)"', f.read_text()):
            referenced.add(m.group(1))
    env_set = {f"envs/{p.name}" for p in env_files}
    if referenced != env_set:
        errors.append(f"env reference mismatch: unused={sorted(env_set - referenced)} missing={sorted(referenced - env_set)}")

    total = 0
    two_comp = []
    git_count = 0
    for path in env_files:
        rel = f"envs/{path.name}"
        try:
            name, channels, conda_deps, pip_deps = parse_env(path)
        except AuditError as e:
            errors.append(str(e))
            continue
        if not name or not name.startswith("tcasia-"):
            errors.append(f"{rel}: env name must be set and tcasia-*: {name!r}")
        if not channels or any(c not in ALLOWED_CHANNELS for c in channels):
            errors.append(f"{rel}: invalid channels {channels}")
        actual = {}
        for dep in conda_deps:
            total += 1
            m = DEP_RE.match(dep)
            if not m:
                errors.append(f"{rel}: direct dependency is not a single exact name=version pin: {dep!r}")
                continue
            pkg, version = m.group(2), m.group(3)
            if pkg in actual:
                errors.append(f"{rel}: duplicate dependency {pkg!r}")
            actual[pkg] = version
            if THREE_COMPONENT.match(version):
                pass
            elif TWO_COMPONENT.match(version):
                if (rel, pkg, version) not in TWO_COMPONENT_VERSIONS:
                    errors.append(
                        f"{rel}: {pkg}={version} is a 2-component series pin, not an exact version "
                        f"(add explicit allowlist only for a genuine 2-component release)")
                else:
                    two_comp.append(f"{pkg}={version}")
            else:
                errors.append(f"{rel}: version is not a full exact version: {pkg}={version!r}")
        expected = EXPECTED_CONDA.get(rel)
        if expected is None:
            errors.append(f"{rel}: no explicit expected pin map")
        else:
            for pkg in sorted(set(expected) - set(actual)):
                errors.append(f"{rel}: required pinned dependency {pkg}={expected[pkg]} is missing")
            for pkg in sorted(set(actual) - set(expected)):
                errors.append(f"{rel}: unexpected direct dependency {pkg}={actual[pkg]}")
            for pkg in sorted(set(expected) & set(actual)):
                if actual[pkg] != expected[pkg]:
                    errors.append(f"{rel}: {pkg} is pinned to {actual[pkg]!r}, expected exact {expected[pkg]!r}")
        # Required tool packages must be present in parsed conda deps.
        for pkg in REQUIRED_CONDA_PACKAGES.get(rel, []):
            if pkg not in actual:
                errors.append(f"{rel}: required tool package {pkg!r} is not a parsed conda dependency")
        # Pip dependencies: exact expected commit URLs, full SHA only.
        exp_pip = EXPECTED_PIP.get(rel, [])
        if pip_deps != exp_pip:
            errors.append(f"{rel}: pip dependencies {pip_deps!r} != expected {exp_pip!r}")
        for pdep in pip_deps:
            if not GIT_COMMIT.match(pdep):
                errors.append(f"{rel}: pip dependency is not a full 40-hex commit git pin: {pdep!r}")
            else:
                git_count += 1
        repo = REQUIRED_GIT_REPOS.get(rel)
        if repo and not any(f"github.com/{repo}@" in p for p in pip_deps):
            errors.append(f"{rel}: required git tool {repo!r} missing from parsed pip dependencies")
        for item in conda_deps + pip_deps + channels:
            low = item.lower()
            for banned in ("docker", "singularity", "apptainer", "http://"):
                if banned in low:
                    errors.append(f"{rel}: banned directive/URL {banned!r} in parsed entry {item!r}")
    return errors, total, len(two_comp), git_count, two_comp


def main(argv=None):
    errors, total, typo_two, git_count, two_comp = audit(REPO)
    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    print(f"PASS env-pin audit: {len(list((REPO / 'envs').glob('*.yaml')))} specs, "
          f"{total} direct conda deps (all single exact name=version pins matching explicit map; "
          f"{typo_two} genuine 2-component allowlisted: {', '.join(sorted(two_comp))}); "
          f"{git_count} git pip deps pinned to full 40-hex commits; "
          f"required tool packages verified from parsed deps (incl. SUPPA2 perl); "
          "0 container directives; 0 unpinned/fuzzy pins")
    return 0


if __name__ == "__main__":
    sys.exit(main())
