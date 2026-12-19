#!/usr/bin/env python3
"""Special-character quoting/injection tests and reference-builder execution."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import (
    REPO, assert_clean_tmp, check, render_reference_builds, render_shells,
    run_shell, shell_for, write_file,
)
from boundary_alignment import parse_star
from boundary_support import (
    SAMPLE, calls_for, default_shells, mark_stale, variant_workspace, workspace,
)

SPECIAL_SAMPLE = "sam ple;$(touch PWNED_SAMPLE)'q (x)&y"
SPECIAL_FILES = [
    "align_out_dir", "aligned_dir", "reads_dir", "star_index_dir", "genome_fasta",
    "ref", "gff", "majiq_license", "suppa2_events", "suppa2_events_prefix",
    "transcripts_fasta", "salmon_index", "as_out_dir",
]
DEFAULT_VALUES = {
    "align_out_dir": "results/alignment",
    "aligned_dir": "results/alignment/aligned",
    "reads_dir": "test/fixtures/raw",
    "star_index_dir": "test/fixtures/reference/STAR_index",
    "genome_fasta": "test/fixtures/reference/genome.fa",
    "ref": "test/fixtures/reference/genes.gtf",
    "gff": "test/fixtures/reference/genes.gff3",
    "majiq_license": "test/fixtures/reference/majiq_license.lic",
    "suppa2_events": "test/fixtures/reference/events.ioe",
    "suppa2_events_prefix": "test/fixtures/reference/events",
    "transcripts_fasta": "test/fixtures/reference/transcripts.fa",
    "salmon_index": "test/fixtures/reference/salmon_index",
    "as_out_dir": "results/as_calling",
}


def special_paths():
    base = "spec dir;$(touch PWNED_DIR)'q (x)&y"
    return {
        "align_out_dir": f"{base}/align;$(touch PWNED_ALIGN)'q",
        "aligned_dir": f"{base}/aligned;$(touch PWNED_ALIGNED)'q",
        "reads_dir": f"{base}/reads;$(touch PWNED_READS)'q",
        "star_index_dir": f"{base}/star;$(touch PWNED_STAR)'q",
        "genome_fasta": f"{base}/genome;$(touch PWNED_GENOME)'q.fa",
        "ref": f"{base}/ref;$(touch PWNED_REF)'q.gtf",
        "gff": f"{base}/gff;$(touch PWNED_GFF)'q.gff3",
        "majiq_license": f"{base}/lic;$(touch PWNED_LIC)'q.lic",
        "suppa2_events": f"{base}/events;$(touch PWNED_EVENTS)'q.ioe",
        "suppa2_events_prefix": f"{base}/evprefix;$(touch PWNED_PREFIX)'q",
        "transcripts_fasta": f"{base}/tx;$(touch PWNED_TX)'q.fa",
        "salmon_index": f"{base}/salmon;$(touch PWNED_SALMON)'q",
        "as_out_dir": f"{base}/as;$(touch PWNED_AS)'q",
    }


def special_replacements():
    sp = special_paths()
    repls = []
    for key in SPECIAL_FILES:
        repls.append((f'{key} = "{DEFAULT_VALUES[key]}"', f'{key} = "{sp[key]}"'))
    repls.append(('samples = ["sample_01", "sample_02"]', f'samples = ["{SPECIAL_SAMPLE}"]'))
    return repls


def assert_no_pwned(root):
    bad = [str(p) for p in Path(root).rglob("PWNED*")]
    check(not bad, f"shell injection created marker files: {bad}")


def test_all_rules_special_paths():
    sp = special_paths()
    s = SPECIAL_SAMPLE
    with variant_workspace(special_replacements()) as (root, shells):
        # Inputs at the adversarial paths.
        write_file(root, f"{sp['reads_dir']}/{s}_1.fastq.gz", b"@r1\nACGT\n+\nIIII\n")
        write_file(root, f"{sp['reads_dir']}/{s}_2.fastq.gz", b"@r1\nACGT\n+\nIIII\n")
        (root / sp["star_index_dir"]).mkdir(parents=True, exist_ok=True)
        (root / sp["salmon_index"]).mkdir(parents=True, exist_ok=True)
        for key in ("genome_fasta", "ref", "gff", "transcripts_fasta", "majiq_license"):
            write_file(root, sp[key], "fixture\n")
        write_file(root, sp["suppa2_events"], "seqname\tgene_id\nchr1\tSE1\n")
        (root / sp["as_out_dir"]).mkdir(parents=True, exist_ok=True)

        order = [
            "fastp_qc", "star_align", "sort_bam", "index_bam", "featurecounts",
            "salmon_quant", "select_suppa_fields", "format_suppa_fields", "suppa_run",
            "rmats_create_input", "rmats_run", "majiq_create_ini", "majiq_build",
            "majiq_psi", "voila_modulize", "voila_tsv", "spladder_run",
        ]
        for rule in order:
            p = run_shell(shell_for(shells, rule), root)
            check(p.returncode == 0, f"special-path {rule} failed: {p.stderr[-900:]}")
            assert_no_pwned(root)
            assert_clean_tmp(root)

        # Exact adversarial output locations exist.
        ao, al, aso = sp["align_out_dir"], sp["aligned_dir"], sp["as_out_dir"]
        must = [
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
        for rel in must:
            check((root / rel).exists(), f"special path output missing: {rel}")
        check((root / f"{aso}/work/rmats/{s}.tmp").is_dir(), "special path rmats tmp dir missing")

        # Representative exact argv checks for every tool (no splitting).
        fp = calls_for(root, "fastp")[0]["argv"]
        check(fp[fp.index("-i") + 1] == f"{sp['reads_dir']}/{s}_1.fastq.gz", f"fastp -i path: {fp}")
        check(fp[fp.index("-o") + 1] == f"{ao}/clean_fastq/{s}_1.clean.fastq.gz", f"fastp -o path: {fp}")
        st = parse_star(calls_for(root, "STAR")[0]["argv"])
        check(st["--readFilesIn"] == [f"{ao}/clean_fastq/{s}_1.clean.fastq.gz",
                                      f"{ao}/clean_fastq/{s}_2.clean.fastq.gz"], f"STAR reads: {st['--readFilesIn']}")
        check(st["--genomeDir"] == [sp["star_index_dir"]], f"STAR genomeDir: {st['--genomeDir']}")
        sm = calls_for(root, "samtools")
        sm_sort = [c for c in sm if c["sub"] == "sort"][0]["argv"]
        check(sm_sort[-2] == f"{al}/{s}/{s}_Aligned.sortedByCoord.out.bam", f"sort -o: {sm_sort}")
        check(sm_sort[-1] == f"{al}/{s}/{s}_Aligned.out.bam", f"sort input: {sm_sort}")
        sm_idx = [c for c in sm if c["sub"] == "index"][0]["argv"]
        check(sm_idx[-2] == sm_sort[-2] and sm_idx[-1] == sm_sort[-2] + ".bai", f"index paths: {sm_idx}")
        fc = calls_for(root, "featureCounts")[0]["argv"]
        check(fc[fc.index("-a") + 1] == sp["ref"], f"featureCounts -a: {fc}")
        check(fc[-1] == sm_sort[-2], f"featureCounts input: {fc}")
        sq = calls_for(root, "salmon")[0]["argv"]
        check(sq[sq.index("-i") + 1] == sp["salmon_index"], f"salmon index: {sq}")
        check(sq[sq.index("-1") + 1] == f"{sp['reads_dir']}/{s}_1.fastq.gz", f"salmon -1: {sq}")
        mfs = calls_for(root, "multipleFieldSelection.py")[0]["argv"]
        check(mfs[mfs.index("-i") + 1] == f"{aso}/work/suppa2/{s}/quant.sf", f"MFS -i: {mfs}")
        sp_c = calls_for(root, "suppa.py")[0]["argv"]
        check(sp_c[sp_c.index("-e") + 1] == f"{aso}/work/suppa2/{s}/iso_tpm_formatted.txt", f"suppa -e: {sp_c}")
        rm = calls_for(root, "rmats.py")[0]["argv"]
        check(rm[rm.index("--b1") + 1] == f"{aso}/work/rmats/{s}.txt", f"rmats --b1: {rm}")
        check(rm[rm.index("--gtf") + 1] == sp["ref"], f"rmats --gtf: {rm}")
        mq = calls_for(root, "majiq")
        mb = [c["argv"] for c in mq if c["sub"] == "build"][0]
        check(mb[mb.index("--license") + 1] == sp["majiq_license"], f"majiq license: {mb}")
        check(mb[mb.index("build") + 1] == sp["gff"], f"majiq gff: {mb}")
        mp = [c["argv"] for c in mq if c["sub"] == "psi"][0]
        check(mp[mp.index("-n") + 1] == s, f"majiq -n sample: {mp}")
        vo = calls_for(root, "voila")
        vm = [c["argv"] for c in vo if c["sub"] == "modulize"][0]
        check(vm[vm.index("-d") + 1] == f"{aso}/{s}/majiq/modulized", f"voila -d: {vm}")
        vt = [c["argv"] for c in vo if c["sub"] == "tsv"][0]
        check(vt[vt.index("-f") + 1] == f"{aso}/{s}/majiq/{s}.voila.tsv", f"voila -f: {vt}")
        sl = calls_for(root, "spladder")[0]["argv"]
        check(sl[sl.index("--bams") + 1] == sm_sort[-2], f"spladder --bams: {sl}")
        check(sl[sl.index("--annotation") + 1] == sp["ref"], f"spladder annotation: {sl}")
        print("  ok all 17 rule shells executed with spaces/$()/quotes/;/& paths; no injection, exact argv")
        print("  ok special sample id (spaces + shell metacharacters) propagated through full chain")


def test_rmats_extra_and_read_len():
    with variant_workspace([('read_len = 150', 'read_len = 75'),
                            ('rmats_extra = ""', 'rmats_extra = "--extra-one two"')]) as (root, shells):
        p = run_shell(shell_for(shells, "rmats_run", SAMPLE), root)
        check(p.returncode == 0, f"rmats extras failed: {p.stderr[-600:]}")
        argv = calls_for(root, "rmats.py")[0]["argv"]
        check(argv[argv.index("--readLength") + 1] == "75", f"read_len=75 not used: {argv}")
        check(argv[-2:] == ["--extra-one", "two"], f"rmats_extra not split into tokens: {argv}")
        p = run_shell(shell_for(shells, "majiq_create_ini", SAMPLE), root)
        check(p.returncode == 0, f"majiq read_len variant failed: {p.stderr[-600:]}")
        check("readlen=75\n" in (root / f"results/as_calling/work/majiq/{SAMPLE}/build.ini").read_text(),
              "majiq build.ini did not use read_len=75")
    malicious = "--evil $(touch PWNED_EXTRA)'q; x"
    with variant_workspace([('rmats_extra = ""', f'rmats_extra = "{malicious}"')]) as (root, shells):
        p = run_shell(shell_for(shells, "rmats_run", SAMPLE), root)
        check(p.returncode == 0, f"malicious rmats_extra failed: {p.stderr[-600:]}")
        assert_no_pwned(root)
        argv = calls_for(root, "rmats.py")[0]["argv"]
        check(any("$(touch" in a for a in argv), f"rmats_extra tokens not passed literally: {argv}")
    print("  ok rmats_extra token splitting + read_len=75 propagation; no eval injection")


def run_ref(root, name, source_root=REPO):
    refs = render_reference_builds(source_root)
    out_rel, shell = refs[name]
    p = run_shell(shell, root)
    return p, root / out_rel, shell


def test_reference_builds():
    import shutil
    with workspace() as root:
        # star_index_dir: stale partial dir replaced atomically, sentinel validated.
        star = root / "test/fixtures/reference/STAR_index"
        star.mkdir(exist_ok=True)
        (star / "stale.marker").write_text("STALE\n")
        p, out, _ = run_ref(root, "star_index_dir")
        check(p.returncode == 0, f"star_index ref build failed: {p.stderr[-700:]}")
        check(out.stat().st_size > 0 and "sjdbGTFfile" in out.read_text(), "STAR sentinel missing content")
        check(not (star / "stale.marker").exists(), "stale STAR index marker survived")
        check(not list((root / "test/fixtures/reference").glob(".oxo-tcasia-star-index.*")),
              "STAR reference scratch leftover")
        assert_clean_tmp(root)

        # salmon_index: stale partial dir replaced atomically.
        sal = root / "test/fixtures/reference/salmon_index"
        (sal / "stale.marker").parent.mkdir(parents=True, exist_ok=True)
        (sal / "stale.marker").write_text("STALE\n")
        p, out, _ = run_ref(root, "salmon_index")
        check(p.returncode == 0, f"salmon_index ref build failed: {p.stderr[-700:]}")
        check(out.stat().st_size > 0, "salmon sentinel empty")
        check(not (sal / "stale.marker").exists(), "stale salmon index marker survived")
        check(not list((root / "test/fixtures/reference").glob(".oxo-tcasia-salmon-index.*")),
              "salmon reference scratch leftover")
        assert_clean_tmp(root)

        # suppa2_events: stale events + stale event-type file cleared; header deduped.
        write_file(root, "test/fixtures/reference/events.ioe", "OLD\n")
        write_file(root, "test/fixtures/reference/events_SS_strict.ioe", "STALE\n")
        p, out, _ = run_ref(root, "suppa2_events")
        check(p.returncode == 0, f"suppa2_events ref build failed: {p.stderr[-700:]}")
        lines = out.read_text().splitlines()
        check(len(lines) == 4, f"expected header + 3 event rows, got {lines}")
        check(lines[0].startswith("seqname") and lines.count(lines[0]) == 1, f"header not deduped: {lines}")
        check(any("SE1" in l for l in lines) and any("SE2" in l for l in lines) and any("MX1" in l for l in lines),
              f"events missing rows: {lines}")
        check(not (root / "test/fixtures/reference/events_SS_strict.ioe").exists(),
              "stale event-type file survived")
        check(not list((root / "test/fixtures/reference").glob(".oxo-tcasia-suppa2-events.*")),
              "suppa reference scratch leftover")
        assert_clean_tmp(root)

        # Failure injection: exit 0 without sentinel fails closed.
        refs = render_reference_builds(REPO)
        shutil.rmtree(root / "test/fixtures/reference/STAR_index", ignore_errors=True)
        p = run_shell(refs["star_index_dir"][1], root, {"STUB_SKIP_OUTPUT_TOOL": "STAR:genomeGenerate"})
        check(p.returncode != 0, "star_index ref build accepted missing sentinel")
        check(not (root / refs["star_index_dir"][0]).exists(), "star_index ref build published without sentinel")
        shutil.rmtree(root / "test/fixtures/reference/salmon_index", ignore_errors=True)
        p = run_shell(refs["salmon_index"][1], root, {"STUB_SKIP_OUTPUT_TOOL": "salmon:index"})
        check(p.returncode != 0, "salmon_index ref build accepted missing sentinel")
        (root / "test/fixtures/reference/events.ioe").unlink()
        p = run_shell(refs["suppa2_events"][1], root, {"STUB_SUPPA_NO_EVENTS": "1"})
        check(p.returncode != 0, "suppa2_events accepted zero event files")
        check("produced no" in p.stderr, f"suppa zero-event error unclear: {p.stderr[-400:]}")
        check(not list((root / "test/fixtures/reference").glob(".oxo-tcasia-*")),
              "reference scratch leftover after failure")
    print("  ok reference builders: stale replace, header dedupe (4 lines), sentinel/no-events fail-closed")


def test_reference_builds_special_paths():
    sp = special_paths()
    with variant_workspace(special_replacements()) as (root, _):
        (root / sp["star_index_dir"]).parent.mkdir(parents=True, exist_ok=True)
        (root / sp["salmon_index"]).parent.mkdir(parents=True, exist_ok=True)
        for key in ("genome_fasta", "ref", "transcripts_fasta"):
            write_file(root, sp[key], ">tx\nACGT\n")
        refs = render_reference_builds(root)
        for name in ("star_index_dir", "salmon_index", "suppa2_events"):
            p = run_shell(refs[name][1], root)
            check(p.returncode == 0, f"special-path ref {name} failed: {p.stderr[-800:]}")
            check((root / refs[name][0]).stat().st_size > 0, f"special ref output missing: {refs[name][0]}")
            assert_no_pwned(root)
        # output paths themselves contain the adversarial components
        check("$(touch PWNED_STAR)" in refs["star_index_dir"][0], "STAR special output path not templated")
        check("$(touch PWNED_EVENTS)" in refs["suppa2_events"][0], "SUPPA special output path not templated")
    print("  ok reference builders execute safely with adversarial paths (no injection)")


def test_rendered_shell_syntax():
    shells = render_shells("main.oxoflow", cwd=REPO)
    for name, sh in shells.items():
        p = subprocess.run(["bash", "-n"], input=sh, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check(p.returncode == 0, f"rendered shell syntax error in {name}: {p.stderr}")
    for name, (_, sh) in render_reference_builds(REPO).items():
        p = subprocess.run(["bash", "-n"], input=sh, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check(p.returncode == 0, f"reference build syntax error in {name}: {p.stderr}")
    print(f"  ok bash -n syntax check ({len(shells)} rendered rule shells + 3 reference builders)")


def main():
    test_rendered_shell_syntax()
    test_all_rules_special_paths()
    test_rmats_extra_and_read_len()
    test_reference_builds()
    test_reference_builds_special_paths()
    print("PASS special-path quoting/injection + reference-builder boundary tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
