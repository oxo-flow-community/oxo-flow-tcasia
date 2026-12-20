#!/usr/bin/env python3
"""Special-character quoting/injection tests and reference-builder execution."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import REPO, assert_clean_tmp, check, render_shells, run_shell, shell_for, write_file
from boundary_alignment import parse_star
from boundary_support import SAMPLE, calls_for, variant_workspace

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
        ann = sl[sl.index("--annotation") + 1]
        check(ann != sp["ref"], f"spladder annotation used shared reference path: {sl}")
        check(ann.startswith(str(root / "tmp") + "/oxo-tcasia-spladder.")
              and ann.endswith("/annotation/" + Path(sp["ref"]).name),
              f"spladder annotation is not a scratch copy: {sl}")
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


def test_rendered_shell_syntax():
    shells = render_shells("main.oxoflow", cwd=REPO)
    for name, sh in shells.items():
        p = subprocess.run(["bash", "-n"], input=sh, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check(p.returncode == 0, f"rendered shell syntax error in {name}: {p.stderr}")
    print(f"  ok bash -n syntax check ({len(shells)} rendered rule shells; reference builders executed by engine_run_test.py)")


def main():
    test_rendered_shell_syntax()
    test_all_rules_special_paths()
    test_rmats_extra_and_read_len()
    print("PASS special-path quoting/injection boundary tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
