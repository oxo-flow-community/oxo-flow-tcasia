#!/usr/bin/env python3
"""Mutation / revert-sensitivity tests: each guard change must be caught."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import (
    check, make_variant, mutate_text, run_shell, shell_for,
)
from boundary_support import (
    AS_OUT, FORMAT_FIXTURE, SAMPLE, calls_for, default_shells, mark_stale,
    variant_workspace, workspace,
)

OLD_PERL_RAW = r"perl -alne '{ /(\\|.*\\|)\\t/; s/$1//g; s/\\|//g; print }'"
BAD_PERL_RAW = r"perl -alne '{ s/^\\|.*?\\|\\t//; s/\\|//g; print }'"


def run_static_audit(root):
    return subprocess.run(
        [sys.executable, "-B", str(Path(root) / "test/static_audit.py")],
        cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)


def mutated_clone():
    tmp = tempfile.mkdtemp(prefix="oxo-tcasia-mut-")
    root = make_variant(tmp, [])
    return tmp, root


def test_mutation_strict_shell_static():
    tmp, root = mutated_clone()
    try:
        mutate_text(root / "modules/alignment.oxoflow",
                    "set -euo pipefail\nneed()", "set -eu\nneed()")
        p = run_static_audit(root)
        check(p.returncode != 0 and "strict mode" in p.stdout,
              f"static audit did not catch weakened strict mode: {p.stdout[-500:]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: weakened `set -euo pipefail` caught by static audit")


def test_mutation_unquoted_placeholder_static():
    tmp, root = mutated_clone()
    try:
        mutate_text(root / "modules/alignment.oxoflow",
                    'rm -f -- "$out_r1" "$out_r2" "$out_html" "$out_json"',
                    'rm -f -- "$out_r1" "$out_r2" "$out_html" "$out_json"\necho {output[0]} >/dev/null')
        p = run_static_audit(root)
        check(p.returncode != 0 and "placeholder outside quoted heredoc" in p.stdout,
              f"static audit did not catch unquoted interpolation: {p.stdout[-500:]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: unquoted placeholder interpolation caught by static audit")


def test_mutation_format_regex():
    with workspace() as root:
        # Baseline output matches the upstream oracle on the representative fixture.
        root_iso = root / f"{AS_OUT}/work/suppa2/{SAMPLE}/iso_tpm.txt"
        root_iso.write_text(FORMAT_FIXTURE)
        p = run_shell(shell_for(default_shells(), "format_suppa_fields", SAMPLE), root)
        check(p.returncode == 0, f"baseline format failed: {p.stderr[-400:]}")
        base_out = (root / f"{AS_OUT}/work/suppa2/{SAMPLE}/iso_tpm_formatted.txt").read_text()
        check("ENST000001.1\t42.5" in base_out and "ENST000001.1ENSG" not in base_out,
              f"baseline format wrong: {base_out!r}")
    with variant_workspace([], [("modules/as_calling.oxoflow", "format_suppa_fields",
                                 OLD_PERL_RAW, BAD_PERL_RAW)]) as (root, shells):
        root_iso = root / f"{AS_OUT}/work/suppa2/{SAMPLE}/iso_tpm.txt"
        root_iso.write_text(FORMAT_FIXTURE)
        p = run_shell(shell_for(shells, "format_suppa_fields", SAMPLE), root)
        check(p.returncode == 0, f"mutant format failed unexpectedly: {p.stderr[-400:]}")
        mut_out = (root / f"{AS_OUT}/work/suppa2/{SAMPLE}/iso_tpm_formatted.txt").read_text()
        check(mut_out != base_out, "reverting regex mutation produced identical output; test not sensitive")
        check("ENST000001.1ENSG" in mut_out,
              f"expected old broken regex to concatenate pipe fields: {mut_out!r}")
    print("  ok mutation: reverting format_suppa_fields to port regex changes output (caught)")


def test_mutation_stale_cleanup():
    with workspace() as root:
        stale = mark_stale(root, [f"{AS_OUT}/{SAMPLE}/spladder/old.pickle"])
        p = run_shell(shell_for(default_shells(), "spladder_run", SAMPLE), root)
        check(p.returncode == 0, f"baseline spladder failed: {p.stderr[-400:]}")
        check(not Path(stale[0]).exists(), "baseline spladder did not clear stale pickle")
    with variant_workspace([], [("modules/as_calling.oxoflow", "spladder_run",
                                 'safe_rm_rf "$out_dir"\nmkdir -p -- "$out_dir"',
                                 'mkdir -p -- "$out_dir"')]) as (root, shells):
        stale = mark_stale(root, [f"{AS_OUT}/{SAMPLE}/spladder/old.pickle"])
        p = run_shell(shell_for(shells, "spladder_run", SAMPLE), root)
        check(p.returncode == 0, f"mutant spladder failed unexpectedly: {p.stderr[-400:]}")
        check(Path(stale[0]).exists(),
              "removing spladder stale cleanup mutation was not observable (stale marker vanished)")
    print("  ok mutation: removing SplAdder stale cleanup leaves stale pickle (caught)")


def test_mutation_featurecounts_strand():
    with variant_workspace([], [("modules/alignment.oxoflow", "featurecounts",
                                 "fr-firststrand)  auto_strand=2 ;;",
                                 "fr-firststrand)  auto_strand=0 ;;")]) as (root, shells):
        p = run_shell(shell_for(shells, "featurecounts", SAMPLE), root)
        check(p.returncode == 0, f"mutant featurecounts failed: {p.stderr[-400:]}")
        argv = calls_for(root, "featureCounts")[0]["argv"]
        got = argv[argv.index("-s") + 1]
        check(got == "0", f"strand mutation expected -s 0, got {got!r}")
    print("  ok mutation: featurecounts fr-firststrand->0 mapping produces -s 0 (caught)")


def test_mutation_output_validation():
    old = ('for f in "$out_r1" "$out_r2" "$out_html" "$out_json"; do\n'
           '    [ -s "$f" ] || { echo "fastp_qc: missing or empty output: $f" >&2; exit 1; }\n'
           'done')
    with variant_workspace([], [("modules/alignment.oxoflow", "fastp_qc", old, "true")]) as (root, shells):
        p = run_shell(shell_for(shells, "fastp_qc", SAMPLE), root,
                      {"STUB_SKIP_OUTPUT_TOOL": "fastp"})
        check(p.returncode == 0,
              f"removing fastp output validation mutation not observable (rc={p.returncode})")
        check(not (root / f"{RESULTS_ALIGN}/qc/{SAMPLE}_fastp.html").exists(),
              "mutant unexpectedly wrote html output")
    print("  ok mutation: removing fastp output validation accepts exit-0-no-output (caught)")


def test_mutation_read_len_knob():
    with variant_workspace([('read_len = 150', 'read_len = 75')],
                           [("modules/as_calling.oxoflow", "rmats_run",
                             '--readLength "$read_len"', "--readLength 150")]) as (root, shells):
        p = run_shell(shell_for(shells, "rmats_run", SAMPLE), root)
        check(p.returncode == 0, f"mutant rmats failed: {p.stderr[-400:]}")
        argv = calls_for(root, "rmats.py")[0]["argv"]
        got = argv[argv.index("--readLength") + 1]
        check(got == "150", f"read_len mutation expected hardcoded 150, got {got!r}")
    print("  ok mutation: hardcoding rmats readLength ignores read_len=75 (caught)")


RESULTS_ALIGN = "results/alignment"


def test_mutation_reference_source_quoting():
    """B1 regression: engine-quoted {source} inside a quoted heredoc must be
    caught statically and by the real engine run (STAR receives literal quotes)."""
    from engine_run_test import run_engine, strip_envs
    tmp, root = mutated_clone()
    try:
        mutate_text(root / "main.oxoflow",
                    "{config.genome_fasta}\n{config.star_index_dir}",
                    "{source}\n{config.star_index_dir}")
        p_static = run_static_audit(root)
        check(p_static.returncode != 0 and "{source}" in p_static.stdout,
              f"static audit did not catch {{source}} inside quoted heredoc: {p_static.stdout[-500:]}")
        strip_envs(root)
        (root / "tmp").mkdir(exist_ok=True)
        p = run_engine(root)
        check(p.returncode != 0, "engine run accepted {source} double-quoting regression")
        check("STAR stub: missing --genomeFastaFiles" in p.stdout or
              "'test/fixtures/reference/genome.fa'" in p.stdout,
              f"engine failure did not expose quoted source path:\n{p.stdout[-1500:]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: {source} inside quoted heredoc (B1) caught by static audit and real engine run")


def test_env_pin_mutations():
    """B2 regressions: removing perl=5.32.1 or weakening python=3.8.20→3.8
    must fail the env-pin audit even though comments/other env names mention them."""
    cases = [
        ("remove perl pin", "  - perl=5.32.1\n", "", "perl"),
        ("weaken python pin", "python=3.8.20", "python=3.8", "python"),
    ]
    for name, old, new, needle in cases:
        tmp, root = mutated_clone()
        try:
            mutate_text(root / "envs/SUPPA2.yaml", old, new)
            check("perl" in (root / "envs/SUPPA2.yaml").read_text().lower(), "comment/name context missing")
            p = subprocess.run([sys.executable, "-B", str(root / "test/env_pin_audit.py")],
                               cwd=str(root), stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, timeout=60)
            check(p.returncode != 0, f"env-pin audit did not catch mutation: {name}")
            check(needle in p.stdout.lower(), f"env-pin audit failure for {name} lacks {needle}: {p.stdout[-500:]}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: env-pin audit catches perl-pin removal and python 3.8.20->3.8 weakening (B2)")


def main():
    tests = [
        test_mutation_strict_shell_static,
        test_mutation_unquoted_placeholder_static,
        test_mutation_format_regex,
        test_mutation_stale_cleanup,
        test_mutation_featurecounts_strand,
        test_mutation_output_validation,
        test_mutation_read_len_knob,
        test_mutation_reference_source_quoting,
        test_env_pin_mutations,
    ]
    for t in tests:
        t()
    print(f"PASS mutation/revert-sensitivity tests ({len(tests)} mutation groups caught)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
