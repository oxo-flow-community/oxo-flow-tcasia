#!/usr/bin/env python3
"""Strand-configuration consistency tests and MAJIQ gating branch tests."""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import OXO, REPO, assert_clean_tmp, check, run_shell, shell_for
from boundary_support import (
    SAMPLE, calls_for, variant_workspace, workspace,
)

FC_LINE = 'featurecounts_strand = ""'
STRAND_FIRST = 'strandness = "fr-firststrand"'
STRAND_SECOND = 'strandness = "fr-secondstrand"'
STRAND_UNSTRANDED = 'strandness = "fr-unstranded"'
SALMON_ISR = 'salmon_library_type = "ISR"'
MAJIQ_REV = 'majiq_strandness = "reverse"'


def parse_dash(argv, value_flags):
    opts, pos, i = {}, [], 0
    while i < len(argv):
        a = argv[i]
        if a in value_flags:
            opts[a] = argv[i + 1] if i + 1 < len(argv) else None
            i += 2
        elif a.startswith("-"):
            opts[a] = True
            i += 1
        else:
            pos.append(a)
            i += 1
    return opts, pos


def featurecounts_strand_matrix():
    cases = [
        ("default fr-firststrand auto", [], "2"),
        ("fr-secondstrand auto", [(STRAND_FIRST, STRAND_SECOND)], "1"),
        ("fr-unstranded auto", [(STRAND_FIRST, STRAND_UNSTRANDED)], "0"),
        ("explicit override 0", [(FC_LINE, 'featurecounts_strand = "0"')], "0"),
        ("explicit override 1", [(FC_LINE, 'featurecounts_strand = "1"')], "1"),
        ("explicit override 2", [(FC_LINE, 'featurecounts_strand = "2"')], "2"),
    ]
    for name, repls, want in cases:
        with variant_workspace(repls) as (root, shells):
            p = run_shell(shell_for(shells, "featurecounts", SAMPLE), root)
            check(p.returncode == 0, f"featurecounts strand case {name!r} failed: {p.stderr[-600:]}")
            calls = calls_for(root, "featureCounts")
            check(len(calls) == 1, f"featurecounts {name}: calls={calls}")
            opts, _ = parse_dash(calls[0]["argv"], {"-T", "-t", "-g", "-s", "-a", "-o"})
            check(opts.get("-s") == want, f"featurecounts {name}: expected -s {want}, got {opts.get('-s')!r}")
            assert_clean_tmp(root)
    bad = [
        ("invalid explicit", [(FC_LINE, 'featurecounts_strand = "3"')], "invalid featurecounts_strand"),
        ("invalid strandness", [(STRAND_FIRST, 'strandness = "weird"')], "invalid strandness"),
    ]
    for name, repls, needle in bad:
        with variant_workspace(repls) as (root, shells):
            p = run_shell(shell_for(shells, "featurecounts", SAMPLE), root)
            check(p.returncode != 0, f"featurecounts {name}: should fail closed")
            check(needle in p.stderr, f"featurecounts {name}: missing error {needle!r}: {p.stderr[-400:]}")
            check(not calls_for(root, "featureCounts"), f"featurecounts {name}: tool ran despite bad config")
    # Explicit `--arg featurecounts_strand=2` through the engine's config path.
    plan, _ = plan_statuses(["--arg", "featurecounts_strand=2"])
    with workspace() as root:
        p = run_shell(plan["featurecounts"]["command"], root)
        check(p.returncode == 0, f"CLI featurecounts override failed: {p.stderr[-500:]}")
        argv = calls_for(root, "featureCounts")[0]["argv"]
        got = argv[argv.index("-s") + 1]
        check(got == "2", f"CLI --arg featurecounts_strand=2 rendered -s {got!r}")
    print("  ok featurecounts strand matrix (auto 2/1/0 + explicit 0/1/2 + CLI override + invalid fail-closed)")


def salmon_strand_matrix():
    cases = [
        ("default", [], "ISR"),
        ("fr-secondstrand", [(STRAND_FIRST, STRAND_SECOND),
                             (SALMON_ISR, 'salmon_library_type = "ISF"')], "ISF"),
        ("fr-unstranded", [(STRAND_FIRST, STRAND_UNSTRANDED),
                           (SALMON_ISR, 'salmon_library_type = "IU"')], "IU"),
    ]
    for name, repls, want in cases:
        with variant_workspace(repls) as (root, shells):
            p = run_shell(shell_for(shells, "salmon_quant", SAMPLE), root)
            check(p.returncode == 0, f"salmon {name} failed: {p.stderr[-600:]}")
            calls = calls_for(root, "salmon")
            check(len(calls) == 1, f"salmon {name}: calls={calls}")
            argv = calls[0]["argv"]
            lib = argv[argv.index("-l") + 1] if "-l" in argv else None
            check(lib == want, f"salmon {name}: expected -l {want}, got {lib!r}")
            assert_clean_tmp(root)
    # Mismatch between strandness and explicit derived key is a hard error.
    with variant_workspace([(STRAND_FIRST, STRAND_SECOND)]) as (root, shells):
        p = run_shell(shell_for(shells, "salmon_quant", SAMPLE), root)
        check(p.returncode != 0, "salmon must reject strandness/salmon_library_type mismatch")
        check("inconsistent" in p.stderr, f"salmon mismatch error unclear: {p.stderr[-400:]}")
        check(not calls_for(root, "salmon"), "salmon ran despite inconsistent strand config")
    print("  ok salmon strand matrix (ISR/ISF/IU + mismatch fail-closed)")


def majiq_strand_matrix():
    cases = [
        ("default", [], "reverse"),
        ("fr-secondstrand", [(STRAND_FIRST, STRAND_SECOND),
                             (MAJIQ_REV, 'majiq_strandness = "forward"')], "forward"),
        ("fr-unstranded", [(STRAND_FIRST, STRAND_UNSTRANDED),
                           (MAJIQ_REV, 'majiq_strandness = "none"')], "none"),
    ]
    for name, repls, want in cases:
        with variant_workspace(repls) as (root, shells):
            p = run_shell(shell_for(shells, "majiq_create_ini", SAMPLE), root)
            check(p.returncode == 0, f"majiq create_ini {name} failed: {p.stderr[-600:]}")
            ini = (root / f"results/as_calling/work/majiq/{SAMPLE}/build.ini").read_text()
            check(f"strandness={want}\n" in ini, f"majiq {name}: expected strandness={want}, got {ini!r}")
            assert_clean_tmp(root)
    with variant_workspace([(STRAND_FIRST, STRAND_SECOND)]) as (root, shells):
        p = run_shell(shell_for(shells, "majiq_create_ini", SAMPLE), root)
        check(p.returncode != 0, "majiq must reject strandness/majiq_strandness mismatch")
        check("inconsistent" in p.stderr, f"majiq mismatch error unclear: {p.stderr[-400:]}")
    print("  ok majiq strand matrix (reverse/forward/none + mismatch fail-closed)")


def plan_statuses(extra_args):
    import shutil
    import tempfile
    work = tempfile.mkdtemp(prefix="oxo-tcasia-plan-")
    try:
        cmd = [OXO, "dry-run", "main.oxoflow", "--samples", "first:1",
               "--json", "-d", work] + extra_args
        p = subprocess.run(cmd, cwd=str(REPO), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, timeout=120)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    check(p.returncode == 0, f"dry-run failed: {p.stderr[-600:]}")
    d = json.loads(p.stdout)
    return {r["name"].split("::")[-1].split("_cohort_")[0]: r for r in d["plan"]}, d


def majiq_gating():
    default, d0 = plan_statuses([])
    majiq_rules = ["majiq_create_ini", "majiq_build", "majiq_psi", "voila_modulize", "voila_tsv"]
    for r in majiq_rules:
        check(r in default, f"default plan missing {r}")
        check(default[r]["status"] == "skip" and "when condition false" in (default[r].get("reason") or ""),
              f"default plan must skip {r} via when condition: {default[r]}")
    check(len(d0.get("reference_builds", [])) == 3, f"expected 3 reference builds: {d0.get('reference_builds')}")
    enabled, d1 = plan_statuses(["--arg", "run_majiq=true"])
    for r in majiq_rules:
        check(enabled[r]["status"] == "run", f"run_majiq=true must schedule {r}: {enabled[r]}")
    check(len([r for r in enabled.values() if r["status"] == "run"]) == 17,
          "all 17 rules must schedule with run_majiq=true")
    # Every rendered command in both plans starts strict and has no literal placeholder.
    for plan in (default, enabled):
        for name, r in plan.items():
            cmd = r.get("command") or ""
            check(cmd.startswith("set -euo pipefail"), f"{name}: plan command not strict")
            check("{config." not in cmd and "{input" not in cmd and "{output" not in cmd,
                  f"{name}: unexpanded placeholder in plan command")
    print("  ok MAJIQ gate: 5 rules skip by default, all 17 schedule with run_majiq=true")


def majiq_enabled_chain():
    with variant_workspace([("run_majiq = false", "run_majiq = true")]) as (root, shells):
        steps = [
            ("majiq_create_ini", f"results/as_calling/work/majiq/{SAMPLE}/build.ini",
             "strandness=reverse"),
            ("majiq_build", f"results/as_calling/{SAMPLE}/majiq/splicegraph.sql", "SQLite"),
            ("majiq_psi", f"results/as_calling/{SAMPLE}/majiq/{SAMPLE}.psi.tsv", "LSV1\t0.75"),
            ("voila_modulize", f"results/as_calling/{SAMPLE}/majiq/modulized/module1.tsv", "M1\t0.75"),
            ("voila_tsv", f"results/as_calling/{SAMPLE}/majiq/{SAMPLE}.voila.tsv", "LSV1\t0.75"),
        ]
        for rule, rel, needle in steps:
            p = run_shell(shell_for(shells, rule, SAMPLE), root)
            check(p.returncode == 0, f"enabled MAJIQ chain {rule} failed: {p.stderr[-700:]}")
            text = (root / rel).read_text()
            check(needle in text, f"enabled MAJIQ chain {rule}: {rel} missing {needle!r}: {text!r}")
            assert_clean_tmp(root)
        check(len(calls_for(root, "majiq")) == 2, "expected majiq build+psi calls")
        check(len(calls_for(root, "voila")) == 2, "expected voila modulize+tsv calls")
    print("  ok MAJIQ enabled chain executed (5 gated rules produce outputs with numeric assertions)")


def main():
    featurecounts_strand_matrix()
    salmon_strand_matrix()
    majiq_strand_matrix()
    majiq_gating()
    majiq_enabled_chain()
    print("PASS strand-config + MAJIQ gate tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
