#!/usr/bin/env python3
"""Mutation / revert-sensitivity tests: each guard change must be caught."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import (
    TestFailure, check, make_variant, mutate_text, run_shell, shell_for,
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


def test_mutation_spladder_annotation_staging():
    stale_rel = "test/fixtures/reference/genes.gtf.pickle"
    with workspace() as root:
        stale = root / stale_rel
        stale.write_text("STALE-ANNOTATION-PICKLE\n")
        p = run_shell(shell_for(default_shells(), "spladder_run", SAMPLE), root)
        check(p.returncode == 0, f"baseline spladder failed: {p.stderr[-400:]}")
        argv = calls_for(root, "spladder")[0]["argv"]
        ann = argv[argv.index("--annotation") + 1]
        check(ann != "test/fixtures/reference/genes.gtf" and ann.startswith(str(root / "tmp") + "/oxo-tcasia-spladder."),
              f"baseline spladder did not stage annotation in scratch: {argv}")
        check(stale.read_text() == "STALE-ANNOTATION-PICKLE\n",
              "baseline spladder modified/shared annotation pickle")
    with variant_workspace([], [("modules/as_calling.oxoflow", "spladder_run",
                                 '--annotation "$annotation"', '--annotation "$ref_gtf"')]) as (root, shells):
        stale = root / stale_rel
        stale.write_text("STALE-ANNOTATION-PICKLE\n")
        p = run_shell(shell_for(shells, "spladder_run", SAMPLE), root)
        check(p.returncode == 0, f"mutant spladder failed unexpectedly: {p.stderr[-400:]}")
        check(stale.read_text() != "STALE-ANNOTATION-PICKLE\n",
              "passing shared annotation path directly was not observable (stale pickle unchanged)")
    print("  ok mutation: bypassing scratch annotation staging overwrites shared pickle (caught)")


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
            mutate_text(root / "envs/upstream/SUPPA2.yaml", old, new)
            check("perl" in (root / "envs/upstream/SUPPA2.yaml").read_text().lower(), "comment/name context missing")
            p = subprocess.run([sys.executable, "-B", str(root / "test/env_pin_audit.py")],
                               cwd=str(root), stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, timeout=60)
            check(p.returncode != 0, f"env-pin audit did not catch mutation: {name}")
            check(needle in p.stdout.lower(), f"env-pin audit failure for {name} lacks {needle}: {p.stdout[-500:]}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: env-pin audit catches perl-pin removal and python 3.8.20->3.8 weakening (B2)")


def _star_target_run(root, extra_args=()):
    from engine_run_test import run_engine, strip_envs
    strip_envs(root)
    (root / "tmp").mkdir(exist_ok=True)
    for mate in ("1", "2"):
        p = root / f"results/alignment/clean_fastq/sample_01_{mate}.clean.fastq.gz"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"clean\n")
    return run_engine(root, ["--samples", "first:1", "--target",
                             "alignment::star_align_cohort_sample_01"] + list(extra_args))


def test_mutation_star_memory_contract():
    """Removing STAR memory declarations must fail the static resource contract."""
    for rel, old, new, needle in [
        ("modules/alignment.oxoflow", 'threads = 10\nmemory = "40G"',
         "threads = 10", "star_align resources"),
        ("main.oxoflow", 'threads = 8\nmemory = "40G"',
         'threads = 8\nmemory = "16G"', "star_index_dir builder resources"),
    ]:
        tmp, root = mutated_clone()
        try:
            mutate_text(root / rel, old, new)
            p = run_static_audit(root)
            check(p.returncode != 0, f"static audit did not catch STAR memory mutation in {rel}")
            check(needle in p.stdout,
                  f"STAR memory mutation failure lacks {needle!r}: {p.stdout[-500:]}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: STAR memory resource contract catches star_align and star_index_dir regressions")


def test_mutation_star_index_params():
    """Star index guards: omitting either parameter flag, relaxing the read_len
    bound, or restoring bash-octal read_len arithmetic must be caught."""
    for label, flag in [("--sjdbOverhang", '--sjdbOverhang "$overhang" '),
                        ("--genomeSAindexNbases", '--genomeSAindexNbases "$sa_nbases" ')]:
        tmp, root = mutated_clone()
        try:
            mutate_text(root / "main.oxoflow", flag, "")
            p = _star_target_run(root)
            check(p.returncode != 0, f"mutation removing {label} was accepted")
            check(label.lstrip("-") in p.stdout,
                  f"STAR index param mutation failure does not identify {label}:\n{p.stdout[-1200:]}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: omitting --sjdbOverhang or --genomeSAindexNbases individually caught by genomeParameters validation")

    tmp, root = mutated_clone()
    try:
        mutate_text(root / "main.oxoflow",
                    '[ "$read_len" -ge 2 ] || { echo "star_index_dir: read_len must be >= 2 for STAR --sjdbOverhang: $read_len" >&2; exit 1; }',
                    "true")
        p = _star_target_run(root, ["--arg", "read_len=1"])
        check(p.returncode == 0,
              f"mutant read_len validation unexpectedly failed:\n{p.stdout[-1200:]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: relaxing read_len>=2 guard lets invalid overhang through (caught)")

    tmp, root = mutated_clone()
    try:
        old_guard = '''case "$read_len" in
    ''|*[!0-9]*) echo "star_index_dir: invalid read_len '$read_len' (expected integer >= 2, no leading zeros)" >&2; exit 1 ;;
    0) echo "star_index_dir: read_len must be >= 2 for STAR --sjdbOverhang: $read_len" >&2; exit 1 ;;
    0*) echo "star_index_dir: read_len '$read_len' has leading zeros (use canonical decimal)" >&2; exit 1 ;;
esac
read_len=$((10#$read_len))
'''
        new_guard = '''case "$read_len" in
    ''|*[!0-9]*) echo "star_index_dir: invalid read_len '$read_len' (expected integer >= 2)" >&2; exit 1 ;;
esac
'''
        mutate_text(root / "main.oxoflow", old_guard, new_guard)
        p = _star_target_run(root, ["--arg", "read_len=075"])
        check(p.returncode == 0,
              f"octal-regression mutant read_len=075 unexpectedly failed:\n{p.stdout[-1200:]}")
        sentinel = (root / "test/fixtures/reference/STAR_index/genomeParameters.txt").read_text()
        check("sjdbOverhang 60\n" in sentinel,
              f"octal-regression mutant did not reproduce sjdbOverhang 60: {sentinel!r}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  ok mutation: removing leading-zero guard + base-10 normalization reproduces octal sjdbOverhang 60 (caught)")


def _run_lock_audit(root):
    return subprocess.run(
        [sys.executable, "-B", str(Path(root) / "test/check_env_locks.py"), str(root)],
        cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, timeout=120)


def test_env_lock_mutations():
    """Exact closure audit must catch conda/pip deletion, addition, unpinning,
    source drift, manifest drift and git-commit drift."""
    def first_line(path, prefix):
        for line in path.read_text().splitlines():
            if line.startswith(prefix):
                return line
        raise TestFailure(f"no line starting {prefix!r} in {path}")
    checks = [
        ("delete conda package", "envs/ega.lock.yml", "conda package set differs"),
        ("append conda package", "envs/fastp.lock.yml", "conda package set differs"),
        ("delete pip pin", "envs/MAJIQ.lock.yml", "pip package set differs"),
        ("append pip pin", "envs/spladder.lock.yml", "pip package set differs"),
        ("unpin pip pin", "envs/MAJIQ.lock.yml", "not exact name==version"),
        ("source drift", "envs/upstream/SUPPA2.yaml", "source_sha256"),
        ("manifest drift", "envs/closure-manifest.json", "conda package set differs"),
        ("git commit drift", "envs/spladder.lock.yml", "pip git sources differ"),
    ]
    for name, rel, needle in checks:
        tmp, root = mutated_clone()
        try:
            target = root / rel
            text = target.read_text()
            if name == "delete conda package":
                line = first_line(target, "  - conda-forge::")
                text = text.replace(line + "\n", "", 1)
            elif name == "append conda package":
                text = text.rstrip("\n") + "\n  - conda-forge::totally-unrelated-pkg=9.9=0\n"
            elif name == "delete pip pin":
                line = first_line(target, "      - click==")
                text = text.replace(line + "\n", "", 1)
            elif name == "append pip pin":
                idx = text.rfind("      - git+https://")
                check(idx > 0, "spladder lock has no git source line")
                text = text[:idx] + "      - totally-unrelated-pkg==9.9\n" + text[idx:]
            elif name == "unpin pip pin":
                line = first_line(target, "      - click==")
                text = text.replace(line, line.replace("==", ">="), 1)
            elif name == "source drift":
                text += "# tampered source\n"
            elif name == "manifest drift":
                data = json.loads(text)
                data["envs"]["ega"]["conda_packages"].pop()
                text = json.dumps(data, indent=2) + "\n"
            elif name == "git commit drift":
                old = "65ceec839b9ff0cf96703c1605ee43667662f410"
                new = old[:-1] + ("0" if old[-1] != "0" else "1")
                text = text.replace(old, new)
            target.write_text(text)
            p = _run_lock_audit(root)
            check(p.returncode != 0, f"env-lock audit did not catch mutation: {name}")
            check(needle in p.stdout,
                  f"env-lock audit failure for {name} lacks {needle!r}: {p.stdout[-600:]}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print(f"  ok env-lock mutations: {len(checks)} closure/lock/source/git drift cases caught")


def main():
    tests = [
        test_mutation_strict_shell_static,
        test_mutation_unquoted_placeholder_static,
        test_mutation_format_regex,
        test_mutation_stale_cleanup,
        test_mutation_spladder_annotation_staging,
        test_mutation_featurecounts_strand,
        test_mutation_output_validation,
        test_mutation_read_len_knob,
        test_mutation_reference_source_quoting,
        test_mutation_star_memory_contract,
        test_mutation_star_index_params,
        test_env_pin_mutations,
        test_env_lock_mutations,
    ]
    for t in tests:
        t()
    print(f"PASS mutation/revert-sensitivity tests ({len(tests)} mutation groups caught)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
