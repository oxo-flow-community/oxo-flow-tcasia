#!/usr/bin/env python3
"""Static workflow/shell/container audit for oxo-flow-tcasia.

Verifies every rule shell and reference builder:
  * starts with `set -euo pipefail`
  * loads every {input}/{output}/{config.*}/{sample}/{log}/{source}
    placeholder through a single-quoted heredoc (no unquoted interpolation)
  * clears rule-scoped stale state (`rm -f --` or guarded `safe_rm_rf`)
  * fails closed (`exit 1`) and has no masked `|| true` / `touch` outputs
  * uses safe `rm -rf --` only on quoted variables guarded by safe_rm_rf/trap
Also checks config-knob wiring, default strand consistency, env references,
and absence of docker/singularity/container directives.
"""
import re
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class AuditError(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise AuditError(msg)


def load(path):
    return tomllib.loads(Path(path).read_text())


def workflow_shells(path):
    data = load(path)
    out = []
    for r in data.get("rules", []):
        if "shell" in r:
            out.append((str(path.relative_to(REPO)) + ":" + r["name"], r["shell"]))
    for ref in data.get("references", []):
        if "build" in ref:
            out.append((str(path.relative_to(REPO)) + ":ref:" + ref["name"], ref["build"]))
    return data, out


def audit_shell(name, sh):
    is_ref = ":ref:" in name
    check(sh.startswith("set -euo pipefail\n"), f"{name}: shell does not start with strict mode")
    lines = sh.splitlines()
    in_hd = False
    body = []
    outside = []
    for ln in lines:
        if re.search(r"<<'__OXO_TCASIA_ARGS__'", ln):
            check(not in_hd, f"{name}: nested heredoc start")
            in_hd = True
            continue
        if ln.strip() == "__OXO_TCASIA_ARGS__":
            check(in_hd, f"{name}: heredoc end without start")
            in_hd = False
            continue
        (body if in_hd else outside).append(ln)
    check(not in_hd, f"{name}: unterminated heredoc")
    check(body, f"{name}: no heredoc argument block")
    for ln in body:
        check("{source}" not in ln,
              f"{name}: {{source}} is shell-quoted by the engine; put the raw {{config.*}} path in the quoted heredoc")
    ph = re.compile(r"\{(?:input|output|config\.|sample|log|source)[^}]*\}")
    for ln in outside:
        if ln.lstrip().startswith("#"):
            continue
        m = ph.search(ln)
        check(not m, f"{name}: placeholder outside quoted heredoc: {m.group(0) if m else ''} in {ln.strip()!r}")
    # every placeholder in the workflow shell lives in the heredoc body
    check(any(ph.search(ln) for ln in body), f"{name}: heredoc body has no placeholders")
    check(not re.search(r"\|\|\s*true\b", sh), f"{name}: masked failure via || true")
    check(not re.search(r"(^|[;&|]\s*)touch\s", sh), f"{name}: touch placeholder output")
    for ln in lines:
        if "rm -rf" not in ln:
            continue
        check("rm -rf --" in ln, f"{name}: rm -rf without -- safety: {ln.strip()}")
        m = re.search(r'rm -rf --\s+(\S+)', ln)
        check(m is not None, f"{name}: cannot inspect rm -rf target: {ln.strip()}")
        target = m.group(1).rstrip(";")
        check(target.startswith('"$') or target == '"$scratch";',
              f"{name}: rm -rf target is not a quoted variable: {target!r}")
    check("exit 1" in sh, f"{name}: no fail-closed exit path")
    if is_ref:
        check("mktemp -d --" in sh, f"{name}: reference builder has no scratch dir")
        check(('mv -- "$scratch/index"' in sh) or ('mv -f -- "$scratch/events.ioe"' in sh),
              f"{name}: reference builder does not publish from scratch via mv")
    else:
        has_clear = ("rm -f --" in sh) or ("safe_rm_rf" in sh)
        check(has_clear, f"{name}: no stale-output clearing before tool run")
    if "rm -rf -- \"$target\"" in sh:
        check('""|"/"|"."|".."|"$HOME"' in sh,
              f"{name}: safe_rm_rf missing root/home/empty guard")


def strip_comments(text):
    return "\n".join(ln for ln in str(text).splitlines() if not ln.lstrip().startswith("#"))


def main():
    errors = []
    main_data, main_shells = workflow_shells(REPO / "main.oxoflow")
    mod_shells = []
    module_datas = []
    for mod in sorted((REPO / "modules").glob("*.oxoflow")):
        d, shells = workflow_shells(mod)
        module_datas.append(d)
        mod_shells.extend(shells)
    all_shells = main_shells + mod_shells
    check(len(main_shells) + len(mod_shells) >= 20, "expected 17 rule shells + 3 reference builders")
    for name, sh in all_shells:
        try:
            audit_shell(name, sh)
        except AuditError as e:
            errors.append(str(e))

    # Config knobs must all be wired into actual shell/reference/input/output
    # code (comments stripped; no ignored config keys).
    config = main_data.get("config", {})
    templates = []
    when_conditions = []
    for d in [main_data] + module_datas:
        for r in d.get("rules", []):
            templates.append(strip_comments(r.get("shell", "")))
            for k in ("input", "output"):
                templates.extend(strip_comments(x) for x in r.get(k, []))
            if "when" in r:
                templates.append(strip_comments(r["when"]))
                when_conditions.append(strip_comments(r["when"]))
        for ref in d.get("references", []):
            for k in ("source", "output", "build"):
                templates.append(strip_comments(ref.get(k, "")))
    joined = "\n".join(templates)
    for key in config:
        consumed = re.search(r"\{config\." + re.escape(key) + r"(?:\}|[^\w])", joined)
        if not consumed and not any(re.search(r"config\." + re.escape(key) + r"(?![\w])", w) for w in when_conditions):
            errors.append(f"config key {key!r} is never consumed by a shell/input/output/reference/when")
    for key in ("featurecounts_strand", "strandness", "salmon_library_type", "majiq_strandness"):
        check(key in config, f"missing config key {key}")

    # Shipped default strand configuration must be internally consistent:
    # featurecounts_strand empty (= auto from strandness), strandness
    # fr-firststrand, salmon ISR, majiq reverse.
    if config.get("strandness") != "fr-firststrand":
        errors.append(f"default strandness is {config.get('strandness')!r}")
    if config.get("featurecounts_strand") != "":
        errors.append(f"default featurecounts_strand must be '' (auto), got {config.get('featurecounts_strand')!r}")
    if config.get("salmon_library_type") != "ISR":
        errors.append(f"default salmon_library_type is {config.get('salmon_library_type')!r}")
    if config.get("majiq_strandness") != "reverse":
        errors.append(f"default majiq_strandness is {config.get('majiq_strandness')!r}")

    # featureCounts strand derivation and guard branches must exist.
    fc = dict(mod_shells + main_shells).get("modules/alignment.oxoflow:featurecounts", "")
    for needle in ("auto_strand=2", "auto_strand=1", "auto_strand=0", '-s "$fc_strand"'):
        if needle not in fc:
            errors.append(f"featurecounts shell missing strand logic: {needle}")
    # Exact upstream SUPPA2 formatting regex, not the rewritten one.
    fmt = dict(mod_shells + main_shells).get("modules/as_calling.oxoflow:format_suppa_fields", "")
    for needle in ("/(\\|.*\\|)\\t/", "s/$1//g", "s/\\|//g", "print"):
        if needle not in fmt:
            errors.append(f"format_suppa_fields missing upstream regex token: {needle}")
    if "s/^\\|" in fmt or ".*?" in fmt:
        errors.append("format_suppa_fields still uses the non-upstream anchored/non-greedy regex")
    spladder = dict(mod_shells + main_shells).get("modules/as_calling.oxoflow:spladder_run", "")
    for tok in ('annotation_dir="$scratch/annotation"', 'cp -- "$ref_gtf" "$annotation"',
                '--annotation "$annotation"'):
        if tok not in spladder:
            errors.append(f"spladder_run missing scratch annotation staging token: {tok!r}")
    if '--annotation "$ref_gtf"' in spladder:
        errors.append("spladder_run passes shared reference annotation path directly")

    # Container sweep: recursively scan parsed workflow TOML structures for
    # container directives, collect conda env references, and scan env spec
    # non-comment lines; every env layout must be source + runtime lock and
    # every runtime lock must be referenced.
    referenced = set()
    container_keys = {"container", "docker", "singularity", "apptainer", "podman", "image"}
    def scan_obj(obj, where):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in container_keys:
                    errors.append(f"{where}: container directive {k!r} present")
                if k == "conda" and isinstance(v, str):
                    referenced.add(v)
                    if not (REPO / v).is_file():
                        errors.append(f"{where}: missing conda env spec {v}")
                scan_obj(v, f"{where}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                scan_obj(v, f"{where}[{i}]")
    scan_obj(main_data, "main.oxoflow")
    for m, d in zip(sorted((REPO / "modules").glob("*.oxoflow")), module_datas):
        scan_obj(d, m.name)
    source_files = {f"envs/{p.name}" for p in (REPO / "envs/upstream").glob("*.yaml")}
    lock_files = {f"envs/{p.name}" for p in (REPO / "envs").glob("*.lock.yml")}
    if {f"envs/{Path(x).stem}.lock.yml" for x in source_files} != lock_files:
        errors.append("envs/upstream sources and runtime envs/*.lock.yml locks do not pair one-to-one")
    if list((REPO / "envs").glob("*.yaml")):
        errors.append("top-level envs/*.yaml sources present; runtime must use envs/*.lock.yml")
    if referenced != lock_files:
        errors.append(f"env reference mismatch: unused={sorted(lock_files - referenced)} missing={sorted(referenced - lock_files)}")
    env_files = lock_files
    scan_paths = [REPO / "main.oxoflow", *sorted((REPO / "modules").glob("*.oxoflow")),
                  *sorted((REPO / "envs/upstream").glob("*.yaml")), *sorted((REPO / "envs").glob("*.lock.yml"))]
    for p in scan_paths:
        text = "\n".join(ln for ln in p.read_text().splitlines() if not ln.lstrip().startswith("#"))
        for pat in (r"docker://", r"singularity:", r"^\s*container\s*=", r"container_image"):
            if re.search(pat, text, re.M):
                errors.append(f"{p.name}: residual container directive matching {pat!r}")

    # STAR resource contract and auto-built index parameter wiring.
    star_rule = None
    for d in module_datas:
        for r in d.get("rules", []):
            if r.get("name") == "star_align":
                star_rule = r
    if star_rule is None:
        errors.append("alignment::star_align rule not found for resource contract")
    else:
        res = star_rule.get("resources") or {}
        if res.get("threads") != 10 or res.get("memory") != "40G":
            errors.append(f"star_align resources must be threads=10 memory=40G, got {res!r}")
    star_refs = [r for r in main_data.get("references", []) if r.get("name") == "star_index_dir"]
    if len(star_refs) != 1:
        errors.append("expected exactly one star_index_dir reference builder")
    else:
        ref = star_refs[0]
        if ref.get("threads") != 8 or ref.get("memory") != "40G":
            errors.append(f"star_index_dir builder resources must be threads=8 memory=40G, got threads={ref.get('threads')!r} memory={ref.get('memory')!r}")
        build = ref.get("build", "")
        for needle in ('--sjdbOverhang "$overhang"', '--genomeSAindexNbases "$sa_nbases"',
                       'overhang=$((read_len - 1))', 'read_len must be >= 2',
                       'read_len=$((10#$read_len))', 'has leading zeros',
                       'genomeParameters.txt'):
            if needle not in build:
                errors.append(f"star_index_dir builder missing {needle!r}")
        if "read_len" not in build or "{config.read_len}" not in build:
            errors.append("star_index_dir builder does not consume config.read_len")

    # Base-10 numeric parsing sweep: no bash octal arithmetic on config values.
    shells_by_name = dict(mod_shells + main_shells)
    for name, needles in [
        ("modules/alignment.oxoflow:star_align",
         ["10#$limit_cfg", "leading zeros are not allowed"]),
        ("modules/as_calling.oxoflow:rmats_run",
         ["10#$read_len", "has leading zeros"]),
        ("modules/as_calling.oxoflow:majiq_create_ini",
         ["10#$read_len", "has leading zeros"]),
    ]:
        sh = shells_by_name.get(name, "")
        for needle in needles:
            if needle not in sh:
                errors.append(f"{name}: missing base-10 numeric guard {needle!r}")

    # Metadata rule count must match the modules.
    meta = (REPO / "metadata.json").read_text()
    rule_count = len(re.findall(r"^\[\[rules\]\]\s*$", "".join(
        m.read_text() for m in sorted((REPO / "modules").glob("*.oxoflow"))), re.M))
    m = re.search(r'"rule_count"\s*:\s*(\d+)', meta)
    if not m or int(m.group(1)) != rule_count:
        errors.append(f"metadata rule_count mismatch: metadata={m.group(1) if m else None} modules={rule_count}")

    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    print(f"PASS static audit: {len(all_shells)} strict+quoted shells "
          f"({rule_count} rules + 3 references), {len(config)} config keys wired, "
          f"{len(env_files)} conda env specs referenced, 0 container directives")
    return 0


if __name__ == "__main__":
    sys.exit(main())
