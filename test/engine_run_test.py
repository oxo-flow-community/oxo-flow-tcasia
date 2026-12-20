#!/usr/bin/env python3
"""Actual oxo-flow v0.36.1 engine-level `run` tests with stub tools.

Covers reference-builder rendering/execution (the engine shell-quotes
`{source}` and renders config placeholders), all 34 rule instances on the
default fixture, reference failure injection, and an adversarial-path run
(spaces, single quotes, `$()`, `;`, `&`, parentheses) through the real engine.

The conda `environment` blocks are removed from the temporary copy so rules
execute in the bare system shell with deterministic stubs on PATH (no conda
env creation, no network, no reference downloads). Shells and reference
build logic are unchanged.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import OXO, check, clone_repo, write_file
import boundary_stubs
from boundary_alignment import parse_star
from boundary_quoting import (
    assert_no_pwned, special_paths, special_replacements,
)

# Engine's wildcard guard restricts sample IDs to ^[A-Za-z0-9._/-]+$, so the
# engine-level run uses a safe sample id while config paths (reads, refs,
# outputs) carry spaces, single quotes, $(), ;, &, parentheses. Sample-ID
# quoting itself is exercised in the shell-level tests with the engine's
# wildcard guard bypassed.
ENGINE_SAMPLE = "sample_01"

ENV_BLOCK = re.compile(r'\n\[(?:rules|references)\.environment\]\nconda = "[^"]+"\n')


def strip_envs(root):
    for p in [root / "main.oxoflow", *sorted((root / "modules").glob("*.oxoflow"))]:
        text = ENV_BLOCK.sub("\n", p.read_text())
        check("rules.environment" not in text and "references.environment" not in text,
              f"environment block remained in {p.name}")
        p.write_text(text)


def prepare_root(tmp, replacements=None):
    root = clone_repo(Path(tmp) / "root")
    if replacements:
        main = root / "main.oxoflow"
        text = main.read_text()
        for old, new in replacements:
            check(old in text, f"replacement target missing: {old!r}")
            text = text.replace(old, new, 1)
        main.write_text(text)
    strip_envs(root)
    (root / "tmp").mkdir(exist_ok=True)
    return root


def run_engine(root, extra_args=(), defaults=None, timeout=240):
    boundary_stubs.install_all_stubs(
        root / "stubs", log_path=root / "stub_args.jsonl", defaults=defaults or {})
    env = os.environ.copy()
    env["PATH"] = f"{root / 'stubs'}:{env.get('PATH', '')}"
    env["TMPDIR"] = str(root / "tmp")
    env["STUB_ARGS"] = str(root / "stub_args.jsonl")
    cmd = [OXO, "run", "main.oxoflow", "--skip-env-setup", "-j", "4",
           "--timeout", "60", "--no-report-snapshot"] + list(extra_args)
    return subprocess.run(cmd, cwd=str(root), env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, timeout=timeout)


def stub_calls(root):
    path = Path(root) / "stub_args.jsonl"
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def count_calls(calls):
    return Counter((c["tool"], c.get("sub", "")) for c in calls)


def expected_default_outputs(s):
    aligned = f"results/alignment/aligned/{s}/{s}"
    aso = f"results/as_calling/{s}"
    return [
        f"results/alignment/clean_fastq/{s}_1.clean.fastq.gz",
        f"results/alignment/clean_fastq/{s}_2.clean.fastq.gz",
        f"results/alignment/qc/{s}_fastp.html",
        f"results/alignment/qc/{s}_fastp.json",
        f"{aligned}_Aligned.out.bam",
        f"{aligned}_Aligned.sortedByCoord.out.bam",
        f"{aligned}_Aligned.sortedByCoord.out.bam.bai",
        f"{aligned}_featureCounts.txt",
        f"results/as_calling/work/suppa2/{s}/quant.sf",
        f"results/as_calling/work/suppa2/{s}/iso_tpm.txt",
        f"results/as_calling/work/suppa2/{s}/iso_tpm_formatted.txt",
        f"{aso}/suppa2/{s}_event.psi",
        f"results/as_calling/work/rmats/{s}.txt",
        f"{aso}/rmats/SE.MATS.JC.txt",
        f"results/as_calling/work/majiq/{s}/build.ini",
        f"{aso}/majiq/{s}_Aligned.sortedByCoord.out.majiq",
        f"{aso}/majiq/{s}_Aligned.sortedByCoord.out.sj",
        f"{aso}/majiq/splicegraph.sql",
        f"{aso}/majiq/{s}.psi.tsv",
        f"{aso}/majiq/{s}.psi.voila",
        f"{aso}/majiq/modulized/module1.tsv",
        f"{aso}/majiq/{s}.voila.tsv",
        f"{aso}/spladder/spladder_events.tsv",
    ]


def assert_clean_reference_scratch(root):
    ref = Path(root) / "test/fixtures/reference"
    leftovers = [p.name for p in ref.glob(".oxo-tcasia-*")]
    check(not leftovers, f"reference-builder scratch leftovers: {leftovers}")


def test_engine_default_run_all_34_rules_with_references():
    tmp = tempfile.mkdtemp(prefix="oxo-tcasia-engine-default-")
    try:
        root = prepare_root(tmp)
        write_file(root, "test/fixtures/reference/majiq_license.lic", "LICENSE-STUB\n")
        # Pre-seed stale partial reference state: target dirs without sentinel
        # plus a stale *_strict.ioe file; builders must replace/clear them.
        write_file(root, "test/fixtures/reference/STAR_index/stale.marker", "STALE\n")
        write_file(root, "test/fixtures/reference/salmon_index/stale.marker", "STALE\n")
        write_file(root, "test/fixtures/reference/events_SS_strict.ioe", "STALE\n")
        p = run_engine(root, ["--arg", "run_majiq=true"])
        check(p.returncode == 0, f"engine default stub run failed:\n{p.stdout[-4000:]}")
        check("34 succeeded" in p.stdout, f"expected 34 succeeded in engine summary:\n{p.stdout[-1500:]}")
        calls = stub_calls(root)
        want_counts = Counter({
            ("fastp", ""): 2, ("STAR", "align"): 2, ("STAR", "genomeGenerate"): 1,
            ("samtools", "sort"): 2, ("samtools", "index"): 2,
            ("featureCounts", ""): 2, ("salmon", "quant"): 2, ("salmon", "index"): 1,
            ("multipleFieldSelection.py", ""): 2, ("suppa.py", "psiPerEvent"): 2,
            ("suppa.py", "generateEvents"): 1, ("rmats.py", ""): 2,
            ("majiq", "build"): 2, ("majiq", "psi"): 2,
            ("voila", "modulize"): 2, ("voila", "tsv"): 2, ("spladder", ""): 2,
        })
        check(count_calls(calls) == want_counts,
              f"stub call matrix mismatch:\n got {dict(count_calls(calls))}\nwant {dict(want_counts)}")
        for s in ("sample_01", "sample_02"):
            for rel in expected_default_outputs(s):
                check((root / rel).exists(), f"engine default run missing output: {rel}")

        # Reference builders: engine rendered {config.*} raw paths (no literal
        # engine-added shell quotes captured by the quoted heredoc).
        star_ref = [c for c in calls if c["tool"] == "STAR" and c["sub"] == "genomeGenerate"]
        check(len(star_ref) == 1, f"STAR reference builds: {len(star_ref)}")
        opts = parse_star(star_ref[0]["argv"])
        check(opts.get("--genomeFastaFiles") == ["test/fixtures/reference/genome.fa"],
              f"STAR ref genomeFastaFiles not raw config path: {opts.get('--genomeFastaFiles')}")
        check(opts.get("--sjdbGTFfile") == ["test/fixtures/reference/genes.gtf"],
              f"STAR ref sjdbGTFfile: {opts.get('--sjdbGTFfile')}")
        check(opts.get("--sjdbOverhang") == ["149"],
              f"STAR ref --sjdbOverhang must be read_len-1=149: {opts.get('--sjdbOverhang')}")
        check(opts.get("--genomeSAindexNbases") == ["4"],
              f"STAR ref --genomeSAindexNbases must scale to fixture genome: {opts.get('--genomeSAindexNbases')}")
        check(re.search(r"^test/fixtures/reference/\.oxo-tcasia-star-index\.[^/]+/index$",
                        (opts.get("--genomeDir") or [""])[0]) is not None,
              f"STAR ref genomeDir not clean scratch path: {opts.get('--genomeDir')}")
        sentinel = root / "test/fixtures/reference/STAR_index/genomeParameters.txt"
        check(sentinel.stat().st_size > 0, "STAR reference sentinel missing")
        sentinel_text = sentinel.read_text()
        check("sjdbGTFfile test/fixtures/reference/genes.gtf\n" in sentinel_text,
              f"STAR sentinel contains quoted/literal path: {sentinel_text!r}")
        check("sjdbOverhang 149\n" in sentinel_text,
              f"STAR sentinel missing sjdbOverhang 149: {sentinel_text!r}")
        check("genomeSAindexNbases 4\n" in sentinel_text,
              f"STAR sentinel missing genomeSAindexNbases 4: {sentinel_text!r}")
        check(not (root / "test/fixtures/reference/STAR_index/stale.marker").exists(),
              "stale STAR index marker survived reference rebuild")

        sal_ref = [c for c in calls if c["tool"] == "salmon" and c["sub"] == "index"]
        check(len(sal_ref) == 1, f"salmon reference builds: {len(sal_ref)}")
        argv = sal_ref[0]["argv"]
        check(argv[:4] == ["index", "-t", "test/fixtures/reference/transcripts.fa", "-i"],
              f"salmon ref -t path not raw config path: {argv}")
        check(re.search(r"^test/fixtures/reference/\.oxo-tcasia-salmon-index\.[^/]+/index$",
                        argv[4]) is not None,
              f"salmon ref -i not clean scratch path: {argv[4]}")
        check((root / "test/fixtures/reference/salmon_index/complete_ref_lens.bin").stat().st_size > 0,
              "salmon reference sentinel missing")
        check(not (root / "test/fixtures/reference/salmon_index/stale.marker").exists(),
              "stale salmon index marker survived reference rebuild")

        sup_ref = [c for c in calls if c["tool"] == "suppa.py" and c["sub"] == "generateEvents"]
        check(len(sup_ref) == 1, f"suppa reference builds: {len(sup_ref)}")
        argv = sup_ref[0]["argv"]
        check(argv[argv.index("-i") + 1] == "test/fixtures/reference/genes.gtf",
              f"suppa ref -i path not raw config path: {argv}")
        events = (root / "test/fixtures/reference/events.ioe").read_text().splitlines()
        check(len(events) == 4 and events[0].startswith("seqname"),
              f"suppa reference events output wrong: {events}")
        check(not (root / "test/fixtures/reference/events_SS_strict.ioe").exists(),
              "stale event-type file survived SUPPA reference rebuild")
        assert_clean_reference_scratch(root)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  ok engine run: default fixture 34/34 rules + 3 reference builders via real oxo-flow; reference argv unquoted")


def expected_special_outputs(sp, s):
    ao, al, aso = sp["align_out_dir"], sp["aligned_dir"], sp["as_out_dir"]
    return [
        f"{ao}/clean_fastq/{s}_1.clean.fastq.gz",
        f"{al}/{s}/{s}_Aligned.sortedByCoord.out.bam",
        f"{al}/{s}/{s}_Aligned.sortedByCoord.out.bam.bai",
        f"{al}/{s}/{s}_featureCounts.txt",
        f"{aso}/work/suppa2/{s}/quant.sf",
        f"{aso}/work/suppa2/{s}/iso_tpm_formatted.txt",
        f"{aso}/{s}/suppa2/{s}_event.psi",
        f"{aso}/{s}/rmats/SE.MATS.JC.txt",
        f"{aso}/{s}/majiq/splicegraph.sql",
        f"{aso}/{s}/majiq/{s}.psi.tsv",
        f"{aso}/{s}/majiq/modulized/module1.tsv",
        f"{aso}/{s}/majiq/{s}.voila.tsv",
        f"{aso}/{s}/spladder/spladder_events.tsv",
    ]


def test_engine_adversarial_paths_including_references():
    sp = special_paths()
    s = ENGINE_SAMPLE
    repls = [r for r in special_replacements() if not r[0].startswith("samples = ")]
    repls.append(('samples = ["sample_01", "sample_02"]', f'samples = ["{s}"]'))
    # (config paths above stay adversarial: spaces, single quote, $(), ;, &)
    tmp = tempfile.mkdtemp(prefix="oxo-tcasia-engine-special-")
    try:
        root = prepare_root(tmp, repls)
        write_file(root, f"{sp['reads_dir']}/{s}_1.fastq.gz", b"@r1\nACGT\n+\nIIII\n")
        write_file(root, f"{sp['reads_dir']}/{s}_2.fastq.gz", b"@r1\nACGT\n+\nIIII\n")
        for key, data in (
            ("genome_fasta", ">chr1\nACGTACGT\n"),
            ("transcripts_fasta", ">tx1\nACGTACGT\n"),
            ("ref", "chr1\tsrc\texon\t1\t8\t.\t+\t.\tgene_id \"g1\"; transcript_id \"tx1\";\n"),
            ("gff", "chr1\tsrc\texon\t1\t8\t.\t+\t.\tID=ex1\n"),
            ("majiq_license", "LICENSE-STUB\n"),
        ):
            write_file(root, sp[key], data)
        p = run_engine(root, ["--arg", "run_majiq=true"])
        check(p.returncode == 0, f"engine adversarial run failed:\n{p.stdout[-4000:]}")
        check("17 succeeded" in p.stdout, f"expected 17 succeeded in engine summary:\n{p.stdout[-1500:]}")
        assert_no_pwned(root)
        calls = stub_calls(root)
        check(len(calls) == 17, f"expected 17 stub calls for one-sample full chain, got {len(calls)}")
        for rel in expected_special_outputs(sp, s):
            check((root / rel).exists(), f"engine adversarial run missing output: {rel}")
        check((root / sp["star_index_dir"] / "genomeParameters.txt").stat().st_size > 0,
              "adversarial STAR reference sentinel missing")
        check((root / sp["salmon_index"] / "complete_ref_lens.bin").stat().st_size > 0,
              "adversarial salmon reference sentinel missing")
        events = (root / sp["suppa2_events"]).read_text().splitlines()
        check(len(events) == 4, f"adversarial suppa events output wrong: {events}")

        star_ref = [c for c in calls if c["tool"] == "STAR" and c["sub"] == "genomeGenerate"][0]
        opts = parse_star(star_ref["argv"])
        check(opts.get("--genomeFastaFiles") == [sp["genome_fasta"]],
              f"adversarial STAR ref source double-quoted/wrong: {opts.get('--genomeFastaFiles')!r} != {sp['genome_fasta']!r}")
        check(opts.get("--sjdbGTFfile") == [sp["ref"]],
              f"adversarial STAR ref GTF double-quoted/wrong: {opts.get('--sjdbGTFfile')!r}")
        check(opts.get("--genomeDir", [""])[0].startswith(str(Path(sp["star_index_dir"]).parent) + "/.oxo-tcasia-star-index."),
              f"adversarial STAR scratch outside target parent: {opts.get('--genomeDir')}")
        sal_ref = [c for c in calls if c["tool"] == "salmon" and c["sub"] == "index"][0]["argv"]
        check(sal_ref[2] == sp["transcripts_fasta"],
              f"adversarial salmon ref -t wrong: {sal_ref[2]!r} != {sp['transcripts_fasta']!r}")
        sup_ref = [c for c in calls if c["tool"] == "suppa.py" and c["sub"] == "generateEvents"][0]["argv"]
        check(sup_ref[sup_ref.index("-i") + 1] == sp["ref"],
              f"adversarial suppa ref -i wrong: {sup_ref[sup_ref.index('-i') + 1]!r}")
        check(sup_ref[sup_ref.index("-o") + 1] == sp["suppa2_events_prefix"],
              f"adversarial suppa ref -o wrong: {sup_ref[sup_ref.index('-o') + 1]!r}")
        # scratch siblings live in the target parent (special base dir)
        base = root / "spec dir;$(touch PWNED_DIR)'q (x)&y"
        leftovers = [x.name for x in base.glob(".oxo-tcasia-*")]
        check(not leftovers, f"adversarial reference scratch leftovers: {leftovers}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  ok engine run: adversarial config paths incl spaces/single-quote/$()/;/& through references and all 17 rules")


def test_engine_reference_fail_closed():
    cases = [
        ("STAR missing sentinel", {"STUB_SKIP_OUTPUT_TOOL": "STAR:genomeGenerate"},
         "test/fixtures/reference/STAR_index/genomeParameters.txt", "failed to build reference 'star_index_dir'"),
        ("salmon missing sentinel", {"STUB_SKIP_OUTPUT_TOOL": "salmon:index"},
         "test/fixtures/reference/salmon_index/complete_ref_lens.bin", "failed to build reference 'salmon_index'"),
        ("SUPPA zero event files", {"STUB_SUPPA_NO_EVENTS": "1"},
         "test/fixtures/reference/events.ioe", "failed to build reference 'suppa2_events'"),
    ]
    for name, defaults, output_rel, needle in cases:
        tmp = tempfile.mkdtemp(prefix="oxo-tcasia-engine-failref-")
        try:
            root = prepare_root(tmp)
            p = run_engine(root, defaults=defaults)
            check(p.returncode != 0, f"{name}: engine run should fail closed")
            check(needle in p.stdout, f"{name}: missing expected error {needle!r}:\n{p.stdout[-1200:]}")
            check(not (root / output_rel).exists(), f"{name}: failed reference published output {output_rel}")
            assert_clean_reference_scratch(root)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("  ok engine run: 3 reference failure injections fail closed and leave no scratch/output")


def test_engine_star_index_read_len_override():
    tmp = tempfile.mkdtemp(prefix="oxo-tcasia-engine-star75-")
    try:
        root = prepare_root(tmp)
        for mate in ("1", "2"):
            write_file(root, f"results/alignment/clean_fastq/sample_01_{mate}.clean.fastq.gz", b"clean\n")
        p = run_engine(root, ["--samples", "first:1", "--arg", "read_len=75",
                              "--target", "alignment::star_align_cohort_sample_01"])
        check(p.returncode == 0, f"read_len=75 STAR reference run failed:\n{p.stdout[-2500:]}")
        calls = stub_calls(root)
        star_ref = [c for c in calls if c["tool"] == "STAR" and c["sub"] == "genomeGenerate"]
        check(len(star_ref) == 1, f"expected one STAR genomeGenerate call: {calls}")
        opts = parse_star(star_ref[0]["argv"])
        check(opts.get("--sjdbOverhang") == ["74"],
              f"read_len=75 must build STAR index with sjdbOverhang 74: {opts.get('--sjdbOverhang')}")
        check(opts.get("--genomeSAindexNbases") == ["4"],
              f"fixture STAR index genomeSAindexNbases: {opts.get('--genomeSAindexNbases')}")
        sentinel = (root / "test/fixtures/reference/STAR_index/genomeParameters.txt").read_text()
        check("sjdbOverhang 74\n" in sentinel,
              f"STAR genomeParameters.txt missing read-length overhang: {sentinel!r}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  ok engine run: fixture read_len=75 builds STAR index with --sjdbOverhang 74 + scaled genomeSAindexNbases")


def test_engine_star_index_invalid_read_len():
    cases = [
        ("read_len=075", "leading zeros"),
        ("read_len=010", "leading zeros"),
        ("read_len=08", "leading zeros"),
        ("read_len=0", "must be >= 2"),
        ("read_len=-1", "invalid read_len"),
        ("read_len=abc", "invalid read_len"),
        ("read_len=1", "must be >= 2"),
    ]
    for arg, needle in cases:
        tmp = tempfile.mkdtemp(prefix="oxo-tcasia-engine-starbad-")
        try:
            root = prepare_root(tmp)
            p = run_engine(root, ["--samples", "first:1", "--arg", arg,
                                  "--target", "alignment::star_align_cohort_sample_01"])
            check(p.returncode != 0, f"{arg}: invalid read_len was accepted")
            check("read_len" in p.stdout and needle in p.stdout,
                  f"{arg}: failure lacks {needle!r}:\n{p.stdout[-1200:]}")
            calls = stub_calls(root)
            check(not [c for c in calls if c["tool"] == "STAR" and c["sub"] == "genomeGenerate"],
                  f"{arg}: STAR genomeGenerate ran despite invalid read_len: {calls}")
            check(not (root / "test/fixtures/reference/STAR_index/genomeParameters.txt").exists(),
                  f"{arg}: STAR index sentinel published despite invalid read_len")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("  ok engine run: zero-padded/non-canonical/invalid read_len fails closed before STAR genomeGenerate")


def main():
    test_engine_default_run_all_34_rules_with_references()
    test_engine_star_index_read_len_override()
    test_engine_star_index_invalid_read_len()
    test_engine_adversarial_paths_including_references()
    test_engine_reference_fail_closed()
    print("PASS engine-level run tests (oxo-flow v0.36.1: 34/34 default, STAR index params, adversarial references, fail-closed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
