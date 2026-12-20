#!/usr/bin/env python3
"""Exact lockfile/closure audit for oxo-flow-tcasia environments.

Usage: python3 test/check_env_locks.py [REPO_ROOT] [--solve [STEM ...]]

Checks:
  * envs/upstream/*.yaml direct-pin sources each have envs/<stem>.lock.yml;
  * the workflow references exactly the runtime .lock.yml files;
  * every lock's conda dependencies are exact channel::name=version=build
    entries, its pip dependencies are exact name==version pins or full
    40-hex commit git URLs, with no ranges/duplicates/unknown entries;
  * source direct conda pins appear in the lock at the same
    version/channel/build, and source pip git URLs/commit pins appear in
    the lock;
  * each lock's conda package set and pip pin/git sets are EXACTLY equal
    to envs/closure-manifest.json, and source_sha256 matches the source
    (any direct-spec edit requires re-locking and manifest update);
  * with --solve, conda is run for the selected source specs (all by
    default) on linux-64 with CONDA_OVERRIDE_GLIBC=2.17 and its package set
    must equal the lock + manifest exactly.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys

LOCK_CONDA_RE = re.compile(
    r"^(conda-forge|bioconda)::([A-Za-z0-9_.+-]+)=([^=]+)=([^=\s]+)$"
)
LOCK_PIP_PIN_RE = re.compile(r"^([A-Za-z0-9_.-]+)==([A-Za-z0-9.+!_-]+)$")
LOCK_GIT_RE = re.compile(
    r"^git\+https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$"
)
SOURCE_CONDA_RE = re.compile(
    r"^(?:(conda-forge|bioconda)::)?([A-Za-z0-9_.+-]+)=([^=\s]+)(?:=(\S+))?$"
)
SOURCE_PIP_GIT_RE = LOCK_GIT_RE
SOLVE_RE = re.compile(r"^([A-Za-z0-9_.-]+)(?:/[^:]+)?::([^=]+)==([^=]+)=(\S+)$")
ALLOWED_CHANNELS = ["conda-forge", "bioconda", "nodefaults"]
GLIBC_OVERRIDE = "2.17"


def parse_env(path: pathlib.Path):
    """Parse name, channels, conda deps and pip deps from an env YAML."""
    name = None
    channels = []
    conda = []
    pip = []
    section = None
    in_pip = False
    for lineno, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith((" ", "\t")):
            key, sep, val = line.partition(":")
            if not sep:
                raise ValueError(f"{path}:{lineno}: malformed top-level line {raw!r}")
            key = key.strip()
            if key == "name":
                name = val.strip().strip("\"'")
                section = None
            elif key in ("channels", "dependencies"):
                section = key
                in_pip = False
            else:
                raise ValueError(f"{path}:{lineno}: unexpected top-level key {key!r}")
            continue
        if section == "channels":
            m = re.match(r"^\s+-\s+(\S+)\s*$", line)
            if not m:
                raise ValueError(f"{path}:{lineno}: malformed channel {raw!r}")
            channels.append(m.group(1))
        elif section == "dependencies":
            if re.match(r"^\s+-\s+pip:\s*$", line):
                in_pip = True
                continue
            m = re.match(r"^\s+-\s+(.*)$", line)
            if not m:
                raise ValueError(f"{path}:{lineno}: malformed dependency {raw!r}")
            (pip if in_pip else conda).append(m.group(1).strip())
        else:
            raise ValueError(f"{path}:{lineno}: entry outside channels/dependencies")
    return name, channels, conda, pip


def exact_lock_conda(deps, label, errors):
    seen = {}
    out = []
    for spec in deps:
        m = LOCK_CONDA_RE.match(spec)
        if not m:
            errors.append(f"{label}: not exact channel::name=version=build: {spec!r}")
            continue
        ch, pkg, ver, build = m.groups()
        key = pkg.lower()
        if key in seen:
            errors.append(f"{label}: duplicate conda package {pkg} ({seen[key]}, {spec})")
        seen[key] = spec
        out.append(spec)
    return sorted(out)


def exact_lock_pip(deps, label, errors):
    pins = {}
    gits = []
    for spec in deps:
        if LOCK_GIT_RE.match(spec):
            if spec in gits:
                errors.append(f"{label}: duplicate git source {spec}")
            gits.append(spec)
            continue
        m = LOCK_PIP_PIN_RE.match(spec)
        if not m:
            errors.append(f"{label}: pip dependency is not exact name==version or full-commit git URL: {spec!r}")
            continue
        pkg, ver = m.groups()
        key = pkg.lower()
        if key in pins:
            errors.append(f"{label}: duplicate pip package {pkg} ({pins[key]}, {spec})")
        pins[key] = spec
    return sorted(pins.values(), key=str.lower), sorted(gits)


def normalize_solve(deps, label, errors):
    out = []
    for raw in deps:
        m = SOLVE_RE.match(str(raw))
        if not m:
            errors.append(f"{label}: malformed solver dependency {raw!r}")
            continue
        ch, pkg, ver, build = m.groups()
        if ch not in ("conda-forge", "bioconda"):
            errors.append(f"{label}: solver selected unexpected channel {ch!r}: {raw!r}")
            continue
        out.append(f"{ch}::{pkg}={ver}={build}")
    return sorted(out)


def conda_solve(source: pathlib.Path, timeout: int, errors):
    env = dict(os.environ)
    env["CONDA_OVERRIDE_GLIBC"] = GLIBC_OVERRIDE
    cmd = [
        os.environ.get("CONDA", "conda"), "env", "create", "--dry-run", "--json",
        "--platform", "linux-64", "-f", str(source),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout, env=env)
    except FileNotFoundError:
        errors.append(f"{source}: --solve requested but conda was not found")
        return None
    except subprocess.TimeoutExpired:
        errors.append(f"{source}: conda solve timed out after {timeout}s")
        return None
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        errors.append(f"{source}: conda solve failed (rc={proc.returncode}): "
                      + ((detail[-1] if detail else "")[:300]))
        return None
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        errors.append(f"{source}: conda solve output is not JSON: {exc}")
        return None
    deps = payload.get("dependencies")
    if not deps:
        errors.append(f"{source}: conda solve returned no dependencies")
        return None
    return normalize_solve(deps, f"{source} (solve)", errors)


def load_manifest(root: pathlib.Path, errors):
    path = root / "envs/closure-manifest.json"
    if not path.is_file():
        errors.append("missing envs/closure-manifest.json")
        return None
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        errors.append(f"envs/closure-manifest.json: invalid JSON: {exc}")
        return None
    if data.get("schema") != 1:
        errors.append(f"closure manifest: unsupported schema {data.get('schema')!r}")
    if data.get("platform") != "linux-64":
        errors.append(f"closure manifest: platform is {data.get('platform')!r}")
    envs = data.get("envs")
    if not isinstance(envs, dict) or not envs:
        errors.append("closure manifest: missing/empty envs map")
        return None
    return data


def check_source_direct(src, stem, lock_conda, lock_pip, errors):
    """Verify source direct pins are exact and represented in the lock."""
    conda_by_pkg = {}
    for spec in lock_conda:
        m = LOCK_CONDA_RE.match(spec)
        if m:
            conda_by_pkg[m.group(2).lower()] = m
    pip_pins = {m.group(1).lower(): m.groups() for spec in lock_pip
                if (m := LOCK_PIP_PIN_RE.match(spec))}
    git_set = set(lock_pip)
    for spec in src[2]:
        m = SOURCE_CONDA_RE.match(spec)
        if not m:
            errors.append(f"{stem}: malformed source conda pin {spec!r}")
            continue
        ch, pkg, ver, build_pat = m.groups()
        if re.search(r"[<>~^*]", ver):
            errors.append(f"{stem}: source pin is not exact: {spec!r}")
            continue
        hit = conda_by_pkg.get(pkg.lower())
        if not hit:
            errors.append(f"{stem}: lockfile missing source direct pin {pkg}={ver}")
            continue
        hch, hpkg, hver, hbuild = hit.groups()
        if hver != ver or (ch and hch != ch) or (build_pat and not fnmatch.fnmatchcase(hbuild, build_pat)):
            errors.append(f"{stem}: lock {hit.group(0)} does not match source pin {spec!r}")
    for spec in src[3]:
        if SOURCE_PIP_GIT_RE.match(spec):
            if spec not in git_set:
                errors.append(f"{stem}: lockfile missing source git pin {spec}")
            continue
        m = LOCK_PIP_PIN_RE.match(spec)
        if not m:
            errors.append(f"{stem}: source pip entry is not exact pin or full-commit git URL: {spec!r}")
            continue
        hit = pip_pins.get(m.group(1).lower())
        if not hit or hit[1] != m.group(2):
            errors.append(f"{stem}: lockfile missing/mismatched source pip pin {spec!r}")


def main(root: pathlib.Path, solve_stems, timeout: int) -> int:
    errors = []
    source_dir = root / "envs/upstream"
    sources = sorted(source_dir.glob("*.yaml"))
    locks = sorted((root / "envs").glob("*.lock.yml"))
    if not sources:
        errors.append("no envs/upstream/*.yaml source specs found")
    if len(sources) != len(locks):
        errors.append(f"{len(sources)} source specs but {len(locks)} lockfiles")
    stray_yaml = sorted(p.name for p in (root / "envs").glob("*.yaml"))
    if stray_yaml:
        errors.append(f"unexpected top-level envs/*.yaml source specs: {stray_yaml}")

    refs = set()
    for p in [root / "main.oxoflow", *sorted((root / "modules").glob("*.oxoflow"))]:
        refs.update(re.findall(r'conda\s*=\s*"envs/([^"]+)"', p.read_text()))
    lock_names = {p.name for p in locks}
    if refs != lock_names:
        errors.append("workflow env refs != lockfiles: "
                      f"missing={sorted(lock_names - refs)} extra={sorted(refs - lock_names)}")
    source_stems = {p.stem for p in sources}
    lock_stems = {p.name[:-len(".lock.yml")] for p in locks}
    if source_stems != lock_stems:
        errors.append("source/lock stems differ: "
                      f"missing locks={sorted(source_stems - lock_stems)} "
                      f"extra locks={sorted(lock_stems - source_stems)}")

    manifest = load_manifest(root, errors)
    menvs = manifest["envs"] if manifest else {}
    if manifest and set(menvs) != source_stems:
        errors.append("manifest envs != sources: "
                      f"missing={sorted(source_stems - set(menvs))} "
                      f"extra={sorted(set(menvs) - source_stems)}")

    lock_conda_by_stem = {}
    total_conda = total_pip = total_git = 0
    parsed_sources = {}
    for src in sources:
        stem = src.stem
        rel = f"envs/upstream/{src.name}"
        try:
            sname, schannels, sconda, spip = parse_env(src)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        parsed_sources[stem] = (sname, schannels, sconda, spip)
        if not sname or not sname.startswith("tcasia-"):
            errors.append(f"{rel}: env name must be tcasia-*: {sname!r}")
        if schannels != ALLOWED_CHANNELS:
            errors.append(f"{rel}: channels {schannels!r} != {ALLOWED_CHANNELS!r}")
        lock = root / "envs" / f"{stem}.lock.yml"
        if not lock.is_file():
            errors.append(f"missing lockfile for {stem}")
            continue
        try:
            lname, lchannels, lconda_raw, lpip_raw = parse_env(lock)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if lname != sname:
            errors.append(f"{lock.name}: name {lname!r} != source {sname!r}")
        if lchannels != ALLOWED_CHANNELS:
            errors.append(f"{lock.name}: channels {lchannels!r} != {ALLOWED_CHANNELS!r}")
        lconda = exact_lock_conda(lconda_raw, lock.name, errors)
        lpip, lgit = exact_lock_pip(lpip_raw, lock.name, errors)
        lock_conda_by_stem[stem] = lconda
        total_conda += len(lconda)
        total_pip += len(lpip)
        total_git += len(lgit)

        minfo = menvs.get(stem)
        if minfo is None:
            continue
        if minfo.get("source") != rel:
            errors.append(f"manifest {stem}: source {minfo.get('source')!r} != {rel!r}")
        sha = hashlib.sha256(src.read_bytes()).hexdigest()
        if minfo.get("source_sha256") != sha:
            errors.append(f"manifest {stem}: source_sha256 {minfo.get('source_sha256')!r} != current {sha}")
        mconda = sorted(minfo.get("conda_packages") or [])
        if lconda != mconda:
            missing = sorted(set(mconda) - set(lconda))
            extra = sorted(set(lconda) - set(mconda))
            errors.append(f"manifest {stem}: conda package set differs from lock "
                          f"missing={missing[:5]} extra={extra[:5]}")
        if len(mconda) != len(set(mconda)):
            errors.append(f"manifest {stem}: duplicate conda packages")
        mpip = sorted(minfo.get("pip_packages") or [], key=str.lower)
        if lpip != mpip:
            missing = sorted(set(mpip) - set(lpip))
            extra = sorted(set(lpip) - set(mpip))
            errors.append(f"manifest {stem}: pip package set differs from lock "
                          f"missing={missing[:5]} extra={extra[:5]}")
        mgit = sorted(minfo.get("pip_git_sources") or [])
        if lgit != mgit:
            errors.append(f"manifest {stem}: pip git sources differ from lock "
                          f"lock={lgit} manifest={mgit}")
        check_source_direct(parsed_sources[stem], stem, lconda_raw, lpip_raw, errors)

    solved = []
    if solve_stems:
        targets = list(source_stems) if solve_stems == ["__all__"] else solve_stems
        for stem in targets:
            if stem not in source_stems:
                errors.append(f"--solve: unknown stem {stem!r}")
                continue
            solved_pkgs = conda_solve(source_dir / f"{stem}.yaml", timeout, errors)
            if solved_pkgs is None:
                continue
            expected = lock_conda_by_stem.get(stem)
            if expected is not None and solved_pkgs != expected:
                missing = sorted(set(expected) - set(solved_pkgs))
                extra = sorted(set(solved_pkgs) - set(expected))
                errors.append(f"{stem}: live conda solve differs from lock "
                              f"missing={missing[:5]} extra={extra[:5]}")
            else:
                solved.append(stem)

    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    msg = (f"env lock audit passed: {len(sources)} exact closures, "
           f"{total_conda} conda packages, {total_pip} exact pip pins, "
           f"{total_git} commit-pinned git sources; exact match to closure manifest")
    if solve_stems:
        msg += f"; live conda solve verified for {len(solved)} env(s) (pip closures statically exact-pinned)"
    print(msg)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("root", nargs="?", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--solve", nargs="*", metavar="STEM")
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()
    solve = ["__all__"] if args.solve is not None and not args.solve else args.solve
    sys.exit(main(pathlib.Path(args.root), solve, args.timeout))
