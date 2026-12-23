#!/usr/bin/env python3
"""Documentation-claim guards for README.md and metadata.json.

Static checks tie the user-facing docs to the workflow declarations (rule
resources, config keys, log paths, gating) instead of grepping for words.
Executed oxo-flow dry-run/locked-run probes then verify the documented
own-data command, the align_out_dir/aligned_dir companion keys, --workdir
path-resolution semantics (with an executed run --checkpoint write probe) and
--skip-ref-build behavior on the pinned engine.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_testlib import OXO, REPO, TestFailure, check, clone_repo

README = (REPO / "README.md").read_text()
METADATA_PATH = REPO / "metadata.json"
WORKFLOW_FILES = [REPO / "main.oxoflow", *sorted((REPO / "modules").glob("*.oxoflow"))]


def load_toml(path):
    return tomllib.loads(Path(path).read_text())


def isolated_env(tmp):
    tmp = Path(tmp)
    home = tmp / "home"
    tdir = tmp / "tmpdir"
    home.mkdir(parents=True, exist_ok=True)
    tdir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tdir)
    env["NO_COLOR"] = "1"
    return env


def run_oxo(args, cwd, tmp, timeout=120):
    return subprocess.run(
        [OXO, *args], cwd=str(cwd), env=isolated_env(tmp),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, timeout=timeout,
    )


def path_in(text, path):
    path = Path(path)
    return str(path) in text or str(path.resolve()) in text


def parse_own_data_example():
    """Extract and tokenize the README own-data `oxo-flow run` example."""
    blocks = re.findall(r"```bash\n(.*?)```", README, re.S)
    matches = [b for b in blocks
               if "oxo-flow run main.oxoflow" in b and "reads_dir=/data/fastq" in b]
    check(len(matches) == 1, f"expected one README own-data run example, found {len(matches)}")
    joined = re.sub(r"\\\n\s*", " ", matches[0].strip())
    tokens = shlex.split(joined)
    check(tokens[:3] == ["oxo-flow", "run", "main.oxoflow"],
          f"README own-data example must start with oxo-flow run main.oxoflow: {tokens[:4]}")
    return tokens


def split_example_tokens(tokens):
    """Return (command prefix, ordered KEY=VALUE override tokens)."""
    first_kv = next((i for i, t in enumerate(tokens) if "=" in t and not t.startswith("-")), None)
    check(first_kv is not None, "README own-data example has no KEY=VALUE overrides")
    flags_in_overrides = [t for t in tokens[first_kv:] if t.startswith("-")]
    check(not flags_in_overrides,
          "README own-data example puts command flags after positional KEY=VALUE overrides: "
          f"{flags_in_overrides}")
    return tokens[:first_kv], tokens[first_kv:]


def test_compute_table_matches_sources():
    rows = [ln for ln in README.splitlines() if ln.startswith("| compute |")]
    check(len(rows) == 1, f"expected one compute table row, found {len(rows)}")
    row = rows[0]
    parts = row.split("no `[rules.resources]` block", 1)
    check(len(parts) == 2, "compute row must distinguish rules without [rules.resources]")
    resource_part, no_resource_part = parts

    rules, refs = {}, {}
    for path in WORKFLOW_FILES:
        data = load_toml(path)
        for r in data.get("rules", []):
            rules[r["name"]] = r.get("resources") or {}
        for ref in data.get("references", []):
            refs[ref["name"]] = {"threads": ref.get("threads"), "memory": ref.get("memory")}

    check(len(rules) == 17, f"expected 17 rules, found {len(rules)}")
    for name, res in rules.items():
        if res.get("threads") is not None:
            threads = res["threads"]
            check(re.search(rf"`{name}`[:\s]+{threads}\b", resource_part),
                  f"README compute row must state `{name}` {threads} threads (source: {res!r})")
            check(f"`{name}`" not in no_resource_part,
                  f"README compute row wrongly lists {name} as having no resources")
            if "memory" in res:
                check(re.search(rf"`{name}`[^;|]*{re.escape(str(res['memory']))}", resource_part),
                      f"README compute row must state {name} memory {res['memory']}")
        else:
            check(f"`{name}`" in no_resource_part,
                  f"README compute row must list `{name}` as having no [rules.resources]")
    for name, res in refs.items():
        if res.get("threads") is not None or res.get("memory"):
            check(f"`{name}`" in resource_part,
                  f"README compute row must describe {name} builder resources ({res!r})")
            check(str(res.get("threads")) in resource_part,
                  f"README compute row must state {name} threads={res.get('threads')}")
            if res.get("memory"):
                check(str(res["memory"]) in resource_part,
                      f"README compute row must state {name} memory={res['memory']}")
        else:
            check(f"`{name}`" in no_resource_part,
                  f"README compute row must list {name} builder as having no [rules.resources]")
    check("MAJIQ build/psi/Voila 8" not in row,
          "README compute row still has the stale MAJIQ/Voila 8-thread claim")
    check("`voila_modulize` 4" in resource_part and "`voila_tsv` 4" in resource_part,
          "README compute row must state Voila 4 threads")
    check("`index_bam` 2" in resource_part, "README compute row must include index_bam 2 threads")
    print(f"  ok compute table matches declared resources for {len(rules)} rules + {len(refs)} builders")


def test_own_data_example():
    tokens = parse_own_data_example()
    prefix, override_tokens = split_example_tokens(tokens)
    check(prefix[:5] == ["oxo-flow", "run", "main.oxoflow", "-j", "16"],
          f"README example should render flags before overrides: {prefix}")
    overrides = dict(t.split("=", 1) for t in override_tokens)
    config = load_toml(REPO / "main.oxoflow")["config"]
    for key in overrides:
        check(key in config, f"README own-data example overrides unknown config key {key!r}")
    required = ["reads_dir", "read_len", "star_index_dir", "genome_fasta", "ref", "gff",
                "salmon_index", "transcripts_fasta", "suppa2_events",
                "suppa2_events_prefix", "align_out_dir", "aligned_dir", "as_out_dir"]
    for key in required:
        check(key in overrides, f"README own-data example must override {key}")
        check("test/fixtures" not in overrides[key],
              f"README own-data example leaves {key} on the synthetic fixture: {overrides[key]!r}")
    check(overrides["aligned_dir"] == overrides["align_out_dir"].rstrip("/") + "/aligned",
          "README own-data example should keep aligned_dir under align_out_dir")

    with tempfile.TemporaryDirectory(prefix="tcasia-docs-example-") as td:
        root = clone_repo(Path(td) / "repo")
        workdir = Path(td) / "work"
        workdir.mkdir()

        # The exact documented command (flags before positional overrides)
        # must parse as a run command. --locked fails closed before execution,
        # proving parsing reached the lock check instead of rejecting -j.
        locked_tokens = tokens[1:len(prefix)] + ["--locked"] + override_tokens
        p = run_oxo(locked_tokens, root, td)
        check(p.returncode != 0, "run --locked probe unexpectedly succeeded")
        check("LOCK-001" in p.stdout or "no lock file exists" in p.stdout,
              "README command did not parse as a valid run (expected lock refusal):\n"
              + p.stdout[-2000:])
        check("not a config override" not in p.stdout,
              "README command's flag ordering was rejected by the engine:\n" + p.stdout[-2000:])

        # Dry-run with the documented overrides: outputs must be coherent and
        # must not leak into the default results/ tree.
        dry = run_oxo(["dry-run", "main.oxoflow", "--samples", "first:1",
                       "--skip-ref-build", "-d", str(workdir), *override_tokens],
                      root, td)
        check(dry.returncode == 0, f"README own-data dry-run failed:\n{dry.stdout[-3000:]}")
        plan = dry.stdout
        check("would run" in plan or "would execute" in plan,
              f"README own-data dry-run plan missing headline:\n{plan[:1000]}")
        check(not re.search(r'(^|["\s])results/(alignment|as_calling)', plan, re.M),
              "README own-data dry-run leaked outputs into default results/:\n"
              + "\n".join(ln for ln in plan.splitlines() if "results/" in ln)[:2000])
        for want in [
            "/data/results/alignment/clean_fastq/sample_01_1.clean.fastq.gz",
            "/data/results/alignment/qc/sample_01_fastp.html",
            "/data/results/alignment/logs/fastp/sample_01.log",
            "/data/results/alignment/aligned/sample_01/sample_01_Aligned.out.bam",
            "/data/results/alignment/aligned/sample_01/sample_01_Aligned.sortedByCoord.out.bam",
            "/data/results/alignment/aligned/sample_01/sample_01_featureCounts.txt",
            "/data/results/alignment/aligned/sample_01/sample_01_Aligned.sortedByCoord.out.bam.bai",
            "/data/results/as_calling/sample_01/suppa2/sample_01_event.psi",
            "/data/ref/STAR_index", "/data/ref/genes.gtf", "/data/ref/genes.gff3",
            "/data/ref/salmon_index", "/data/ref/events.ioe",
        ]:
            check(want in plan, f"README own-data dry-run plan missing expected path {want}")
        for fixture in ["test/fixtures/reference/genes.gtf", "test/fixtures/reference/genes.gff3",
                        "test/fixtures/reference/salmon_index", "test/fixtures/reference/events.ioe",
                        "test/fixtures/raw"]:
            check(fixture not in plan,
                  f"README own-data example still uses synthetic fixture path {fixture}")

        # Guard the companion-key claim: overriding only align_out_dir splits
        # fastp outputs from BAM/featureCounts outputs because aligned_dir is
        # an independent config key (main.oxoflow). If this behavior changes,
        # the README guidance must be revisited with the engine.
        only_align = [t for t in override_tokens if not t.startswith("aligned_dir=")]
        split = run_oxo(["dry-run", "main.oxoflow", "--samples", "first:1",
                         "--skip-ref-build", "-d", str(workdir), *only_align], root, td)
        check(split.returncode == 0, f"align_out_dir-only dry-run failed:\n{split.stdout[-2000:]}")
        check("/data/results/alignment/clean_fastq/sample_01_1.clean.fastq.gz" in split.stdout,
              "align_out_dir-only dry-run no longer relocates fastp outputs")
        check('"results/alignment/aligned/sample_01/sample_01_Aligned.out.bam"' in split.stdout,
              "align_out_dir-only dry-run no longer splits BAM outputs via independent aligned_dir; "
              "update README companion-key guidance if engine semantics changed")
    print("  ok README own-data example parses as run, dry-runs coherently, and guards align_out_dir/aligned_dir")


def test_workdir_semantics():
    check("selects the checkpoint directory" not in README,
          "README still claims --workdir selects the checkpoint directory")
    check("`--checkpoint <PATH>`" in README,
          "README must document --checkpoint <PATH> for selecting a checkpoint file")
    check("`<workdir>/.oxo-flow/checkpoint.json`" in README,
          "README must document the default checkpoint location under <workdir>")
    check("relative to the working directory by default" not in README,
          "README still uses the old cwd-relative path wording")
    check("workflow file's directory" in README,
          "README must document that relative paths resolve against the workflow file's directory")

    with tempfile.TemporaryDirectory(prefix="tcasia-docs-workdir-") as td:
        root = clone_repo(Path(td) / "repo")
        elsewhere = Path(td) / "elsewhere"
        elsewhere.mkdir()
        empty = Path(td) / "empty-workdir"
        empty.mkdir()

        base = run_oxo(["dry-run", "main.oxoflow", "--samples", "first:1"], root, td)
        check(base.returncode == 0, f"baseline dry-run failed:\n{base.stdout[-2000:]}")
        check("Sample readiness: 1/1 complete" in base.stdout,
              "baseline dry-run from the workflow directory should find fixture reads")

        moved = run_oxo(["dry-run", "main.oxoflow", "--samples", "first:1",
                         "-d", str(empty)], root, td)
        check(moved.returncode == 0, f"-d dry-run failed:\n{moved.stdout[-2000:]}")
        check("Sample readiness: 0/1 complete" in moved.stdout,
              "-d should change relative-path resolution (empty workdir cannot see test/fixtures reads)")
        check("missing: test/fixtures/raw/sample_01_1.fastq.gz" in moved.stdout,
              "-d dry-run did not resolve reads against the workdir")
        check(path_in(moved.stdout, empty / ".oxo-flow/checkpoint.json"),
              "-d should place the default checkpoint under <workdir>/.oxo-flow")

        from_other = run_oxo(["dry-run", str(root / "main.oxoflow"), "--samples", "first:1"],
                             elsewhere, td)
        check(from_other.returncode == 0, f"abs-workflow dry-run failed:\n{from_other.stdout[-2000:]}")
        check("Sample readiness: 1/1 complete" in from_other.stdout,
              "paths should resolve against the workflow file's directory when run from elsewhere")
        check(path_in(from_other.stdout, root / ".oxo-flow/checkpoint.json"),
              "default checkpoint should live in the workflow file's directory")

        run_help = run_oxo(["run", "--help"], root, td).stdout
        check("--workdir <WORKDIR>" in run_help and "--checkpoint <PATH>" in run_help,
              "engine run help no longer matches documented --workdir/--checkpoint semantics")
        dry_help = run_oxo(["dry-run", "--help"], root, td).stdout
        check("default: the workflow file's directory" in dry_help,
              "engine dry-run help no longer matches documented default path resolution")

        # Executed `run --checkpoint <PATH>` probe on a minimal temp workflow:
        # README claims --checkpoint selects a specific checkpoint file; prove
        # it by writing the checkpoint at that path (absolute and relative)
        # instead of only matching `run --help` wording.
        tiny = Path(td) / "tiny-probe"
        tiny.mkdir()
        (tiny / "tiny.oxoflow").write_text(
            '[workflow]\n'
            'name = "probe"\n'
            'version = "0.1.0"\n'
            'description = "Minimal one-rule workflow for engine flag probes."\n'
            '\n'
            '[[rules]]\n'
            'name = "touch_marker"\n'
            'output = ["marker.txt"]\n'
            'shell = "mkdir -p \\"$(dirname {output[0]})\\" && printf probe-ok > {output[0]}"\n')
        ck_abs = Path(td) / "ckpt-selected" / "probe-checkpoint.json"
        ck_abs.parent.mkdir()
        p_abs = run_oxo(["run", "tiny.oxoflow", "--checkpoint", str(ck_abs)], tiny, td)
        check(p_abs.returncode == 0, f"run --checkpoint <abs> failed:\n{p_abs.stdout[-2000:]}")
        check((tiny / "marker.txt").is_file(),
              "run --checkpoint probe workflow did not execute its rule")
        check(ck_abs.is_file(),
              "--checkpoint <PATH> did not write the checkpoint file at the selected path")
        check(not (tiny / ".oxo-flow/checkpoint.json").exists(),
              "run with --checkpoint still created the default checkpoint file")
        p_rel = run_oxo(["run", "tiny.oxoflow", "--checkpoint", "nested/probe-ck.json"],
                        tiny, td)
        check(p_rel.returncode == 0, f"run --checkpoint <rel> failed:\n{p_rel.stdout[-2000:]}")
        check((tiny / "nested/probe-ck.json").is_file(),
              "relative --checkpoint did not resolve against the workflow file's directory")
    print("  ok -d/--workdir and --checkpoint semantics match README + engine probes")


def test_skip_ref_build_and_docs_metadata():
    lower = README.lower()
    check("skip reference checks" not in lower,
          "README still says --skip-ref-build skips reference checks")
    check("skips automatic reference/index building" in README,
          "README must describe --skip-ref-build as skipping automatic reference/index building")
    main_comment = "\n".join(
        ln for ln in (REPO / "main.oxoflow").read_text().splitlines() if ln.lstrip().startswith("#"))
    check("skip reference checks" not in main_comment.lower(),
          "main.oxoflow comment still misstates --skip-ref-build")

    disk_rows = [ln for ln in README.splitlines()
                 if ln.startswith("| STAR/Salmon index build needs disk space |")]
    check(len(disk_rows) == 1,
          "README must have a STAR/Salmon index disk-space troubleshooting row")
    disk_row = disk_rows[0]
    check("Only the STAR (`star_index_dir`) and Salmon (`salmon_index`) index auto-builders" in disk_row,
          "disk-space row must restrict backup/restore swap to STAR/Salmon index builders")
    check("SplAdder has no auto-built reference" in disk_row,
          "disk-space row must state SplAdder has no auto-built reference")
    check("suppa2_events` clears stale event files first" in disk_row,
          "disk-space row must state suppa2_events clears stale event files instead of holding an old target")
    check("SplAdder/SUPPA2 reference build needs disk space" not in README,
          "README still has the false SplAdder/SUPPA2 reference-build disk row")
    check("Auto-builders keep a sibling scratch copy and hold the old target" not in README,
          "README still claims all auto-builders hold the old target")
    check("Reference builders build in fresh sibling scratch dirs" not in README,
          "README still claims every reference builder publishes via the index backup/restore swap")

    # rMATS rule log is declared under logs/rmats, not inside the rmats/ output dir.
    rmats_log = None
    for path in WORKFLOW_FILES:
        for r in load_toml(path).get("rules", []):
            if r["name"] == "rmats_run":
                rmats_log = r.get("log")
    check(rmats_log == "{config.as_out_dir}/logs/rmats/{sample}.log",
          f"rmats_run declared log changed: {rmats_log!r}")
    tree_rows = [ln for ln in README.splitlines()
                 if ln.startswith("{as_out_dir}/{sample}/rmats/")]
    check(len(tree_rows) == 1, "expected one README outputs-tree rmats row")
    check("{as_out_dir}/logs/rmats/{sample}.log" in tree_rows[0],
          "README rmats output row must point to the declared logs/rmats/{sample}.log")
    check("plus logs" not in tree_rows[0],
          "README rmats output row still implies logs live inside rmats/")
    check("{align_out_dir}/aligned/" not in README,
          "README outputs still use the stale {align_out_dir}/aligned/ template")
    check("Independent keys:" in README and "Set both when relocating" in README,
          "README config table must explain align_out_dir/aligned_dir are independent companion keys")

    # metadata.json wording and MAJIQ gate match the workflow.
    meta = json.loads(METADATA_PATH.read_text())
    desc = meta.get("description", "")
    check(meta.get("origin") == "port", "metadata origin must be port")
    # Ports declare the UPSTREAM engine (workflow-repo spec: nextflow |
    # snakemake); the port runtime engine belongs in installation.engine.
    check(meta.get("engine") == "snakemake",
          "port metadata engine must be the upstream engine (snakemake, "
          f"got {meta.get('engine')!r}); oxo-flow belongs in installation.engine only")
    check("gated on run_majiq" in desc,
          "metadata description must say the MAJIQ branch is gated on run_majiq")
    check("gated on run_majiq and an academic license file" not in desc,
          "metadata description wrongly implies a second license-file config gate")
    eng = meta.get("installation", {}).get("engine", "")
    check("CI pins the v0.36.1 release asset" in eng,
          "metadata engine string must credit CI with pinning v0.36.1")
    check("local tests pinned" not in eng,
          "metadata overstates local tests as pinning the engine version")
    check("does not enforce an engine version" in eng,
          "metadata should state that test/run.sh does not enforce an engine version")
    check("`test/run.sh` itself" in README and "does not enforce an engine version" in README,
          "README test section must state test/run.sh does not enforce an engine version")
    majiq_rules = {}
    for path in WORKFLOW_FILES:
        for r in load_toml(path).get("rules", []):
            if r["name"].startswith(("majiq_", "voila_")):
                majiq_rules[r["name"]] = r.get("when")
    check(len(majiq_rules) == 5, f"expected 5 MAJIQ/Voila rules, found {sorted(majiq_rules)}")
    check(all(w == "config.run_majiq" for w in majiq_rules.values()),
          f"MAJIQ gate changed: {majiq_rules}")

    with tempfile.TemporaryDirectory(prefix="tcasia-docs-skipref-") as td:
        root = clone_repo(Path(td) / "repo")
        workdir = Path(td) / "work"
        workdir.mkdir()
        base = run_oxo(["dry-run", "main.oxoflow", "--samples", "first:1", "-d", str(workdir)],
                       root, td)
        check(base.returncode == 0, f"dry-run failed:\n{base.stdout[-2000:]}")
        check("References: 3 reference builds would run" in base.stdout,
              "dry-run without --skip-ref-build should list the 3 reference builds")
        skipped = run_oxo(["dry-run", "main.oxoflow", "--samples", "first:1",
                           "--skip-ref-build", "-d", str(workdir)], root, td)
        check(skipped.returncode == 0, f"--skip-ref-build dry-run failed:\n{skipped.stdout[-2000:]}")
        check("References:" not in skipped.stdout,
              "--skip-ref-build should suppress automatic reference/index builds in the plan")
        check("Sample readiness:" in skipped.stdout,
              "--skip-ref-build should still preview the workflow/input state, not skip all checks")
    print("  ok --skip-ref-build, troubleshooting rows, rMATS log, metadata gate/version wording")


def main():
    test_compute_table_matches_sources()
    test_own_data_example()
    test_workdir_semantics()
    test_skip_ref_build_and_docs_metadata()
    print("PASS documentation-claim guards (README/metadata vs workflow + engine dry-run probes)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except TestFailure as e:
        print(f"FAIL: {e}", file=sys.stderr)
        sys.exit(1)
