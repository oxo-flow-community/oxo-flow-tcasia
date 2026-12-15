#!/usr/bin/env bash
# Acceptance test for the oxo-flow-tcasia port.
# Usage: bash test/run.sh            (uses ./main.oxoflow)
set -euo pipefail
cd "$(dirname "$0")/.."
OXO=${OXO:-oxo-flow}

TMP=$(mktemp -d "${TMPDIR:-/tmp}/oxo-tcasia-test.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

cfg_value() {
  awk -v key="$1" '
    $0 ~ "^[[:space:]]*" key "[[:space:]]*=" {
      v = $0
      sub("^[[:space:]]*" key "[[:space:]]*=[[:space:]]*", "", v)
      if (substr(v, 1, 1) == "\"") {
        sub(/^"/, "", v); sub(/".*$/, "", v)
      } else {
        sub(/[[:space:]]*#.*$/, "", v); sub(/[[:space:]]+$/, "", v)
      }
      print v; exit
    }' main.oxoflow
}

echo "==> offline fixture/config guards"
fixture_len=""
for fq in test/fixtures/raw/*_1.fastq.gz test/fixtures/raw/*_2.fastq.gz; do
  [ -f "$fq" ] || fail "missing fixture FASTQ: $fq"
  len=$(gzip -dc "$fq" | awk 'NR==2 { print length($0); exit }')
  [ -n "$len" ] || fail "cannot read first record length from $fq"
  if [ -z "$fixture_len" ]; then fixture_len=$len; fi
  [ "$len" = "$fixture_len" ] || fail "$fq read length $len != $fixture_len bp (paired fixtures)"
done
[ -n "$fixture_len" ] || fail "no fixture FASTQs found under test/fixtures/raw"

# Every sample listed in [[sample_groups]] must have both fixture mates.
samples_line=$(grep -E '^[[:space:]]*samples[[:space:]]*=' main.oxoflow | head -n1 || true)
[ -n "$samples_line" ] || fail "no [[sample_groups]] samples line in main.oxoflow"
for sample in $(printf '%s\n' "$samples_line" | grep -oE '"[^"]+"' | tr -d '"'); do
  for mate in 1 2; do
    [ -f "test/fixtures/raw/${sample}_${mate}.fastq.gz" ] || fail "missing fixture FASTQ for sample $sample mate $mate"
  done
done

fixture_override=$(awk '{ for (i=1; i<NF; i++) if ($i=="--arg" && $(i+1) ~ /^read_len=/) { sub(/^read_len=/,"",$(i+1)); print $(i+1); exit } }' test/fixtures/fixture.args 2>/dev/null || true)
[ -n "$fixture_override" ] || fail "test/fixtures/fixture.args must contain --arg read_len=<fixture read length>"
[ "$fixture_override" = "$fixture_len" ] || fail "fixture.args read_len=$fixture_override does not match fixture FASTQ length ${fixture_len}bp"
default_read_len=$(cfg_value read_len)
[ "$default_read_len" = "150" ] || fail "main.oxoflow read_len default is '$default_read_len' (expected upstream 150; fixture.args supplies $fixture_override)"
[ "$fixture_override" != "$default_read_len" ] || fail "fixture.args read_len equals default; expected a fixture-specific override"
grep -q -- "--arg read_len=$fixture_override" README.md || fail "README must document the fixture override --arg read_len=$fixture_override"

grep -q -- '--readLength {config.read_len}' modules/as_calling.oxoflow || fail "rmats_run must use {config.read_len}"
[ "$(grep -c '{config.read_len}' modules/as_calling.oxoflow)" -ge 2 ] || fail "MAJIQ readlen must also use {config.read_len}"

# Reference builders must derive source/output/build from [config] keys
# (no hardcoded fixture paths to edit separately).
for key in star_index_dir genome_fasta ref gff salmon_index transcripts_fasta suppa2_events suppa2_events_prefix; do
  [ -n "$(cfg_value "$key")" ] || fail "missing [config] key $key"
done
if awk '/^\[\[references\]\]/ { inref=1; next } /^\[\[/ { inref=0 } inref && /^[[:space:]]*(source|output|build)[[:space:]]*=/ && /test\/fixtures/ { bad=1 } END { exit bad }' main.oxoflow; then
  :
else
  fail "[[references]] still hardcodes test/fixtures paths; template them from {config.*}"
fi
if awk '/^\[\[references\]\]/ { inref=1; next } /^\[\[/ { inref=0 } inref && /^[[:space:]]*(source|output|build)[[:space:]]*=/ { line=$0; sub(/^[[:space:]]*(source|output|build)[[:space:]]*=[[:space:]]*/, "", line); if (line !~ /\{config\.[A-Za-z0-9_]+\}/) bad=1 } END { exit bad }' main.oxoflow; then
  :
else
  fail "every [[references]] source/output/build must reference a {config.*} key"
fi
for key in genome_fasta transcripts_fasta suppa2_events_prefix; do
  grep -q -- "$key" README.md || fail "README must document reference config key $key"
done

fc_strand=$(cfg_value featurecounts_strand)
[ "$fc_strand" = "0" ] || fail "featurecounts_strand default is '$fc_strand' (must stay 0 = upstream unstranded behavior)"
grep -q -- '-s {config.featurecounts_strand}' modules/alignment.oxoflow || fail "featurecounts rule must pass -s {config.featurecounts_strand}"

# Git pip dependencies must be pinned to full commit SHAs, not mutable tags.
grep -qE 'git\+https://github\.com/OncoHarmony-Network/majiq_academic@[0-9a-f]{40}[[:space:]]*$' envs/MAJIQ.yaml || fail "envs/MAJIQ.yaml must pin majiq_academic to a full commit SHA"
grep -qE 'git\+https://github\.com/ratschlab/spladder@[0-9a-f]{40}[[:space:]]*$' envs/spladder.yaml || fail "envs/spladder.yaml must pin spladder to a full commit SHA"
if grep -RnE 'git\+https://[^[:space:]]+@(v[0-9]|main|master|dev)([[:space:]]|$)' envs/*.yaml >/dev/null; then
  fail "mutable git tag/branch found in envs pip requirements"
fi

# Metadata must stay coherent with the modules.
module_rules=$(grep -h '^\[\[rules\]\]' modules/*.oxoflow | wc -l | tr -d ' ')
meta_rules=$(sed -n 's/.*"rule_count"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' metadata.json | head -n1)
[ "$meta_rules" = "17" ] || fail "metadata.json rule_count is '$meta_rules' (expected 17)"
[ "$module_rules" = "$meta_rules" ] || fail "module rule count $module_rules != metadata.json rule_count $meta_rules"

# Rerun idempotency guards: stale per-sample temp/output state is cleared
# before the tools that reuse or refuse existing state, with fail-closed
# && chains (a failed cleanup/mkdir stops the rule instead of reusing stale
# dirs). All rm targets are sample-scoped under as_out_dir.
grep -qF 'rm -rf {config.as_out_dir}/work/rmats/{sample}.tmp {output[0]} && ' modules/as_calling.oxoflow || fail "rmats_run must clear its sample tmp and od dirs before running (fail-closed && chain)"
grep -qF -- '--tmp {config.as_out_dir}/work/rmats/{sample}.tmp' modules/as_calling.oxoflow || fail "rmats_run --tmp must use the cleaned per-sample tmp dir"
grep -qF -- '--od {output[0]}' modules/as_calling.oxoflow || fail "rmats_run --od must use the declared output dir"
[ "$(grep -cF 'rm -rf {output[0]} && ' modules/as_calling.oxoflow)" -ge 2 ] || fail "spladder_run and voila_modulize must clear their dedicated output dirs with fail-closed && chains"
grep -qF 'rm -f {output[0]} {output[1]} && ' modules/as_calling.oxoflow || fail "majiq_psi must clear its stale PSI outputs before running (fail-closed && chain)"
if grep -RnE 'rm -(rf|f).*\|\|[[:space:]]*true' modules/*.oxoflow >/dev/null; then
  fail "cleanup must not mask failures with || true"
fi
if grep -RnE 'rm -rf[[:space:]]+([/~]|\.\.)' modules/*.oxoflow >/dev/null; then
  fail "unsafe rm -rf target (root/home/parent) in rule shell"
fi
if grep -RnE 'rm -(rf|f).*\$\(|rm -(rf|f).*`' modules/*.oxoflow >/dev/null; then
  fail "rm operands must not use command substitution"
fi
if grep -RnE 'rm[[:space:]]+-[a-zA-Z]*[rf]' modules/*.oxoflow | grep -v '&& ' >/dev/null; then
  fail "every rm cleanup must be &&-chained (fail closed if cleanup fails)"
fi

echo "==> validate"
"$OXO" validate main.oxoflow

echo "==> lint (warnings are acceptable, errors are not)"
"$OXO" lint main.oxoflow

echo "==> dry-run with default config"
# oxo-flow prints the plan to stderr; capture both streams
# Engine headline wording changed in oxo-flow 0.20.1 (Traitome/oxo-flow#432):
# the old "DAG: (dry-run) N rules would execute" became
# "Plan: would run: N | skip: M | completed: K". Accept either so CI passes
# with both the latest release and older pins.
"$OXO" dry-run main.oxoflow --samples first:1 > "$TMP/dry-default.txt" 2>&1
grep -qE "would (execute|run)" "$TMP/dry-default.txt" || { cat "$TMP/dry-default.txt"; fail "dry-run headline missing"; }
grep -qF -- "--readLength $default_read_len" "$TMP/dry-default.txt" || fail "default dry-run did not use read_len=$default_read_len for rMATS"
grep -qE 'featureCounts .*-s 0([[:space:]]|$)' "$TMP/dry-default.txt" || fail "default dry-run featureCounts did not pass -s 0"
if grep -q 'SCI-FEATURECOUNTS-STRAND' "$TMP/dry-default.txt"; then
  fail "featureCounts preflight still reports missing strandness flag with explicit -s 0"
fi
if grep -q '{config\.' "$TMP/dry-default.txt"; then fail "unexpanded {config.*} placeholder in default dry-run output"; fi

echo "==> dry-run with fixture override"
read -r -a FIXTURE_ARGS <<< "$(tr -d '\r' < test/fixtures/fixture.args)"
"$OXO" dry-run main.oxoflow --samples first:1 "${FIXTURE_ARGS[@]}" > "$TMP/dry-fixture.txt" 2>&1
grep -qE "would (execute|run)" "$TMP/dry-fixture.txt" || { cat "$TMP/dry-fixture.txt"; fail "fixture dry-run headline missing"; }
grep -qF -- "--readLength $fixture_len" "$TMP/dry-fixture.txt" || fail "fixture dry-run did not use --readLength $fixture_len"
grep -qE "readlen=%s.*' $fixture_len " "$TMP/dry-fixture.txt" || fail "fixture dry-run did not expand MAJIQ readlen=$fixture_len"
if grep -q '{config\.' "$TMP/dry-fixture.txt"; then fail "unexpanded {config.*} placeholder in fixture dry-run output"; fi

echo "==> dry-run rerun cleanup rendering (fail-closed, sample-scoped)"
grep -qF 'rm -rf results/as_calling/work/rmats/sample_01.tmp results/as_calling/sample_01/rmats && mkdir -p results/as_calling/work/rmats/sample_01.tmp results/as_calling/sample_01' "$TMP/dry-fixture.txt" || fail "fixture dry-run missing rMATS stale tmp/output cleanup before mkdir"
awk '/rm -rf results\/as_calling\/work\/rmats\/sample_01\.tmp/ { found=1; if ($0 !~ /&& rmats\.py .*--readLength 75 /) bad=1 } END { exit !(found && !bad) }' "$TMP/dry-fixture.txt" || fail "rMATS cleanup must be &&-chained into the read_len=75 rmats.py run"
grep -qF 'rm -rf results/as_calling/sample_01/spladder && mkdir -p results/as_calling/sample_01/spladder' "$TMP/dry-fixture.txt" || fail "fixture dry-run missing SplAdder output dir cleanup before mkdir/build"
grep -qF 'rm -rf results/as_calling/sample_01/majiq/modulized && voila' "$TMP/dry-fixture.txt" || fail "fixture dry-run missing Voila modulize output dir cleanup before run"
grep -qF 'rm -f results/as_calling/sample_01/majiq/sample_01.psi.tsv results/as_calling/sample_01/majiq/sample_01.psi.voila && majiq' "$TMP/dry-fixture.txt" || fail "fixture dry-run missing MAJIQ PSI stale-output cleanup before run"

echo "==> dry-run with opt-in featureCounts strand"
"$OXO" dry-run main.oxoflow --samples first:1 --arg read_len="$fixture_len" --arg featurecounts_strand=2 > "$TMP/dry-strand.txt" 2>&1
grep -qE "would (execute|run)" "$TMP/dry-strand.txt" || { cat "$TMP/dry-strand.txt"; fail "strand dry-run headline missing"; }
grep -qE 'featureCounts .*-s 2([[:space:]]|$)' "$TMP/dry-strand.txt" || fail "featurecounts_strand=2 did not render -s 2"

echo "==> debug: expanded commands contain no literal placeholders"
"$OXO" debug main.oxoflow > "$TMP/debug.txt" 2>&1
if grep -q '{sample}' "$TMP/debug.txt"; then fail "unexpanded {sample} in debug output"; fi
if grep -q '{config\.' "$TMP/debug.txt"; then fail "unexpanded {config.*} in debug output"; fi
if grep -q '{source}' "$TMP/debug.txt"; then fail "unexpanded {source} in debug output"; fi

echo "PASS"
