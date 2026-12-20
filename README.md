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
  When the STAR index is auto-built, `--sjdbOverhang` is `read_len - 1`
  (149 by default, 74 with the fixture override) and
  `--genomeSAindexNbases` is scaled from the FASTA length
  (`max(1, min(14, int(log2(genome_length)/2 - 1)))`); both values are
  validated in the generated `genomeParameters.txt`. `read_len` is a
  canonical base-10 integer >= 2: leading zeros (`075`, `010`, `08`) and
  non-integer/negative values are rejected fail-closed, and the same
  validation runs in rMATS and MAJIQ consumers.
- **Compute**: up to 10 threads per rule (STAR/rMATS); `star_align` and the
  STAR index builder declare 40G memory (human STAR index/alignment scale),
  other rules remain threads-only like upstream.
- **Tools**: conda envs with locked versions (fastp 0.23.4, STAR 2.7.7a,
  samtools 1.13/1.15.1, subread 2.0.1, salmon 1.10.3, suppa 2.3, perl 5.32.1,
  rMATS 4.3.0, MAJIQ 2.5, SplAdder 3.1.1; conda-forge + bioconda) — the 8
  runtime specifications are `envs/*.lock.yml`, each pinning the complete
  conda closure as exact `channel::name=version=build` entries. MAJIQ and
  SplAdder lockfiles additionally pin the complete external pip dependency
  closure (`name==version`) and the commit-pinned git source: MAJIQ installs
  OncoHarmony-Network's `majiq_academic` fork (upstream tag `v2.5`, not on
  PyPI; commit `7612a7f`) and SplAdder comes from its `v3.1.1` tag (commit
  `65ceec8`). Direct-pin audit sources live in `envs/upstream/*.yaml`;
  `envs/closure-manifest.json` records the exact package sets and source
  hashes, and `test/check_env_locks.py` requires exact equality. Conda or
  mamba at runtime; see Deviations.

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
| star_align | `alignment::star_align` | STAR 2.7.7a | identical command; `params.prefix` inlined; declares `threads=10, memory=40G`; `--limitBAMsortRAM` differs — upstream hardcodes 39050942993 (~36 G), the port defaults `star_limit_bam_sort_ram = 0` → effective declared memory, clamped to the host (see Deviations) |
| sort_bam | `alignment::sort_bam` | samtools 1.15.1 | same sort; `-@ {effective_threads}` + `-m 512M` cap added (upstream `-@ 8` with sort's default 768 MB/thread buffer over-allocated the live box — see Deviations) |
| index_bam | `alignment::index_bam` | samtools 1.15.1 | identical command |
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
- **STAR memory and index-parameter scaling**: upstream declares threads per
  tool and no memory; the port declares `memory = "40G"` on both
  `alignment::star_align` and the `star_index_dir` builder so a scheduler
  reserves human STAR-index/alignment memory, while the remaining rules stay
  threads-only like upstream. The auto-built STAR index now passes
  `--sjdbOverhang $((read_len - 1))` and computes
  `--genomeSAindexNbases` from the genome FASTA
  (`max(1, min(14, int(log2(length)/2 - 1)))`, so the 2500 bp fixture uses 4
  instead of STAR's default 14). `read_len` must be a canonical base-10
  integer >= 2: leading zeros are rejected fail-closed and all
  arithmetic uses `10#` base-10 normalization, avoiding bash octal hazards
  (`075`, `08`); rMATS and MAJIQ validate the same value. Both generated
  parameters are validated against `genomeParameters.txt`. This removes the
  default-100 overhang loss for 150 bp reads and the small-genome index
  failure.
- **Shell safety, strictness and rerun isolation**: upstream Snakemake
  quotes paths with `:q`; rule shells load every `{input}`/`{output}`/
  `{config.*}`/`{sample}`/`{log}` placeholder through a single-quoted
  heredoc into shell variables, so paths with whitespace, quotes, `$()`,
  `;`, `&` or parentheses are data and never shell syntax. Reference
  builders load raw `{config.*}` paths the same way (never the engine
  `{source}` token, which oxo-flow v0.36.1 shell-quotes and would be captured
  literally inside a quoted heredoc). Every rule shell and reference builder
  starts with `set -euo pipefail`; rules clear rule-scoped stale outputs
  before running, isolate tool scratch under a per-rule `mktemp -d`
  (`${TMPDIR:-/tmp}`, `trap` cleanup), and fail closed on missing/empty
  declared outputs. Reference builders build in fresh sibling scratch dirs,
  validate their sentinel/output, then publish via a same-filesystem rename
  swap (any old target is moved into scratch and restored if publishing the
  new build fails; scratch removal on exit deletes the old copy). This is a
  backup/restore swap, not an atomic cross-crash transaction. `rmats_extra`
  is whitespace-split into argv tokens without shell evaluation. All this is
  exercised by engine-level and executed boundary-stub tests with adversarial
  paths and injected failures.
- **STAR BAM-sort RAM is sized from declared/effective memory by default**:
  upstream hardcodes `--limitBAMsortRAM 39050942993` (~36 GB) in `star_align`.
  The port declares `memory = "40G"` for `star_align`, adds the config key
  `star_limit_bam_sort_ram` (default `0` = auto), and sizes the limit from
  the effective memory (`{effective_memory_mb}` — 40G declared, clamped to
  the host); set it to a canonical base-10 byte count to pin an exact value
  as upstream did (leading zeros are rejected before bash arithmetic).
  STAR temporary files use per-rule scratch via `--outTmpDir`.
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
  real data. rMATS (`--readLength`), MAJIQ (`readlen=`) and the auto-built
  STAR index (`--sjdbOverhang read_len - 1`) all use it.
- **Reference builders follow config keys and publish via backup/restore
  swap**: `[[references]]` `source`/`output`/`build` paths are templated
  from `[config]` (`star_index_dir`, `genome_fasta`, `ref`, `gff`,
  `salmon_index`, `transcripts_fasta`, `suppa2_events`,
  `suppa2_events_prefix`), so pointing those keys at real data redirects the
  auto-builds too; the defaults stay the fixture kit. Each builder loads raw
  `{config.*}` paths through the quoted heredoc (not engine-quoted
  `{source}`), builds in fresh sibling scratch, validates the sentinel or
  event files, and publishes via `mv` from scratch; an existing target is
  first moved into scratch and restored if the new move fails. The STAR
  builder additionally validates `read_len` and checks that
  `genomeParameters.txt` records the requested `sjdbOverhang` and
  `genomeSAindexNbases` before publishing. Old target contents therefore
  remain until the replacement is installed, but the swap is not an atomic
  crash-proof transaction (`suppa2_events` clears stale event files and fails
  closed if no `*_strict.ioe` files are produced).
- **Full exact runtime environment closures with commit-pinned git sources**:
  the 8 runtime specifications are `envs/*.lock.yml`; each pins the complete
  conda closure as exact `channel::name=version=build` entries
  (conda-forge/bioconda, linux-64), and MAJIQ/SplAdder locks additionally pin
  the complete external pip dependency closure as exact `name==version`
  pins plus the commit-pinned git source. The direct-pin audit sources live
  in `envs/upstream/*.yaml`: `envs/upstream/SUPPA2.yaml` pins
  `python=3.8.20`, `salmon=1.10.3`, `suppa=2.3`, `perl=5.32.1` (perl is
  invoked by `format_suppa_fields`; upstream relied on system perl);
  `envs/upstream/ega.yaml` pins `star=2.7.7a`, `samtools=1.13`,
  `python=3.8.12` (the last 3.8 build whose ncurses 6.2/zlib 1.2 closure
  co-solves with samtools 1.13 on linux-64 glibc 2.17);
  `envs/upstream/MAJIQ.yaml` pins `python=3.10.14`, `htslib=1.19.1`,
  `numpy=1.26.4`, `setuptools=75.8.2`, `pip=24.0` and installs the
  OncoHarmony-Network `majiq_academic` fork (tag v2.5, commit
  `7612a7f481c648baba7468db6c275a49826319e5`); `envs/upstream/rmats.yaml`
  pins `rmats=4.3.0`, `python=3.10.14`, `numpy=1.26.4`;
  `envs/upstream/samtools1.yaml` pins `samtools=1.15.1`;
  `envs/upstream/spladder.yaml` pins `python=3.10.14`, `pip=24.0`,
  `make=4.3`, `gxx_linux-64=11.4.0` and installs `ratschlab/spladder` (tag
  v3.1.1, commit `65ceec839b9ff0cf96703c1605ee43667662f410`);
  fastp/subread pins are in `envs/upstream/fastp.yaml` and `subread.yaml`.
  `test/env_pin_audit.py` parses the source specs against an explicit
  expected map plus the genuine 2-component allowlist
  (`suppa=2.3`, `samtools=1.13`, `make=4.3`, `pip=24.0`) and verifies git
  commits and required tool packages; `envs/closure-manifest.json` records
  each lock's exact conda package set, exact pip pins, git sources and
  source sha256. `test/check_env_locks.py` requires exact set equality (so
  deletion, addition, unpin, source-hash and git-commit drift all fail) and
  offers `--solve` live conda re-solves. Content-hash env names change when
  specs change, so affected envs rebuild once.
- **`--rerun` idempotency across every rule**: each rule clears its own
  declared outputs (and rule-scoped auxiliary state) before running,
  fail-closed under strict mode. `rmats_run` additionally clears its
  per-sample `work/rmats/{sample}.tmp` and `{sample}/rmats` output dir
  (rMATS reads every prep `.rmats` file under `--tmp`, so stale prep from an
  older `read_len` aborts the post step); `spladder_run` and
  `voila_modulize` clear their dedicated per-sample output dirs (SplAdder
  silently reuses existing pickles; Voila exits 1 if the dir already
  contains TSVs); `spladder_run` also copies the reference GTF into per-rule
  scratch before invoking SplAdder, because SplAdder writes/reuses
  `<annotation>.pickle` beside the annotation path (shared references are
  never modified and stale cross-env pickles are ignored);
  `majiq_psi` clears stale PSI outputs; `salmon_quant`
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

The suite has four layers, all offline:

- **Static / config**: fixture FASTQ-length and sample-group guards; `validate`,
  `lint`, `dry-run` (default, fixture override, gated MAJIQ, explicit
  `featurecounts_strand` override), and default `debug` placeholder checks
  (v0.36.1 `debug` takes no `--arg`; config variants are rendered in temp
  copies by the Python tests). `test/static_audit.py` checks strict mode,
  quoted-heredoc interpolation (and rejects engine-quoted `{source}` inside a
  quoted heredoc), rule stale clearing, `rm -rf` safety, comment-stripped
  config-knob wiring, container directives, STAR resource contract
  (`star_align` and `star_index_dir` memory/threads), STAR index parameter
  wiring, and base-10 numeric guards (`10#$read_len`/`10#$limit_cfg`,
  leading-zero rejection). `test/env_pin_audit.py` parses actual dependency entries from
  `envs/upstream/*.yaml`, enforces exact `name=version` pins against an
  explicit expected map plus a genuine 2-component allowlist (`suppa=2.3`,
  `samtools=1.13`, `make=4.3`, `pip=24.0`), verifies commit-pinned git pip
  sources and required tool packages (including perl in SUPPA2) from parsed
  dependencies — comments and env names are ignored. `test/check_env_locks.py`
  audits all 8 runtime `envs/*.lock.yml` files: exact conda
  `channel::name=version=build` closure, exact pip pins and git commits,
  source hashes, and exact equality with `envs/closure-manifest.json`
  (with optional live `--solve` re-solves).
- **Engine-level `oxo-flow run`**: `test/engine_run_test.py` invokes the real
  oxo-flow v0.36.1 `run` on temporary repo copies whose conda environment
  blocks are removed (so rules run in the bare system shell with deterministic
  stubs on `PATH`; shells and reference builds are unchanged). It executes the
  default fixture end-to-end (all 34 rule instances + 3 reference builders),
  asserts raw unquoted reference argv paths and valid sentinels/events, runs
  STAR index builds with default `read_len=150` (`--sjdbOverhang 149`,
  `--genomeSAindexNbases 4`) and fixture `read_len=75`
  (`--sjdbOverhang 74`) checking `genomeParameters.txt`, rejects
  zero-padded/non-canonical/invalid `read_len` (`075`, `010`, `08`, `0`,
  `-1`, `abc`, `1`) before STAR, runs
  adversarial config paths (spaces, single quote, `$()`, `;`, `&`,
  parentheses) through references and all 17 rules, and injects 3 reference
  failures (missing sentinel / zero event files) to assert fail-closed
  behavior. The engine's wildcard guard restricts sample IDs to
  `^[A-Za-z0-9._/-]+$`, so sample-ID metacharacters are covered by the
  shell-level tests below.
- **Executed boundary-stub shells**: `test/boundary_alignment.py`,
  `test/boundary_as_calling.py`, `test/strand_knobs.py`,
  `test/boundary_quoting.py` render the real expanded rule shells via
  `oxo-flow debug` and execute them under `bash` with deterministic stub tools
  on `PATH`. They exercise all 17 rules: argument/numeric assertions,
  stale/rerun cleanup (verified absent at tool boundary), tool-failure
  injection, exit-0-without-output rejection, per-rule scratch cleanup, all
  `strandness` values and explicit `featurecounts_strand` overrides, MAJIQ
  gating (`run_majiq` off/on), STAR explicit/auto BAM-sort RAM and the
  resource contract that declared `memory` feeds `{effective_memory_mb}`,
  zero-padded `star_limit_bam_sort_ram` rejection, rMATS/MAJIQ `read_len`
  validation (`075`/`010`/`08`/`0`/`-1`/`abc`/`1`), paths and sample IDs
  containing spaces, quotes, `$()`, `;`, `&`, parentheses (no injected
  commands executed), and `rmats_extra` token splitting/formatted SUPPA
  byte-equivalence.
- **Mutation sensitivity**: `test/boundary_mutations.py` catches 12 mutation
  groups (24 cases): strict mode, quoted interpolation, upstream perl regex,
  stale cleanup, strand mapping, output validation, `read_len` wiring,
  `{source}`-inside-heredoc reference regression (static audit + real engine
  run), STAR memory resource contract, STAR index overhang/SA-index flags
  individually, `read_len` guard, and octal-regression mutations, env-pin
  mutations removing `perl=5.32.1` or weakening `python=3.8.20→3.8`, and 8
  exact-closure mutations (conda/pip deletion/addition, unpin, source hash,
  manifest, git commit).

Not executed by CI/local tests: real conda environment creation, real tool
invocations on data, and an `oxo-flow run` with real conda envs. The engine
run test uses stubs with env blocks stripped; live verification of real tools
remains the bench's job after merge.

Known limitations: (a) line-oriented heredoc capture cannot represent paths
containing embedded newlines; (b) reference index builds keep a sibling
scratch copy while building and hold the old target in scratch until success,
so they need roughly 2x temporary space on that filesystem; (c) the
backup/rename swap is not atomic across a process crash; (d) lint reports 0
errors and 18 warnings: 1 W005 (`as_calling::rmats_run` >8 threads, no
memory declaration — upstream declares no rMATS memory) and 17 W023
shell-idiom warnings from `dirname`/`mktemp`/`find` command substitution and
guarded `rm -rf` cleanup, plus 7 info W007 leaf-rule notices; all W016
lockfile notices are gone because every runtime env is an `envs/*.lock.yml`;
(e) MAJIQ/SplAdder git sources are installed by pip from commit-pinned URLs
and all runtime plus declared build dependencies are exact-pinned in their
lockfiles, but pip's default PEP 517 build isolation still resolves the
upstream build-system requirements in a temporary build environment rather
than reading the installed pins (MAJIQ's pyproject pins Cython 0.29.32;
SplAdder's setup_requires needs pytest-runner).

## License

Apache-2.0. Copyright (c) 2026 oxo-flow-community.

## Community

https://oxo-flow-community.github.io/
