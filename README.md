# oxo-flow-tcasia — Paired-end RNA-seq alignment and four-caller alternative-splicing analysis

<!-- oxo-flow-badges:start -->
[![oxo-flow](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/oxo-flow-community/oxo-flow-community.github.io/status/badges/oxo-flow-tcasia-rating.json&cacheSeconds=300)](https://oxo-flow-community.github.io/status/)
[![live](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/oxo-flow-community/oxo-flow-community.github.io/status/badges/oxo-flow-tcasia-live.json&cacheSeconds=300)](https://oxo-flow-community.github.io/status/)
[![upstream](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/oxo-flow-community/oxo-flow-community.github.io/status/badges/oxo-flow-tcasia-upstream.json&cacheSeconds=300)](https://oxo-flow-community.github.io/status/)
<!-- oxo-flow-badges:end -->

[![CI](https://github.com/oxo-flow-community/oxo-flow-tcasia/actions/workflows/ci.yml/badge.svg)](https://github.com/oxo-flow-community/oxo-flow-tcasia/actions/workflows/ci.yml)

> ⇄ Official port of [`OncoHarmony-Network/TCASIA_pipeline`](https://github.com/OncoHarmony-Network/TCASIA_pipeline) @ `06564ff1`
> — same tools, versions and rule logic; deviations are documented below.
> Part of the [oxo-flow-community catalog](https://oxo-flow-community.github.io/).

Paired-end RNA-seq from FASTQ to per-sample alternative-splicing calls:
reads are trimmed and filtered with fastp, aligned with two-pass STAR and
counted per gene with featureCounts; each sample's splicing is then
quantified independently with four callers — rMATS, MAJIQ (with Voila
export), SUPPA2 (via Salmon transcript quantification) and SplAdder.

The two upstream Snakemake workflows are chained in one DAG, so alignment
BAMs feed the callers automatically. Run one stage only with
`oxo-flow run main.oxoflow -t alignment` / `-t as_calling` (rule names are
namespaced `alignment::*` / `as_calling::*`).

## Installation

### 1. Install oxo-flow

Requires **oxo-flow ≥ 0.14.0** (`{effective_threads}` / `{effective_memory_mb}`
placeholders and `[references.environment]` are used by `main.oxoflow`).
CI is pinned and validated on **v0.36.1**; release binary (recommended):

```bash
curl -fL -o oxo-flow.tar.gz \
  https://github.com/Traitome/oxo-flow/releases/download/v0.36.1/oxo-flow-v0.36.1-x86_64-unknown-linux-gnu.tar.gz
echo "bd5bd067a211aea105c5c8ddb33ab4e17fa243f7a1b9669b13aed504775b158f  oxo-flow.tar.gz" | sha256sum -c -
tar xzf oxo-flow.tar.gz
sudo mv oxo-flow /usr/local/bin/
```

Alternative: `conda install -c bioconda oxo-flow-cli` (the bioconda package
may lag behind releases; other platform binaries are on the releases page).

### 2. Get this workflow

```bash
git clone https://github.com/oxo-flow-community/oxo-flow-tcasia.git
```

### 3. Requirements

- **Reference data** (GRCh38 primary assembly + GENCODE v34, as upstream);
  every path is a `[config]` key in `main.oxoflow`:
  - STAR index built with STAR 2.7.7a — `star_index_dir`
  - genome FASTA (STAR index source) — `genome_fasta`
  - annotation GTF — `ref` (featureCounts, rMATS, SplAdder; SUPPA2 source)
  - annotation GFF3 — `gff` (MAJIQ)
  - Salmon transcript index — `salmon_index`
  - transcript FASTA (Salmon index source) — `transcripts_fasta`
  - SUPPA2 events file — `suppa2_events`; `suppa2_events_prefix` names the
    per-event files SUPPA2 generates before concatenation (`<prefix>_SE_strict.ioe`)
  - MAJIQ academic license file — `majiq_license` + `run_majiq = true`
    (the MAJIQ chain is gated on the license flag; see Deviations)

  The shipped defaults point at the tiny synthetic fixture kit under
  `test/fixtures/reference/`. The `[[references]]` auto-build blocks derive
  their `source`/`output`/`build` paths from these config keys, so changing
  the keys is enough — do not edit `[[references]]` separately. Pre-built
  indexes/events are reused when present; pass `--skip-ref-build` to skip
  reference checks entirely. The shipped fixture FASTQs are **75 bp** while
  `read_len` keeps the upstream default **150** for PE150 real data: run
  fixture tests with `--arg read_len=75` (also in `test/fixtures/fixture.args`).
- **Compute**: up to 10 threads per rule (STAR/rMATS), no memory limits set
- **Tools**: conda envs with pinned versions (fastp 0.23.4, STAR 2.7.7a,
  samtools 1.13/1.15, subread 2.0.1, salmon 1.10.3, suppa 2.3, perl 5.32.1,
  rMATS 4.3.0, MAJIQ 2.5, SplAdder 3.1.1; conda-forge + bioconda) — the 8
  upstream `envs/*.yaml` files, with `envs/SUPPA2.yaml` additionally pinning
  `perl=5.32.1` (used by `format_suppa_fields`) and exact `python=3.8.20`;
  `MAJIQ.yaml`'s pip line installs OncoHarmony-Network's `majiq_academic`
  fork (upstream tag `v2.5`, not on PyPI; pinned to commit `7612a7f`) and
  `envs/spladder.yaml` installs SplAdder from its `v3.1.1` tag pinned to
  commit `65ceec8` (see Deviations); conda or mamba at runtime.

## Usage

```bash
# 1. put paired reads at <reads_dir>/<sample>_1.fastq.gz / <sample>_2.fastq.gz
#    and list samples in the [[sample_groups]] block of main.oxoflow
#    (see test/fixtures/raw for the expected layout)
# 2. edit the [config] reference and data paths in main.oxoflow
#    (the [[references]] auto-build paths follow those config keys)
# 3. preview the plan (shipped fixtures are 75 bp: add --arg read_len=75,
#    or use the shipped flags with: $(cat test/fixtures/fixture.args))
oxo-flow dry-run main.oxoflow
# 4. run (conda envs are created on first use)
oxo-flow run main.oxoflow -j 16
```

Fixture smoke test shipped with this repo (75 bp synthetic reads and
`test/fixtures/reference/` kit):

```bash
oxo-flow dry-run main.oxoflow --arg read_len=75
```

Primary outputs:

```text
{align_out_dir}/aligned/{sample}/{sample}_Aligned.sortedByCoord.out.bam(.bai)
{align_out_dir}/aligned/{sample}/{sample}_featureCounts.txt
{as_out_dir}/{sample}/rmats/       {as_out_dir}/{sample}/majiq/
{as_out_dir}/{sample}/suppa2/      {as_out_dir}/{sample}/spladder/
```

## Fidelity

| Upstream rule | oxo-flow rule | Tool (version) | Notes |
|---|---|---|---|
| fastp_qc | `alignment::fastp_qc` | fastp 0.23.4 | identical command; input layout from `[[sample_groups]]` + `reads_dir` instead of samples.tsv |
| star_align | `alignment::star_align` | STAR 2.7.7a | identical command; `params.prefix` inlined; `--limitBAMsortRAM` differs — upstream hardcodes 39050942993 (~36 G), the port defaults `star_limit_bam_sort_ram = 0` → machine-effective memory (see Deviations) |
| sort_bam | `alignment::sort_bam` | samtools 1.15 | same sort; `-@ {effective_threads}` + `-m 512M` cap added (upstream `-@ 8` with sort's default 768 MB/thread buffer over-allocated the live box — see Deviations) |
| index_bam | `alignment::index_bam` | samtools 1.15 | identical command |
| featurecounts | `alignment::featurecounts` | subread 2.0.1 | same command plus explicit `-s`; `featurecounts_strand` defaults to auto (derived from `strandness`: fr-firststrand→2, fr-secondstrand→1, fr-unstranded→0), explicit 0/1/2 overrides (see Deviations) |
| salmon_quant | `as_calling::salmon_quant` | salmon 1.10.3 | identical command; `-l` from explicit `salmon_library_type` (upstream derives it from `strandness` in tcasia_config.py) |
| select_suppa_fields | `as_calling::select_suppa_fields` | suppa 2.3 | identical command |
| format_suppa_fields | `as_calling::format_suppa_fields` | suppa 2.3 | exact upstream perl expression, byte-equivalent on GENCODE-style transcript IDs (see Deviations) |
| suppa_run | `as_calling::suppa_run` | suppa 2.3 | identical command; output prefix inlined |
| rmats_create_input | `as_calling::rmats_create_input` | rMATS 4.3.0 | identical command |
| rmats_run | `as_calling::rmats_run` | rMATS 4.3.0 | identical command; `--od` directory declared as the rule output |
| majiq_create_ini | `as_calling::majiq_create_ini` | MAJIQ 2.5 | identical printf; `bam_dir`/`bam_stem` params inlined |
| majiq_build | `as_calling::majiq_build` | MAJIQ 2.5 | identical command |
| majiq_psi | `as_calling::majiq_psi` | MAJIQ 2.5 | identical command |
| voila_modulize | `as_calling::voila_modulize` | MAJIQ 2.5 (Voila) | identical command; `modulized/` directory declared as the rule output |
| voila_tsv | `as_calling::voila_tsv` | MAJIQ 2.5 (Voila) | identical command |
| spladder_run | `as_calling::spladder_run` | SplAdder 3.1.1 | identical command; output directory declared as the rule output |
| rule all | — (DAG targets) | — | every output above is a default target of the single chained DAG |

Deviations from upstream defaults, all recorded here:

- **Sample sheet**: upstream reads per-sample fastq paths from a TSV
  (`sample_id/fastq_1/fastq_2`); the port uses `[[sample_groups]]` plus the
  `reads_dir/{sample}_1.fastq.gz` / `{sample}_2.fastq.gz` layout.
- **One workflow file, one DAG**: the two upstream Snakefiles (+ the four
  `rules/snakefile_*` fragments) are `modules/alignment.oxoflow` +
  `modules/as_calling.oxoflow`, included from `main.oxoflow`; the two
  `config.yml` files merge into one `[config]`. Upstream `01 output_dir/aligned`
  and `02 bam_dir` are the single key `aligned_dir`, making the
  alignment → AS-calling chain structural.
- **Strandness-derived values are explicit config keys with consistency
  guards**: upstream computes `salmon_library_type`
  (`fr-firststrand→ISR`, `fr-secondstrand→ISF`, `fr-unstranded→IU`) and
  `majiq_strandness` (`fr-firststrand→reverse`, `fr-secondstrand→forward`,
  `fr-unstranded→none`) in `tcasia_config.py`; rMATS uses the `strandness`
  value directly (as upstream). The port keeps the two derived keys explicit
  in `[config]` and makes `salmon_quant` / `majiq_create_ini` fail closed if
  an explicit value contradicts `strandness` (so a changed `strandness`
  cannot silently mix strands). Tested for all three `strandness` values.
- **Helper scripts not ported**: `scripts/validate_config.py` and
  `scripts/read_length.sh` are user-facing helpers; oxo-flow validates
  config/inputs natively (`validate`, `dry-run`).
- **Threads only, no memory**: upstream declares threads per tool and no
  memory; the port mirrors that exactly.
- **Shell safety, strictness and rerun isolation**: upstream Snakemake
  quotes paths with `:q`; the port loads every `{input}`/`{output}`/
  `{config.*}`/`{sample}`/`{log}`/`{source}` placeholder through a
  single-quoted heredoc into shell variables, so paths with whitespace,
  quotes, `$()`, `;`, `&` or parentheses are data and never shell syntax.
  Every rule shell and reference builder starts with `set -euo pipefail`,
  clears its rule-scoped stale outputs before running, isolates tool scratch
  under a per-rule `mktemp -d` (`${TMPDIR:-/tmp}`, `trap` cleanup), and
  fails closed on missing/empty declared outputs. Reference builders build in
  fresh sibling scratch dirs and publish atomically after validating their
  sentinel. `rmats_extra` is whitespace-split into argv tokens without shell
  evaluation. All this is exercised by executed boundary-stub tests with
  adversarial paths and injected failures.
- **STAR BAM-sort RAM is machine-sized by default**: upstream hardcodes
  `--limitBAMsortRAM 39050942993` (~36 GB) in `star_align`. The port adds
  the config key `star_limit_bam_sort_ram` (default `0` = auto) and sizes
  the limit from the machine-effective memory (`{effective_memory_mb}`),
  so STAR adapts to small boxes; set it to a byte count to pin an exact
  value as upstream did. STAR temporary files use per-rule scratch via
  `--outTmpDir`.
- **samtools sort buffer cap and scratch**: `sort_bam` runs
  `samtools sort -@ {effective_threads} -m 512M -T <scratch>/sort` instead
  of upstream's plain `-@ 8` — sort's default 768 MB/thread buffer
  over-allocated the live box (`couldn't allocate memory for bam_mem`), and
  `-T` keeps temporary siblings out of shared cwd.
- **featureCounts strandness is explicit and auto-derived by default**:
  upstream invokes featureCounts without `-s` (behaves unstranded), which
  was internally inconsistent with the shipped `strandness = fr-firststrand`
  default (Salmon `ISR`, MAJIQ `reverse`). The port passes
  `-s "$fc_strand"`, where an empty `featurecounts_strand` (the shipped
  default) derives from `strandness`: `fr-firststrand→2`,
  `fr-secondstrand→1`, `fr-unstranded→0`. An explicit `0`, `1`, or `2`
  overrides the derivation; anything else (or an invalid `strandness`) fails
  closed before the tool runs. This is a deliberate scientific-correctness
  deviation from upstream's flag-less invocation.
- **Fixture read length override**: the shipped synthetic FASTQs are 75 bp,
  while `read_len` keeps upstream's `150` default for PE150 real data. Run
  the fixture kit with `--arg read_len=75` (`test/fixtures/fixture.args`,
  consumed by `test/run.sh`); set `read_len` to your actual read length for
  real data. rMATS (`--readLength`) and MAJIQ (`readlen=`) both use it.
- **Reference builders follow config keys and publish atomically**:
  `[[references]]` `source`/`output`/`build` paths are templated from
  `[config]` (`star_index_dir`, `genome_fasta`, `ref`, `gff`,
  `salmon_index`, `transcripts_fasta`, `suppa2_events`,
  `suppa2_events_prefix`), so pointing those keys at real data redirects the
  auto-builds too; the defaults stay the fixture kit. Each builder loads
  its paths through the quoted heredoc, builds in fresh sibling scratch,
  validates the sentinel/output, and only then atomically replaces the
  target (`suppa2_events` fails closed if no `*_strict.ioe` files are
  produced).
- **Git-sourced tool envs pinned by commit; SUPPA2 env now contains perl**:
  `envs/MAJIQ.yaml` installs OncoHarmony-Network's `majiq_academic` fork
  (upstream tag `v2.5`) and `envs/spladder.yaml` installs
  `ratschlab/spladder` (tag `v3.1.1`); both URLs pin the tag's commit SHA
  (`7612a7f481c648baba7468db6c275a49826319e5` and
  `65ceec839b9ff0cf96703c1605ee43667662f410`) rather than the mutable tag.
  `envs/SUPPA2.yaml` now pins its direct dependencies exactly
  (`python=3.8.20`, `salmon=1.10.3`, `suppa=2.3`) and adds `perl=5.32.1`
  because `format_suppa_fields` invokes perl (upstream relied on system
  perl); the spec's linux-64 closure solves with glibc 2.17 override.
  Other envs pin direct analytical deps exactly; the `pip` driver and
  SplAdder's native build toolchain (`make`, `gxx_linux-64`) are documented
  exceptions in `test/env_pin_audit.py`. Content-hash env names change when
  specs change, so affected envs rebuild once.
- **`--rerun` idempotency across every rule**: each rule clears its own
  declared outputs (and rule-scoped auxiliary state) before running,
  fail-closed under strict mode. `rmats_run` additionally clears its
  per-sample `work/rmats/{sample}.tmp` and `{sample}/rmats` output dir
  (rMATS reads every prep `.rmats` file under `--tmp`, so stale prep from an
  older `read_len` aborts the post step); `spladder_run` and
  `voila_modulize` clear their dedicated per-sample output dirs (SplAdder
  silently reuses existing pickles; Voila exits 1 if the dir already
  contains TSVs); `majiq_psi` clears stale PSI outputs; `salmon_quant`
  clears stale `quant.sf` and its `aux_info`/`logs` state; `star_align`
  clears its sample prefix files and uses fresh `--outTmpDir` scratch.
  Cleanup targets are sample-scoped and guarded against empty/root/home.
- **SUPPA2 field formatting regex**: `format_suppa_fields` uses the exact
  upstream perl expression
  (`/(\|.*\|)\t/; s/$1//g; s/\|//g; print`), so output is byte-identical
  on GENCODE-style transcript IDs and edge shapes. The earlier anchored
  non-greedy rewrite (`s/^\|.*?\|\t//`) is gone: it removed the tab and
  failed to reduce `ENST...|ENSG...|...|` to the first transcript ID when
  the ID did not start with `|`. Equivalence is regression-tested against
  the upstream one-liner on a fixture covering trailing-pipe, leading-pipe,
  no-pipe, multi-pipe and tabbed rows.
- **MAJIQ is license-gated**: upstream runs the MAJIQ chain unconditionally
  and fails without the academic license file. The port gates all five MAJIQ
  rules (`majiq_create_ini`, `majiq_build`, `majiq_psi`, `voila_modulize`,
  `voila_tsv`) on `run_majiq` — default `false`, so a fresh clone runs the
  rMATS/SUPPA2/SplAdder callers end-to-end; set `run_majiq = true` after
  placing the license at `majiq_license` (commands unchanged when enabled;
  the enabled branch is plan-checked and shell-tested with stubs).

## Source

Ported from **[OncoHarmony-Network/TCASIA_pipeline](https://github.com/OncoHarmony-Network/TCASIA_pipeline)**,
commit `06564ff19e7f5d952f5d98175ee6b5d86c08ec49` (main, MIT; no upstream
tags). Created 2026-08-15; this workflow **may lag upstream releases**.
Attribution in `NOTICE.md`.

## Test

```bash
bash test/run.sh   # offline acceptance suite, exits 0 (set OXO=/path/to/oxo-flow if not on PATH)
```

The suite has three layers, all offline:

- **Static / config**: fixture FASTQ-length and sample-group guards; `validate`,
  `lint`, `dry-run` (default, fixture override, gated MAJIQ, explicit
  `featurecounts_strand` override), `debug` placeholder checks;
  `test/static_audit.py` (strict mode, quoted-heredoc placeholder guard, stale
  clearing, `rm -rf` safety, config-knob wiring, container sweep) and
  `test/env_pin_audit.py` (exact direct pins, commit-pinned git sources,
  required tools such as perl in SUPPA2).
- **Executed boundary-stub shells**: `test/boundary_alignment.py`,
  `test/boundary_as_calling.py`, `test/strand_knobs.py`,
  `test/boundary_quoting.py` render the real expanded rule shells via
  `oxo-flow debug` and execute them under `bash` with deterministic stub tools
  on `PATH`. They exercise every one of the 17 rules and all 3 reference
  builders: argument/numeric assertions, stale/rerun cleanup (verified absent
  at tool boundary), tool-failure injection, exit-0-without-output rejection,
  per-rule scratch cleanup, all `strandness` values and explicit
  `featurecounts_strand` overrides, MAJIQ gating (`run_majiq` off/on), paths
  and sample IDs containing spaces, quotes, `$()`, `;`, `&`, parentheses (no
  injected commands executed), and `rmats_extra` token splitting.
- **Mutation sensitivity**: `test/boundary_mutations.py` reverts/removes seven
  guards (strict mode, quoted interpolation, upstream perl regex, stale
  cleanup, strand mapping, output validation, `read_len` wiring) and verifies
  each mutation is caught.

Not executed by CI: real conda environment creation / real tool invocations
on data and a full `oxo-flow run` end-to-end (needs the pinned conda envs and
reference data; the live fleet bench performs those). CI pins oxo-flow
v0.36.1 by versioned release asset and SHA-256 and runs these offline layers,
so tool-level behaviour is verified by deterministic stubs and is labeled as
such; live verification of real tools remains the bench's job.

## License

Apache-2.0. Copyright (c) 2026 oxo-flow-community.

## Community

https://oxo-flow-community.github.io/
