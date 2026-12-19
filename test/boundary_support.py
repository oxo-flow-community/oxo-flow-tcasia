#!/usr/bin/env python3
"""Shared workspace/fixture helpers for executed boundary-stub tests."""
import contextlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import (
    REPO, TestFailure, assert_clean_tmp, check, make_variant, make_workdir,
    render_shells, run_shell, shell_for, stub_calls, write_file,
)
import boundary_stubs

SAMPLE = "sample_01"
ALIGN_OUT = "results/alignment"
ALIGNED = "results/alignment/aligned"
AS_OUT = "results/as_calling"
RAW = "test/fixtures/raw"
REF = "test/fixtures/reference"

QUANT_SF = """Name\tLength\tEffectiveLength\tTPM\tNumReads
ENST000001.1|ENSG000001.1|GENE1-201|GENE1|1000|processed_transcript|\t1000\t900.0\t42.5\t10
ENST000002.1|ENSG000002.1|GENE2-201|GENE2|800|processed_transcript|\t800\t700.0\t7.5\t2
TX3\t500\t450.0\t0.0\t0
"""

ISO_TPM_FIXTURE = """sample_01
ENST000001.1|ENSG000001.1|GENE1-201|GENE1|1000|processed_transcript|\t42.5
ENST000002.1|ENSG000002.1|GENE2-201|GENE2|800|processed_transcript|\t7.5
TX3\t0.0
"""

FORMATTED_FIXTURE = """sample_01
ENST000001.1\t42.5
ENST000002.1\t7.5
TX3\t0.0
"""

# Representative multipleFieldSelection.py output shapes for byte-exact
# upstream-regex equivalence (GENCODE trailing pipe, leading pipe,
# no-pipe, multiple pipe groups, internal pipe/no trailing pipe, header).
FORMAT_FIXTURE = """sample_01
ENST000001.1|ENSG000001.1|GENE1-201|GENE1|1000|processed_transcript|\t42.5
|ENST000003.1|ENSG000003.1|GENE3|TX3|\t1.25
NOPIPE\t3.5
A|B|C|D|\t7.0
MIXED|one|two\t9.5
TABS\t10\t11|X|\t12.5
"""

_DEFAULT_SHELLS = None


def default_shells():
    global _DEFAULT_SHELLS
    if _DEFAULT_SHELLS is None:
        _DEFAULT_SHELLS = render_shells("main.oxoflow", cwd=REPO)
    return _DEFAULT_SHELLS


def seed_tree(root):
    root = Path(root)
    if not (root / RAW).exists():
        shutil.copytree(REPO / RAW, root / RAW)
    if not (root / REF).exists():
        shutil.copytree(REPO / REF, root / REF)
    (root / REF / "STAR_index").mkdir(exist_ok=True)
    (root / REF / "salmon_index").mkdir(exist_ok=True)
    write_file(root, f"{REF}/events.ioe", "seqname\tgene_id\tstart\tend\tstrand\tevent_id\nchr1\tSE1\t1\t10\t+\tSE1\n")
    write_file(root, f"{REF}/majiq_license.lic", "LICENSE-STUB\n")
    for sample in (SAMPLE, "sample_02"):
        write_file(root, f"{ALIGN_OUT}/clean_fastq/{sample}_1.clean.fastq.gz", b"clean\n")
        write_file(root, f"{ALIGN_OUT}/clean_fastq/{sample}_2.clean.fastq.gz", b"clean\n")
        write_file(root, f"{ALIGNED}/{sample}/{sample}_Aligned.out.bam", b"BAMSTUB\n")
        write_file(root, f"{ALIGNED}/{sample}/{sample}_Aligned.sortedByCoord.out.bam", b"SORTED:BAMSTUB\n")
        write_file(root, f"{AS_OUT}/work/suppa2/{sample}/quant.sf", QUANT_SF)
        write_file(root, f"{AS_OUT}/work/suppa2/{sample}/iso_tpm.txt", ISO_TPM_FIXTURE)
        write_file(root, f"{AS_OUT}/work/suppa2/{sample}/iso_tpm_formatted.txt", FORMATTED_FIXTURE)
        write_file(root, f"{AS_OUT}/work/rmats/{sample}.txt", f"{ALIGNED}/{sample}/{sample}_Aligned.sortedByCoord.out.bam\n")
        write_file(root, f"{AS_OUT}/work/majiq/{sample}/build.ini",
                   f"[info]\nreadlen=150\nbamdirs={ALIGNED}/{sample}\ngenome=hg38\nstrandness=reverse\n[experiments]\n{sample}={sample}_Aligned.sortedByCoord.out\n")
        write_file(root, f"{AS_OUT}/{sample}/majiq/{sample}_Aligned.sortedByCoord.out.majiq", "majiq_graph\n")
        write_file(root, f"{AS_OUT}/{sample}/majiq/splicegraph.sql", "SQL\n")
        write_file(root, f"{AS_OUT}/{sample}/majiq/{sample}.psi.voila", "voila\n")
    return root


@contextlib.contextmanager
def workspace():
    tmp = tempfile.mkdtemp(prefix="oxo-tcasia-test-")
    try:
        root = make_workdir(tmp)
        boundary_stubs.install_all_stubs(root / "stubs")
        seed_tree(root)
        yield root
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@contextlib.contextmanager
def variant_workspace(replacements=None, module_patches=None):
    """Variant repo clone: seeded inputs, stubs, and its own rendered shells."""
    tmp = tempfile.mkdtemp(prefix="oxo-tcasia-var-")
    try:
        root = make_variant(tmp, replacements or [], module_patches)
        make_workdir(root)
        boundary_stubs.install_all_stubs(root / "stubs")
        seed_tree(root)
        yield root, render_shells("main.oxoflow", cwd=root)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_rule(root, rule, env_extra=None):
    shell = shell_for(default_shells(), rule, SAMPLE)
    return run_shell(shell, root, env_extra=env_extra)


def mark_stale(root, rels, content=b"STALE\n"):
    paths = []
    for rel in rels:
        p = Path(root) / rel
        if rel.endswith("/"):
            p.mkdir(parents=True, exist_ok=True)
            p = p / "stale.marker"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        paths.append(str(p.resolve()))
    return paths


def absent_env(paths):
    return {"STUB_ASSERT_ABSENT": json.dumps([str(Path(p).resolve()) if not str(p).startswith("/") else str(p) for p in paths])}


def calls_for(root, tool):
    return [c for c in stub_calls(root) if c["tool"] == tool]


def fail_and_skip(rule, root, tool, stale_rels):
    """Failure injection + exit-0-without-output; stale outputs must be cleared."""
    stale = mark_stale(root, stale_rels)
    p = run_rule(root, rule, {"STUB_FAIL_TOOL": tool})
    check(p.returncode != 0, f"{rule}: tool failure did not fail the rule (rc=0)")
    for s in stale:
        check(not Path(s).exists(), f"{rule}: stale output survived failed tool: {s}")
    assert_clean_tmp(root)
    # skip output: tool exits 0 without writing declared outputs
    stale = mark_stale(root, stale_rels)
    p2 = run_rule(root, rule, {"STUB_SKIP_OUTPUT_TOOL": tool})
    check(p2.returncode != 0, f"{rule}: missing output accepted as success (rc=0)")
    check("missing or empty" in p2.stderr or "missing or empty" in p2.stdout,
          f"{rule}: skip-output failure lacks explicit validation message: {p2.stderr[-400:]}")
    for s in stale:
        check(not Path(s).exists(), f"{rule}: stale output survived exit-0-no-output: {s}")
    assert_clean_tmp(root)
