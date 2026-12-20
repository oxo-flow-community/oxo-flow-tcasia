#!/usr/bin/env python3
"""Executed deterministic boundary-stub tests for TCASIA alignment rules."""
import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import TestFailure, assert_clean_tmp, check, run_shell
from boundary_support import (
    ALIGNED, ALIGN_OUT, RAW, REF, SAMPLE, calls_for, fail_and_skip,
    mark_stale, run_rule, workspace,
)
import boundary_support as sup


def parse_star(argv):
    opts = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            vals = []
            i += 1
            while i < len(argv) and not argv[i].startswith("--"):
                vals.append(argv[i])
                i += 1
            opts[a] = vals
        else:
            i += 1
    return opts


def parse_dash(argv, value_flags):
    opts = {}
    pos = []
    i = 0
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


def test_fastp_qc():
    out1 = f"{ALIGN_OUT}/clean_fastq/{SAMPLE}_1.clean.fastq.gz"
    out2 = f"{ALIGN_OUT}/clean_fastq/{SAMPLE}_2.clean.fastq.gz"
    html = f"{ALIGN_OUT}/qc/{SAMPLE}_fastp.html"
    js = f"{ALIGN_OUT}/qc/{SAMPLE}_fastp.json"
    stale_rels = [out1, out2, html, js]
    expected = [
        "-i", f"{RAW}/{SAMPLE}_1.fastq.gz",
        "-I", f"{RAW}/{SAMPLE}_2.fastq.gz",
        "-o", out1, "-O", out2,
        "--html", html, "--json", js,
        "--length_required", "36",
        "--qualified_quality_phred", "20",
        "--unqualified_percent_limit", "40",
        "--n_base_limit", "5",
        "--thread", "8", "--detect_adapter_for_pe",
    ]
    with workspace() as root:
        stale = mark_stale(root, stale_rels, b"STALE\n")
        p = run_rule(root, "fastp_qc", sup.absent_env(stale))
        check(p.returncode == 0, f"fastp_qc failed: {p.stderr[-800:]}")
        calls = calls_for(root, "fastp")
        check(len(calls) == 1, f"fastp stub calls: {calls}")
        check(calls[0]["argv"] == expected, f"fastp argv mismatch:\n got {calls[0]['argv']}\nwant {expected}")
        for rel in (out1, out2):
            data = gzip.open(root / rel, "rb").read()
            check(b"@read1" in data and b"STALE" not in data, f"fastp output not regenerated: {rel}")
        for rel in (html, js):
            check((root / rel).stat().st_size > 0, f"missing fastp output {rel}")
        check((root / f"{ALIGN_OUT}/logs/fastp/{SAMPLE}.log").exists(), "fastp log missing")
        assert_clean_tmp(root)
        fail_and_skip("fastp_qc", root, "fastp", stale_rels)


def test_star_align():
    in1 = f"{ALIGN_OUT}/clean_fastq/{SAMPLE}_1.clean.fastq.gz"
    in2 = f"{ALIGN_OUT}/clean_fastq/{SAMPLE}_2.clean.fastq.gz"
    bam = f"{ALIGNED}/{SAMPLE}/{SAMPLE}_Aligned.out.bam"
    prefix = f"{ALIGNED}/{SAMPLE}/{SAMPLE}_"
    stale_rels = [bam, f"{prefix}Log.final.out", f"{prefix}ReadsPerGene.out.tab", f"{prefix}SJ.out.tab"]
    with workspace() as root:
        stale = mark_stale(root, stale_rels, b"STALE\n")
        p = run_rule(root, "star_align", sup.absent_env(stale))
        check(p.returncode == 0, f"star_align failed: {p.stderr[-800:]}")
        calls = calls_for(root, "STAR")
        check(len(calls) == 1 and calls[0]["sub"] == "align", f"STAR calls: {calls}")
        opts = parse_star(calls[0]["argv"])
        check(opts.get("--readFilesIn") == [in1, in2], f"STAR reads: {opts.get('--readFilesIn')}")
        check(opts.get("--genomeDir") == [f"{REF}/STAR_index"], f"STAR genomeDir: {opts.get('--genomeDir')}")
        check(opts.get("--outFileNamePrefix") == [prefix], f"STAR prefix: {opts.get('--outFileNamePrefix')}")
        check(opts.get("--outFilterMismatchNmax") == ["15"], "STAR mismatch filter not wired")
        check(opts.get("--runThreadN") == ["10"], "STAR threads not 10")
        check(opts.get("--twopassMode") == ["Basic"], "STAR twopass not Basic")
        check(opts.get("--quantMode") == ["GeneCounts"], "STAR quantMode not GeneCounts")
        check(opts.get("--outSAMtype") == ["BAM", "Unsorted"], "STAR outSAMtype changed")
        ram = (opts.get("--limitBAMsortRAM") or [""])[0]
        check(ram.isdigit() and int(ram) > 0, f"STAR limitBAMsortRAM invalid: {ram!r}")
        tmpdir = (opts.get("--outTmpDir") or [""])[0]
        check(str(Path(tmpdir).resolve()).startswith(str((root / "tmp").resolve())), f"STAR outTmpDir not in scratch: {tmpdir}")
        check((root / bam).read_bytes().startswith(b"BAMSTUB:"), "STAR BAM output not regenerated")
        check(b"STALE" not in (root / f"{prefix}Log.final.out").read_bytes(), "stale STAR log survived")
        assert_clean_tmp(root)
        fail_and_skip("star_align", root, "STAR:align", stale_rels)

    # Explicit star_limit_bam_sort_ram pins the exact byte limit.
    from audit_testlib import (
        make_variant, mutate_text, render_shells, shell_for as sf,
        make_workdir, write_file,
    )
    import shutil, tempfile, boundary_stubs
    tmp = tempfile.mkdtemp(prefix="oxo-tcasia-star-ram-")
    try:
        vroot = make_variant(tmp, [("star_limit_bam_sort_ram = 0", "star_limit_bam_sort_ram = 1234567")])
        shells = render_shells("main.oxoflow", cwd=vroot)
        (vroot / REF / "STAR_index").mkdir(parents=True, exist_ok=True)
        write_file(vroot, in1, b"clean\n")
        write_file(vroot, in2, b"clean\n")
        make_workdir(vroot)
        boundary_stubs.install_all_stubs(vroot / "stubs")
        p = run_shell(sf(shells, "star_align", SAMPLE), vroot)
        check(p.returncode == 0, f"star limit variant failed: {p.stderr[-500:]}")
        opts = parse_star(calls_for(vroot, "STAR")[0]["argv"])
        check(opts.get("--limitBAMsortRAM") == ["1234567"], f"explicit limit not honored: {opts.get('--limitBAMsortRAM')}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Resource contract: the declared STAR memory feeds the auto BAM-sort limit.
    tmp = tempfile.mkdtemp(prefix="oxo-tcasia-star-mem-")
    try:
        vroot = make_variant(tmp, [])
        mutate_text(vroot / "modules/alignment.oxoflow",
                    'threads = 10\nmemory = "40G"', 'threads = 10\nmemory = "2048M"')
        shells = render_shells("main.oxoflow", cwd=vroot)
        (vroot / REF / "STAR_index").mkdir(parents=True, exist_ok=True)
        write_file(vroot, in1, b"clean\n")
        write_file(vroot, in2, b"clean\n")
        make_workdir(vroot)
        boundary_stubs.install_all_stubs(vroot / "stubs")
        p = run_shell(sf(shells, "star_align", SAMPLE), vroot)
        check(p.returncode == 0, f"star memory resource variant failed: {p.stderr[-500:]}")
        opts = parse_star(calls_for(vroot, "STAR")[0]["argv"])
        check(opts.get("--limitBAMsortRAM") == ["2048000000"],
              f"declared STAR memory did not feed auto limitBAMsortRAM: {opts.get('--limitBAMsortRAM')}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Numeric-config sweep: zero-padded star_limit_bam_sort_ram must fail closed
    # instead of reaching bash arithmetic as octal.
    for bad in ("075", "08"):
        tmp = tempfile.mkdtemp(prefix="oxo-tcasia-star-ram-octal-")
        try:
            vroot = make_variant(tmp, [("star_limit_bam_sort_ram = 0",
                                        f'star_limit_bam_sort_ram = "{bad}"')])
            shells = render_shells("main.oxoflow", cwd=vroot)
            (vroot / REF / "STAR_index").mkdir(parents=True, exist_ok=True)
            write_file(vroot, in1, b"clean\n")
            write_file(vroot, in2, b"clean\n")
            make_workdir(vroot)
            boundary_stubs.install_all_stubs(vroot / "stubs")
            p = run_shell(sf(shells, "star_align", SAMPLE), vroot)
            check(p.returncode != 0,
                  f"zero-padded star_limit_bam_sort_ram={bad} was accepted")
            check("star_limit_bam_sort_ram" in p.stderr,
                  f"star_limit leading-zero failure lacks diagnostic for {bad}: {p.stderr[-400:]}")
            check(not calls_for(vroot, "STAR"), f"STAR ran despite star_limit={bad}: {calls_for(vroot, 'STAR')}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def test_sort_bam():
    in_bam = f"{ALIGNED}/{SAMPLE}/{SAMPLE}_Aligned.out.bam"
    out_bam = f"{ALIGNED}/{SAMPLE}/{SAMPLE}_Aligned.sortedByCoord.out.bam"
    with workspace() as root:
        stale = mark_stale(root, [out_bam], b"STALE\n")
        p = run_rule(root, "sort_bam", sup.absent_env(stale))
        check(p.returncode == 0, f"sort_bam failed: {p.stderr[-800:]}")
        calls = calls_for(root, "samtools")
        check(len(calls) == 1 and calls[0]["sub"] == "sort", f"samtools calls: {calls}")
        opts, pos = parse_dash(calls[0]["argv"][1:], {"-@", "-m", "-T", "-o"})
        check(pos == [in_bam] and opts.get("-o") == out_bam, f"samtools sort args: {calls[0]['argv']}")
        check(opts.get("-m") == "512M", f"samtools sort memory cap missing: {opts}")
        threads = opts.get("-@") or ""
        check(threads.isdigit() and int(threads) >= 1, f"samtools sort -@ invalid: {threads!r}")
        tprefix = opts.get("-T") or ""
        check(str(Path(tprefix).resolve()).startswith(str((root / "tmp").resolve())), f"samtools sort -T not isolated scratch: {tprefix}")
        check((root / out_bam).read_bytes().startswith(b"SORTED:"), "sorted BAM not regenerated")
        assert_clean_tmp(root)
        fail_and_skip("sort_bam", root, "samtools:sort", [out_bam])


def test_index_bam():
    in_bam = f"{ALIGNED}/{SAMPLE}/{SAMPLE}_Aligned.sortedByCoord.out.bam"
    out_bai = f"{in_bam}.bai"
    with workspace() as root:
        stale = mark_stale(root, [out_bai], b"STALE\n")
        p = run_rule(root, "index_bam", sup.absent_env(stale))
        check(p.returncode == 0, f"index_bam failed: {p.stderr[-800:]}")
        calls = calls_for(root, "samtools")
        check(len(calls) == 1 and calls[0]["sub"] == "index", f"samtools calls: {calls}")
        check(calls[0]["argv"] == ["index", "-@", "2", in_bam, out_bai],
              f"samtools index argv mismatch: {calls[0]['argv']}")
        check((root / out_bai).read_bytes().startswith(b"BAI:"), "BAI output not regenerated")
        assert_clean_tmp(root)
        fail_and_skip("index_bam", root, "samtools:index", [out_bai])


def test_featurecounts():
    in_bam = f"{ALIGNED}/{SAMPLE}/{SAMPLE}_Aligned.sortedByCoord.out.bam"
    out_counts = f"{ALIGNED}/{SAMPLE}/{SAMPLE}_featureCounts.txt"
    with workspace() as root:
        stale = mark_stale(root, [out_counts, out_counts + ".summary"], b"STALE\n")
        p = run_rule(root, "featurecounts", sup.absent_env(stale))
        check(p.returncode == 0, f"featurecounts failed: {p.stderr[-800:]}")
        calls = calls_for(root, "featureCounts")
        check(len(calls) == 1, f"featureCounts calls: {calls}")
        opts, pos = parse_dash(calls[0]["argv"], {"-T", "-t", "-g", "-s", "-a", "-o"})
        check(opts.get("-T") == "8", f"featureCounts -T: {opts.get('-T')}")
        check(opts.get("-p") is True, "featureCounts -p missing")
        check(opts.get("-t") == "exon" and opts.get("-g") == "gene_id", f"featureCounts annotation opts: {opts}")
        check(opts.get("-s") == "2", f"default fr-firststrand must derive -s 2, got {opts.get('-s')!r}")
        check(opts.get("-a") == f"{REF}/genes.gtf" and opts.get("-o") == out_counts, f"featureCounts paths: {opts}")
        check(pos == [in_bam], f"featureCounts input positional: {pos}")
        text = (root / out_counts).read_text()
        check("gene1" in text and "\t42" in text and "gene2" in text, f"numeric counts missing: {text}")
        check("STALE" not in text, "stale counts survived")
        assert_clean_tmp(root)
        fail_and_skip("featurecounts", root, "featureCounts", [out_counts, out_counts + ".summary"])


def main():
    tests = [test_fastp_qc, test_star_align, test_sort_bam, test_index_bam, test_featurecounts]
    for t in tests:
        t()
        print(f"  ok {t.__name__}")
    print(f"PASS alignment boundary tests ({len(tests)} rules: normal, args, numeric, stale/rerun, failure, no-output)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
