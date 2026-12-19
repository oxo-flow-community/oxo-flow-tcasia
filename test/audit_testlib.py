#!/usr/bin/env python3
"""Shared offline helpers for the oxo-flow-tcasia audit/boundary tests."""
import os
import re
import shutil
import subprocess
import tempfile
import json
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OXO = os.environ.get("OXO", "oxo-flow")
EXCLUDE = {".git", "results", ".oxo-flow", "logs", "__pycache__"}
HEREDOC_DELIM = "__OXO_TCASIA_ARGS__"


class TestFailure(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise TestFailure(msg)


def render_shells(workflow="main.oxoflow", cwd=None, env=None):
    """Run `oxo-flow debug` and return {rule_instance_name: expanded_shell}."""
    cwd = Path(cwd or REPO)
    cmd = [OXO, "debug", str(workflow)]
    e = os.environ.copy()
    if env:
        e.update(env)
    p = subprocess.run(cmd, cwd=str(cwd), env=e, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, timeout=120)
    if p.returncode != 0:
        raise TestFailure(f"oxo-flow debug failed: {p.stdout[-3000:]}")
    out = p.stdout
    shells = {}
    parts = re.split(r"^── Rule: (.+?) ──\s*$", out, flags=re.M)
    for i in range(1, len(parts) - 1, 2):
        name, body = parts[i], parts[i + 1]
        m = re.search(r"^  Shell \(expanded\): ", body, flags=re.M)
        if not m:
            continue
        rest = body[m.end():]
        dep = re.search(r"\n  Dependencies: ", rest)
        shell = rest[:dep.start()] if dep else rest
        if shell.endswith("\n"):
            shell = shell[:-1]
        shells[name] = shell
    if not shells:
        raise TestFailure(f"no rendered shells for {workflow}")
    return shells


def shell_for(shells, rule, sample="sample_01"):
    """Find one instance's rendered shell for a rule name (short or namespaced)."""
    for cand in (f"{rule}_cohort_{sample}", f"{rule}_{sample}", rule):
        if cand in shells:
            return shells[cand]
    matches = [k for k in shells
               if k == rule or k.startswith(rule + "_") or
               ("::" in k and k.split("::", 1)[1].startswith(rule + "_"))]
    for m in matches:
        if m.endswith(f"_{sample}"):
            return shells[m]
    if len(matches) == 1:
        return shells[matches[0]]
    if matches:
        for m in matches:
            if sample in m:
                return shells[m]
    raise TestFailure(f"no rendered shell for {rule} sample {sample}; got {sorted(shells)[:8]}")


def shell_for_prefix(shells, rule_fragment):
    for k, v in shells.items():
        if rule_fragment in k:
            return v
    raise TestFailure(f"no rendered shell containing {rule_fragment}")


def clone_repo(dst):
    """Copy the repo working tree (excluding run state/.git) to dst."""
    dst = Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in EXCLUDE]
        rel = os.path.relpath(root, REPO)
        target = dst if rel == "." else dst / rel
        target.mkdir(parents=True, exist_ok=True)
        for f in files:
            shutil.copy2(Path(root) / f, target / f)
    return dst


def make_variant(tmpdir, replacements, module_patches=None):
    """Clone the repo, apply exact text replacements, optionally patch rule shells."""
    root = clone_repo(Path(tmpdir) / "repo")
    main = root / "main.oxoflow"
    text = main.read_text()
    for old, new in replacements:
        if old not in text:
            raise TestFailure(f"variant replacement not found: {old!r}")
        text = text.replace(old, new, 1)
    main.write_text(text)
    for module, rule, old, new in (module_patches or []):
        mutate_rule_shell(root / module, rule, old, new)
    return root


def mutate_rule_shell(module_path, rule_name, old, new):
    """Replace `old` with `new` inside the shell block of one rule."""
    path = Path(module_path)
    text = path.read_text()
    starts = [m.start() for m in re.finditer(r"^\[\[rules\]\]\s*$", text, re.M)]
    starts.append(len(text))
    for i in range(len(starts) - 1):
        chunk = text[starts[i]:starts[i + 1]]
        mname = re.search(r'^name = "([^"]+)"', chunk, re.M)
        if not mname or mname.group(1) != rule_name:
            continue
        m = re.search(r'shell = """\n.*?\n"""', chunk, re.M | re.S)
        if not m:
            raise TestFailure(f"no shell block for {rule_name}")
        block = m.group(0)
        if old not in block:
            raise TestFailure(f"mutation target not found in {rule_name}: {old!r}")
        new_block = block.replace(old, new, 1)
        out = text[:starts[i]] + chunk[:m.start()] + new_block + chunk[m.end():] + text[starts[i + 1]:]
        path.write_text(out)
        return
    raise TestFailure(f"rule {rule_name} not found in {module_path}")


def mutate_text(path, old, new):
    path = Path(path)
    text = path.read_text()
    if old not in text:
        raise TestFailure(f"mutation target not found in {path}: {old!r}")
    path.write_text(text.replace(old, new, 1))


def make_workdir(tmp):
    root = Path(tmp)
    root.mkdir(parents=True, exist_ok=True)
    (root / "tmp").mkdir(exist_ok=True)
    (root / "stubs").mkdir(exist_ok=True)
    return root


def run_shell(shell, root, env_extra=None, timeout=60):
    root = Path(root)
    env = os.environ.copy()
    env["PATH"] = f"{root / 'stubs'}:{env.get('PATH', '')}"
    env["TMPDIR"] = str(root / "tmp")
    env["STUB_ARGS"] = str(root / "stub_args.jsonl")
    if env_extra:
        env.update({k: str(v) for k, v in env_extra.items()})
    return subprocess.run(["bash", "-c", shell], cwd=str(root), env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, timeout=timeout)


def stub_calls(root):
    path = Path(root) / "stub_args.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def calls_for(root, tool):
    return [c for c in stub_calls(root) if c["tool"] == tool]


def parse_opts(argv, value_flags, multi_flags=()):
    """Parse GNU-style long options into {flag: value-or-list} plus positionals."""
    opts = {}
    pos = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in value_flags or a in multi_flags:
            vals = []
            i += 1
            while i < len(argv) and (not argv[i].startswith("-") or argv[i] == "-"):
                vals.append(argv[i])
                i += 1
                if a not in multi_flags:
                    break
            if a in multi_flags:
                opts[a] = vals
            else:
                opts[a] = vals[0] if vals else None
            continue
        if a.startswith("-"):
            opts.setdefault(a, []).append(True)
        else:
            pos.append(a)
        i += 1
    return opts, pos


def write_file(root, rel, data):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(data)
    return p


def assert_clean_tmp(root):
    tmp = Path(root) / "tmp"
    leftovers = list(tmp.iterdir()) if tmp.exists() else []
    check(not leftovers, f"scratch/tmp leftovers after rule exit: {leftovers}")


def load_toml(path):
    return tomllib.loads(Path(path).read_text())


def render_reference_builds(root):
    """Return {name: (output, rendered_build_shell)} for main.oxoflow references."""
    root = Path(root)
    data = load_toml(root / "main.oxoflow")
    config = data.get("config", {})
    out = {}
    pat = r"\{(source|config\.[A-Za-z0-9_]+)\}"
    for ref in data.get("references", []):
        build = ref["build"]
        source = ref.get("source", "")
        def repl(m):
            tok = m.group(1)
            if tok == "source":
                return str(source)
            if tok.startswith("config."):
                return str(config.get(tok.split(".", 1)[1], ""))
            return m.group(0)
        source = re.sub(pat, repl, source)
        rendered = re.sub(pat, repl, build)
        rendered_output = re.sub(pat, repl, ref["output"])
        out[ref["name"]] = (rendered_output, rendered)
    return out


def safe_unlink_tree(path):
    p = Path(path)
    if p.exists():
        shutil.rmtree(p, ignore_errors=True)
