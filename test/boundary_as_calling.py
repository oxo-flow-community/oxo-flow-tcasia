#!/usr/bin/env python3
"""Executed deterministic boundary-stub tests for TCASIA AS-calling rules."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import (
    assert_clean_tmp, check, run_shell, shell_for, write_file,
)
from boundary_support import (
    ALIGNED, AS_OUT, FORMATTED_FIXTURE, FORMAT_FIXTURE, REF, SAMPLE,
    calls_for, fail_and_skip, mark_stale, run_rule, variant_workspace, workspace,
)
import boundary_support as sup


def _paths():
    work = f"{AS_OUT}/work/suppa2/{SAMPLE}"
    return {
        "quant": f"{work}/quant.sf",
        "quant_dir": work,
        "iso": f"{work}/iso_tpm.txt",
        "fmt": f"{work}/iso_tpm_formatted.txt",
        "psi": f"{AS_OUT}/{SAMPLE}/suppa2/{SAMPLE}_event.psi",
        "psi_prefix": f"{AS_OUT}/{SAMPLE}/suppa2/{SAMPLE}_event",
        "rmats_txt": f"{AS_OUT}/work/rmats/{SAMPLE}.txt",
        "rmats_tmp": f"{AS_OUT}/work/rmats/{SAMPLE}.tmp",
        "rmats_out": f"{AS_OUT}/{SAMPLE}/rmats",
        "ini": f"{AS_OUT}/work/majiq/{SAMPLE}/build.ini",
        "majiq_dir": f"{AS_OUT}/{SAMPLE}/majiq",
        "majiq_graph": f"{AS_OUT}/{SAMPLE}/majiq/{SAMPLE}_Aligned.sortedByCoord.out.majiq",
        "majiq_sj": f"{AS_OUT}/{SAMPLE}/majiq/{SAMPLE}_Aligned.sortedByCoord.out.sj",
        "majiq_sql": f"{AS_OUT}/{SAMPLE}/majiq/splicegraph.sql",
        "majiq_psi_tsv": f"{AS_OUT}/{SAMPLE}/majiq/{SAMPLE}.psi.tsv",
        "majiq_psi_voila": f"{AS_OUT}/{SAMPLE}/majiq/{SAMPLE}.psi.voila",
        "modulized": f"{AS_OUT}/{SAMPLE}/majiq/modulized",
        "voila_tsv": f"{AS_OUT}/{SAMPLE}/majiq/{SAMPLE}.voila.tsv",
        "spladder": f"{AS_OUT}/{SAMPLE}/spladder",
        "bam": f"{ALIGNED}/{SAMPLE}/{SAMPLE}_Aligned.sortedByCoord.out.bam",
        "events": f"{REF}/events.ioe",
        "gtf": f"{REF}/genes.gtf",
        "gff": f"{REF}/genes.gff3",
        "license": f"{REF}/majiq_license.lic",
        "salmon_index": f"{REF}/salmon_index",
    }


def test_salmon_quant():
    P = _paths()
    stale_rels = [P["quant"], f"{P['quant_dir']}/lib_format_counts.json",
                  f"{P['quant_dir']}/cmd_info.json",
                  f"{P['quant_dir']}/aux_info/stale.marker",
                  f"{P['quant_dir']}/logs/stale.marker"]
    expected = [
        "quant", "-i", P["salmon_index"], "-l", "ISR",
        "--gcBias", "--validateMappings",
        "-1", f"{sup.RAW}/{SAMPLE}_1.fastq.gz", "-2", f"{sup.RAW}/{SAMPLE}_2.fastq.gz",
        "-p", "8", "-o", P["quant_dir"],
    ]
    with workspace() as root:
        stale = mark_stale(root, stale_rels, b"STALE\n")
        p = run_rule(root, "salmon_quant", sup.absent_env(stale))
        check(p.returncode == 0, f"salmon_quant failed: {p.stderr[-800:]}")
        calls = calls_for(root, "salmon")
        check(len(calls) == 1 and calls[0]["argv"] == expected,
              f"salmon argv mismatch:\n got {calls[0]['argv'] if calls else None}\nwant {expected}")
        text = (root / P["quant"]).read_text()
        check("ENST000001.1" in text and "\t42.5\t10" in text, f"quant.sf fixture invalid: {text}")
        check(b"STALE" not in (root / P["quant"]).read_bytes(), "stale quant.sf survived")
        check((root / P["quant_dir"] / "aux_info/meta_info.json").exists(), "new aux_info missing")
        assert_clean_tmp(root)
        fail_and_skip("salmon_quant", root, "salmon:quant", stale_rels)


def test_select_suppa_fields():
    P = _paths()
    expected = ["-i", P["quant"], "-k", "1", "-f", "4", "-o", P["iso"]]
    with workspace() as root:
        stale = mark_stale(root, [P["iso"]], b"STALE\n")
        p = run_rule(root, "select_suppa_fields", sup.absent_env(stale))
        check(p.returncode == 0, f"select_suppa_fields failed: {p.stderr[-800:]}")
        calls = calls_for(root, "multipleFieldSelection.py")
        check(len(calls) == 1 and calls[0]["argv"] == expected,
              f"multipleFieldSelection argv mismatch: {calls[0]['argv'] if calls else None}")
        lines = (root / P["iso"]).read_text().splitlines()
        check(lines[0] == SAMPLE, f"header line must be sample dir name: {lines[:2]}")
        check(len(lines) == 4, f"expected header + 3 rows, got {lines}")
        check(lines[1].endswith("\t42.5") and "ENST000001.1" in lines[1], f"row 1 wrong: {lines[1]}")
        check(lines[2].endswith("\t7.5") and lines[3] == "TX3\t0.0", f"rows wrong: {lines}")
        assert_clean_tmp(root)
        fail_and_skip("select_suppa_fields", root, "multipleFieldSelection.py", [P["iso"]])


def upstream_perl(inp, out):
    cmd = ["perl", "-alne", r'{/(\|.*\|)\t/; s/$1//g; s/\|//g; print}', str(inp)]
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    check(p.returncode == 0, f"oracle perl failed: {p.stderr}")
    Path(out).write_text(p.stdout)


def test_format_suppa_fields():
    P = _paths()
    with workspace() as root:
        # Exact byte-for-byte equivalence to the upstream perl expression on
        # GENCODE trailing-pipe, leading-pipe, no-pipe, multi-pipe, tab rows.
        write_file(root, P["iso"], FORMAT_FIXTURE)
        oracle = root / "oracle.txt"
        upstream_perl(root / P["iso"], oracle)
        stale = mark_stale(root, [P["fmt"]], b"STALE\n")
        p = run_rule(root, "format_suppa_fields", sup.absent_env(stale))
        check(p.returncode == 0, f"format_suppa_fields failed: {p.stderr[-800:]}")
        got = (root / P["fmt"]).read_bytes()
        want = oracle.read_bytes()
        check(got == want, f"format output differs from upstream oracle:\n got {got!r}\nwant {want!r}")
        text = got.decode()
        check(text.startswith(f"{SAMPLE}\nENST000001.1\t42.5\n"),
              f"GENCODE transcript ID not reduced to first field: {text!r}")
        check("ENST000001.1ENSG" not in text, "pipes concatenated instead of upstream trimming")
        check(b"STALE" not in got, "stale formatted output survived")
        # Failure injection: missing input clears stale output and exits non-zero.
        mark_stale(root, [P["fmt"]], b"STALE\n")
        (root / P["iso"]).unlink()
        p = run_rule(root, "format_suppa_fields")
        check(p.returncode != 0, "format_suppa_fields must fail on missing input")
        out_path = root / P["fmt"]
        check((not out_path.exists()) or out_path.stat().st_size == 0 or b"STALE" not in out_path.read_bytes(),
              "stale formatted output survived failed perl")
        assert_clean_tmp(root)


def test_suppa_run():
    P = _paths()
    expected = ["psiPerEvent", "-i", P["events"], "-f", "1", "-e", P["fmt"], "-o", P["psi_prefix"]]
    with workspace() as root:
        write_file(root, P["fmt"], FORMATTED_FIXTURE)
        stale = mark_stale(root, [P["psi"]], b"STALE\n")
        p = run_rule(root, "suppa_run", sup.absent_env(stale))
        check(p.returncode == 0, f"suppa_run failed: {p.stderr[-800:]}")
        calls = calls_for(root, "suppa.py")
        check(len(calls) == 1 and calls[0]["sub"] == "psiPerEvent", f"suppa calls: {calls}")
        check(calls[0]["argv"] == expected, f"suppa psi argv mismatch: {calls[0]['argv']}")
        text = (root / P["psi"]).read_text()
        check("EV1\t0.9770" in text and "EV2\t0.8824" in text,
              f"numeric PSI output wrong (42.5/(42.5+1)=0.9770, 7.5/8.5=0.8824): {text!r}")
        assert_clean_tmp(root)
        fail_and_skip("suppa_run", root, "suppa.py:psiPerEvent", [P["psi"]])


def test_rmats_create_input():
    P = _paths()
    with workspace() as root:
        stale = mark_stale(root, [P["rmats_txt"]], b"STALE\n")
        p = run_rule(root, "rmats_create_input", sup.absent_env(stale))
        check(p.returncode == 0, f"rmats_create_input failed: {p.stderr[-800:]}")
        check((root / P["rmats_txt"]).read_text() == P["bam"] + "\n",
              f"rmats input list wrong: {(root / P['rmats_txt']).read_text()!r}")
        # Failure injection: target path is a directory -> rm -f fails closed.
        bad = root / P["rmats_txt"]
        bad.unlink()
        bad.mkdir(parents=True)
        p = run_rule(root, "rmats_create_input")
        check(p.returncode != 0, "rmats_create_input must fail when cleanup fails")
        assert_clean_tmp(root)


def test_rmats_run():
    P = _paths()
    stale_rels = [f"{P['rmats_tmp']}/old.rmats", f"{P['rmats_out']}/old.txt",
                  f"{P['rmats_out']}/nested/stale.txt"]
    expected = [
        "--b1", P["rmats_txt"], "--gtf", P["gtf"], "--readLength", "150",
        "--nthread", "10", "--od", P["rmats_out"], "--tmp", P["rmats_tmp"],
        "--libType", "fr-firststrand", "--cstat", "0.0001", "--statoff",
        "--variable-read-length", "-t", "paired",
    ]
    with workspace() as root:
        stale = mark_stale(root, stale_rels, b"STALE\n")
        p = run_rule(root, "rmats_run", sup.absent_env(stale))
        check(p.returncode == 0, f"rmats_run failed: {p.stderr[-800:]}")
        calls = calls_for(root, "rmats.py")
        check(len(calls) == 1, f"rmats calls: {calls}")
        check(calls[0]["argv"] == expected, f"rmats argv mismatch:\n got {calls[0]['argv']}\nwant {expected}")
        out = root / P["rmats_out"]
        check((out / "SE.MATS.JC.txt").exists(), "rmats output missing")
        check("0.500" in (out / "SE.MATS.JC.txt").read_text(), "rmats numeric PSI missing")
        check((root / P["rmats_tmp"]).is_dir(), "rmats tmp dir missing")
        for rel in stale_rels:
            check(not (root / rel).exists(), f"stale rMATS artifact survived: {rel}")
        assert_clean_tmp(root)
        fail_and_skip("rmats_run", root, "rmats.py", stale_rels)


def test_majiq_create_ini():
    P = _paths()
    expected = (
        "[info]\nreadlen=150\n"
        f"bamdirs={ALIGNED}/{SAMPLE}\n"
        "genome=hg38\nstrandness=reverse\n"
        f"[experiments]\n{SAMPLE}={SAMPLE}_Aligned.sortedByCoord.out\n"
    )
    with workspace() as root:
        stale = mark_stale(root, [P["ini"]], b"STALE\n")
        p = run_rule(root, "majiq_create_ini", sup.absent_env(stale))
        check(p.returncode == 0, f"majiq_create_ini failed: {p.stderr[-800:]}")
        check((root / P["ini"]).read_text() == expected,
              f"build.ini wrong:\n got {(root / P['ini']).read_text()!r}\nwant {expected!r}")
        bad = root / P["ini"]
        bad.unlink()
        bad.mkdir(parents=True)
        p = run_rule(root, "majiq_create_ini")
        check(p.returncode != 0, "majiq_create_ini must fail when cleanup fails")
        assert_clean_tmp(root)


def test_majiq_build():
    P = _paths()
    stale_rels = [P["majiq_graph"], P["majiq_sj"], P["majiq_sql"]]
    expected = [
        "--license", P["license"], "build", P["gff"],
        "-c", P["ini"], "-j", "8", "-o", P["majiq_dir"], "--minreads", "10",
    ]
    with workspace() as root:
        stale = mark_stale(root, stale_rels, b"STALE\n")
        p = run_rule(root, "majiq_build", sup.absent_env(stale))
        check(p.returncode == 0, f"majiq_build failed: {p.stderr[-800:]}")
        calls = calls_for(root, "majiq")
        check(len(calls) == 1 and calls[0]["sub"] == "build", f"majiq calls: {calls}")
        check(calls[0]["argv"] == expected, f"majiq build argv mismatch: {calls[0]['argv']}")
        for rel in stale_rels:
            check((root / rel).stat().st_size > 0, f"majiq build output missing: {rel}")
        assert_clean_tmp(root)
        fail_and_skip("majiq_build", root, "majiq:build", stale_rels)


def test_majiq_psi():
    P = _paths()
    stale_rels = [P["majiq_psi_tsv"], P["majiq_psi_voila"]]
    expected = [
        "--license", P["license"], "psi", P["majiq_graph"],
        "-n", SAMPLE, "-j", "8", "-o", P["majiq_dir"],
    ]
    with workspace() as root:
        stale = mark_stale(root, stale_rels, b"STALE\n")
        p = run_rule(root, "majiq_psi", sup.absent_env(stale))
        check(p.returncode == 0, f"majiq_psi failed: {p.stderr[-800:]}")
        calls = calls_for(root, "majiq")
        check(len(calls) == 1 and calls[0]["sub"] == "psi", f"majiq calls: {calls}")
        check(calls[0]["argv"] == expected, f"majiq psi argv mismatch: {calls[0]['argv']}")
        check("LSV1\t0.75" in (root / P["majiq_psi_tsv"]).read_text(), "majiq numeric psi missing")
        assert_clean_tmp(root)
        fail_and_skip("majiq_psi", root, "majiq:psi", stale_rels)


def test_voila_modulize():
    P = _paths()
    stale_rels = [f"{P['modulized']}/old.tsv"]
    expected = [
        "--license", P["license"], "modulize", "-d", P["modulized"],
        P["majiq_sql"], P["majiq_psi_voila"], "-j", "4",
    ]
    with workspace() as root:
        stale = mark_stale(root, stale_rels, b"STALE\n")
        p = run_rule(root, "voila_modulize", sup.absent_env(stale))
        check(p.returncode == 0, f"voila_modulize failed: {p.stderr[-800:]}")
        calls = calls_for(root, "voila")
        check(len(calls) == 1 and calls[0]["sub"] == "modulize", f"voila calls: {calls}")
        check(calls[0]["argv"] == expected, f"voila modulize argv mismatch: {calls[0]['argv']}")
        check("M1\t0.75" in (root / P["modulized"] / "module1.tsv").read_text(), "module numeric psi missing")
        check(not (root / stale_rels[0]).exists(), "stale module marker survived")
        assert_clean_tmp(root)
        fail_and_skip("voila_modulize", root, "voila:modulize", stale_rels)


def test_voila_tsv():
    P = _paths()
    expected = [
        "--license", P["license"], "tsv", "-f", P["voila_tsv"],
        P["majiq_sql"], P["majiq_psi_voila"], "-j", "4",
    ]
    with workspace() as root:
        stale = mark_stale(root, [P["voila_tsv"]], b"STALE\n")
        p = run_rule(root, "voila_tsv", sup.absent_env(stale))
        check(p.returncode == 0, f"voila_tsv failed: {p.stderr[-800:]}")
        calls = calls_for(root, "voila")
        check(len(calls) == 1 and calls[0]["sub"] == "tsv", f"voila calls: {calls}")
        check(calls[0]["argv"] == expected, f"voila tsv argv mismatch: {calls[0]['argv']}")
        check("LSV1\t0.75" in (root / P["voila_tsv"]).read_text(), "voila TSV numeric psi missing")
        assert_clean_tmp(root)
        fail_and_skip("voila_tsv", root, "voila:tsv", [P["voila_tsv"]])


def test_spladder_run():
    P = _paths()
    stale_rels = [f"{P['spladder']}/old.pickle"]
    stale_annotation = f"{P['gtf']}.pickle"
    with workspace() as root:
        stale = mark_stale(root, stale_rels, b"STALE\n")
        root_ann = root / stale_annotation
        root_ann.write_text("STALE-ANNOTATION-PICKLE\n")
        p = run_rule(root, "spladder_run", sup.absent_env(stale))
        check(p.returncode == 0, f"spladder_run failed: {p.stderr[-800:]}")
        calls = calls_for(root, "spladder")
        check(len(calls) == 1, f"spladder calls: {calls}")
        argv = calls[0]["argv"]
        ann = argv[argv.index("--annotation") + 1]
        check(ann != P["gtf"], f"spladder received shared reference annotation path: {argv}")
        check(ann.startswith(str(root / "tmp") + "/oxo-tcasia-spladder.")
              and ann.endswith("/annotation/" + Path(P["gtf"]).name),
              f"spladder annotation is not a scratch copy: {argv}")
        expected = [
            "build", "--bams", P["bam"], "--annotation", ann,
            "--outdir", P["spladder"], "--parallel", "8",
            "--merge-strat", "single",
            "--event-types", "exon_skip,intron_retention,alt_3prime,alt_5prime,mutex_exons",
            "--confidence", "3", "-v",
        ]
        check(argv == expected, f"spladder argv mismatch: {argv}")
        check((root / P["spladder"] / "spladder_events.tsv").exists(), "spladder output missing")
        check("SE1\t0.5" in (root / P["spladder"] / "spladder_events.tsv").read_text(), "spladder numeric psi missing")
        check(not (root / stale_rels[0]).exists(), "stale spladder output pickle survived")
        check(root_ann.read_text() == "STALE-ANNOTATION-PICKLE\n",
              "shared reference annotation pickle was modified by spladder_run")
        assert_clean_tmp(root)
        fail_and_skip("spladder_run", root, "spladder", stale_rels)


def test_read_len_validation():
    """read_len is canonical base-10 across rMATS/MAJIQ consumers too, so
    pre-built-index / -t as_calling runs reject zero-padded/invalid values."""
    for bad in ("075", "010", "08", "0", "-1", "abc", "1"):
        with variant_workspace([("read_len = 150", f'read_len = "{bad}"')]) as (root, shells):
            p = run_shell(shell_for(shells, "rmats_run", SAMPLE), root)
            check(p.returncode != 0, f"rmats_run accepted invalid read_len={bad!r}")
            check("read_len" in p.stderr, f"rmats_run failure lacks read_len diagnostic for {bad}: {p.stderr[-400:]}")
            check(not calls_for(root, "rmats.py"), f"rmats.py ran despite invalid read_len={bad!r}")
            p2 = run_shell(shell_for(shells, "majiq_create_ini", SAMPLE), root)
            check(p2.returncode != 0, f"majiq_create_ini accepted invalid read_len={bad!r}")
            check("read_len" in p2.stderr, f"majiq_create_ini failure lacks read_len diagnostic for {bad}: {p2.stderr[-400:]}")


def main():
    tests = [
        test_salmon_quant, test_select_suppa_fields, test_format_suppa_fields,
        test_suppa_run, test_rmats_create_input, test_rmats_run,
        test_majiq_create_ini, test_majiq_build, test_majiq_psi,
        test_voila_modulize, test_voila_tsv, test_spladder_run,
        test_read_len_validation,
    ]
    for t in tests:
        t()
        print(f"  ok {t.__name__}")
    print(f"PASS AS-calling boundary tests (12 rules + read_len validation: normal, args, numeric, stale/rerun, failure, no-output)")
    return 0
    tests = [
        test_salmon_quant, test_select_suppa_fields, test_format_suppa_fields,
        test_suppa_run, test_rmats_create_input, test_rmats_run,
        test_majiq_create_ini, test_majiq_build, test_majiq_psi,
        test_voila_modulize, test_voila_tsv, test_spladder_run,
    ]
    for t in tests:
        t()
        print(f"  ok {t.__name__}")
    print(f"PASS AS-calling boundary tests ({len(tests)} rules: normal, args, numeric, stale/rerun, failure, no-output)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
