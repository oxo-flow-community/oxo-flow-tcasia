# oxo-flow-tcasia — Paired-end RNA-seq alignment and four-caller alternative-splicing analysis

<!-- oxo-flow-badges:start -->
[![oxo-flow](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/oxo-flow-community/oxo-flow-community.github.io/status/badges/oxo-flow-tcasia-rating.json&cacheSeconds=300)](https://oxo-flow-community.github.io/status/)
[![live](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/oxo-flow-community/oxo-flow-community.github.io/status/badges/oxo-flow-tcasia-live.json&cacheSeconds=300)](https://oxo-flow-community.github.io/status/)
[![upstream](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/oxo-flow-community/oxo-flow-community.github.io/status/badges/oxo-flow-tcasia-upstream.json&cacheSeconds=300)](https://oxo-flow-community.github.io/status/)
<!-- oxo-flow-badges:end -->

[![CI](https://github.com/oxo-flow-community/oxo-flow-tcasia/actions/workflows/ci.yml/badge.svg)](https://github.com/oxo-flow-community/oxo-flow-tcasia/actions/workflows/ci.yml)

> ⇄ Official port of [`OncoHarmony-Network/TCASIA_pipeline`](https://github.com/OncoHarmony-Network/TCASIA_pipeline) @ `06564ff1`
> — same tools, same versions, same commands. Part of the
> [oxo-flow-community catalog](https://oxo-flow-community.github.io/).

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
Release binary (recommended):

```bash
curl -fL -o oxo-flow.tar.gz \
  https://github.com/Traitome/oxo-flow/releases/latest/download/oxo-flow-latest-x86_64-unknown-linux-gnu.tar.gz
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
  samtools 1.13/1.15, subread 2.0.1, salmon 1.10.3, suppa 2.3, rMATS 4.3.0,
  MAJIQ 2.5, SplAdder 3.1.1; conda-forge + bioconda) — the 8 upstream
  `envs/*.yaml` files, except `MAJIQ.yaml`'s pip line (see below:
  `majiq==2.5` is not on PyPI, installed from OncoHarmony-Network's
  `majiq_academic` fork at tag `v2.5`, pinned to commit `7612a7f`); conda
  or mamba at runtime. `envs/spladder.yaml` installs SplAdder from its
  `v3.1.1` tag pinned to commit `65ceec8` (see Deviations).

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
| featurecounts | `alignment::featurecounts` | subread 2.0.1 | identical command plus explicit `-s {config.featurecounts_strand}`; default `featurecounts_strand = 0` (featureCounts' unstranded default, same counts as upstream's flag-less command); set 2 (fr-firststrand/dUTP) or 1 (fr-secondstrand/forward) to opt in |
| salmon_quant | `as_calling::salmon_quant` | salmon 1.10.3 | identical command; `-l` from explicit `salmon_library_type` (upstream derives it from `strandness` in tcasia_config.py) |
| select_suppa_fields | `as_calling::select_suppa_fields` | suppa 2.3 | identical command |
| format_suppa_fields | `as_calling::format_suppa_fields` | suppa 2.3 | equivalent perl one-liner (anchored rewrite of the upstream regex; same output — see Deviations) |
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
- **Strandness-derived values are explicit config keys**: upstream
  computes `salmon_library_type` (`fr-firststrand→ISR`, `fr-secondstrand→ISF`,
  `fr-unstranded→IU`) and `majiq_strandness` (`fr-firststrand→reverse`,
  `fr-secondstrand→forward`, `fr-unstranded→none`) in `tcasia_config.py`;
  rMATS uses the `strandness` value directly (as upstream). Change `strandness`
  **and** the two derived keys together.
- **Helper scripts not ported**: `scripts/validate_config.py` and
  `scripts/read_length.sh` are user-facing helpers; oxo-flow validates
  config/inputs natively (`validate`, `dry-run`).
- **Threads only, no memory**: upstream declares threads per tool and no
  memory; the port mirrors that exactly.
- **STAR BAM-sort RAM is machine-sized by default**: upstream hardcodes
  `--limitBAMsortRAM 39050942993` (~36 GB) in `star_align`. The port adds
  the config key `star_limit_bam_sort_ram` (default `0` = auto) and sizes
  the limit from the machine-effective memory (`{effective_memory_mb}`),
  so STAR adapts to small boxes; set it to a byte count to pin an exact
  value as upstream did.
- **samtools sort buffer cap**: `sort_bam` runs
  `samtools sort -@ {effective_threads} -m 512M` instead of upstream's
  plain `-@ 8` — sort's default 768 MB/thread buffer over-allocated the
  live box (`couldn't allocate memory for bam_mem`).
- **featureCounts strandness is explicit and opt-in**: upstream invokes
  featureCounts without `-s` (unstranded default). The port adds
  `featurecounts_strand` (default `0` = unstranded, identical counts to
  upstream) and passes `-s {config.featurecounts_strand}`. Set `2` for
  fr-firststrand/dUTP or `1` for fr-secondstrand/forward when your library
  is stranded; keep `strandness`, `salmon_library_type` and
  `majiq_strandness` consistent with it.
- **Fixture read length override**: the shipped synthetic FASTQs are 75 bp,
  while `read_len` keeps upstream's `150` default for PE150 real data. Run
  the fixture kit with `--arg read_len=75` (`test/fixtures/fixture.args`,
  consumed by `test/run.sh`); set `read_len` to your actual read length for
  real data. rMATS (`--readLength`) and MAJIQ (`readlen=`) both use it.
- **Reference builders follow config keys**: `[[references]]`
  `source`/`output`/`build` paths are templated from `[config]`
  (`star_index_dir`, `genome_fasta`, `ref`, `gff`, `salmon_index`,
  `transcripts_fasta`, `suppa2_events`, `suppa2_events_prefix`), so pointing
  those keys at real data redirects the auto-builds too; the defaults stay
  the fixture kit.
- **Git-sourced tool envs pinned by commit**: `envs/MAJIQ.yaml` installs
  OncoHarmony-Network's `majiq_academic` fork (upstream tag `v2.5`) and
  `envs/spladder.yaml` installs `ratschlab/spladder` (tag `v3.1.1`); both
  URLs pin the tag's commit SHA (`7612a7f481c648baba7468db6c275a49826319e5`
  and `65ceec839b9ff0cf96703c1605ee43667662f410`) rather than the mutable
  tag. The installed content is the same; the content-hash env name changes
  because the spec text changed, so the two envs rebuild once.
- **`--rerun` idempotency**: `rmats_run` clears its per-sample
  `work/rmats/{sample}.tmp` and `{sample}/rmats` output dir before running
  (rMATS reads every prep `.rmats` file under `--tmp`, so stale prep from an
  older `read_len` aborts the post step). `spladder_run` and
  `voila_modulize` clear their dedicated per-sample output dirs (SplAdder
  silently reuses existing pickles; Voila exits 1 if the dir already
  contains TSVs), and `majiq_psi` clears its stale PSI outputs. Cleanup is
  `&&`-chained and sample-scoped, so a failed cleanup stops the rule.
- **SUPPA2 field formatting regex**: `format_suppa_fields` is the same
  transformation as the upstream one-liner, written as an anchored regex
  (`s/^\|.*?\|\t//` instead of upstream's capture-and-delete `s/$1//g`);
  output is identical for the quant.sf-derived input shape.
- **MAJIQ is license-gated**: upstream runs the MAJIQ chain unconditionally
  and fails without the academic license file. The port gates all five MAJIQ
  rules (`majiq_create_ini`, `majiq_build`, `majiq_psi`, `voila_modulize`,
  `voila_tsv`) on `run_majiq` — default `false`, so a fresh clone runs the
  rMATS/SUPPA2/SplAdder callers end-to-end; set `run_majiq = true` after
  placing the license at `majiq_license` (commands unchanged when enabled).

## Source

Ported from **[OncoHarmony-Network/TCASIA_pipeline](https://github.com/OncoHarmony-Network/TCASIA_pipeline)**,
commit `06564ff19e7f5d952f5d98175ee6b5d86c08ec49` (main, MIT; no upstream
tags). Created 2026-08-15; this workflow **may lag upstream releases**.
Attribution in `NOTICE.md`.

## Test

```bash
bash test/run.sh   # offline guards + validate + lint + dry-run, exits 0
```

## License

Apache-2.0. Copyright (c) 2026 oxo-flow-community.

## Community

https://oxo-flow-community.github.io/
