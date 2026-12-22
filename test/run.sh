#!/usr/bin/env bash
# Acceptance test for the oxo-flow-tcasia port.
# Usage: bash test/run.sh            (uses ./main.oxoflow)
#
# Layers, all offline:
#   1. fixture/config guards (FASTQ lengths, sample groups, fixture override)
#   2. static audit (strict + quoted-heredoc interpolation, stale clearing,
#      config-knob wiring, container sweep) + env-pin audit (parsed deps)
#   3. validate + lint + dry-run variants + default debug placeholder checks
#   4. executed deterministic boundary-stub tests for every rule shell and
#      gated branch (args/numeric assertions, failure injection, stale/rerun
#      cleanup, output validation, strand matrices, special-character paths)
#   5. real oxo-flow v0.36.1 `run` stub tests in temp copies: 34 rule instances
#      + 3 reference builders, adversarial config paths, reference failures
#   6. mutation/revert-sensitivity checks (incl. reference {source} and env pins)
# Non-destructive: never deletes caller results/.oxo-flow/logs; uses temp dirs.
set -euo pipefail
cd "$(dirname "$0")/.."
OXO=${OXO:-oxo-flow}
export OXO

# Non-destructive by design: dry-run/debug read plans from clean temporary
# workdirs (never delete the caller's results/ or .oxo-flow/ working tree
# state), and all executed tests run in their own temp directories.
TMP=$(mktemp -d "${TMPDIR:-/tmp}/oxo-tcasia-test.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/dry-default" "$TMP/dry-fixture" "$TMP/dry-majiq" "$TMP/dry-strand"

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

for key in star_index_dir genome_fasta ref gff salmon_index transcripts_fasta suppa2_events suppa2_events_prefix; do
  [ -n "$(cfg_value "$key")" ] || fail "missing [config] key $key"
done
for key in genome_fasta transcripts_fasta suppa2_events_prefix; do
  grep -q -- "$key" README.md || fail "README must document reference config key $key"
done
[ "$(grep -c '{config.read_len}' modules/as_calling.oxoflow)" -ge 2 ] || fail "rMATS and MAJIQ must both consume config.read_len"
[ "$(grep -cF -- '--readLength "$read_len"' modules/as_calling.oxoflow)" -ge 1 ] || fail "rmats_run must pass --readLength from the captured read_len"
[ "$(grep -cF -- '{config.read_len}' main.oxoflow)" -ge 1 ] || fail "star_index_dir builder must consume config.read_len"
grep -qF -- '--sjdbOverhang "$overhang"' main.oxoflow || fail "star_index_dir builder must pass --sjdbOverhang"

# featureCounts strand: default is empty = auto-derived from strandness.
fc_strand=$(cfg_value featurecounts_strand)
[ -z "$fc_strand" ] || fail "featurecounts_strand default is '$fc_strand' (expected empty = auto from strandness)"
grep -qF 'auto_strand=2' modules/alignment.oxoflow || fail "featurecounts must derive -s 2 for fr-firststrand"
grep -qF 'auto_strand=1' modules/alignment.oxoflow || fail "featurecounts must derive -s 1 for fr-secondstrand"
grep -qF 'auto_strand=0' modules/alignment.oxoflow || fail "featurecounts must derive -s 0 for fr-unstranded"
grep -qF -- '-s "$fc_strand"' modules/alignment.oxoflow || fail "featurecounts must pass captured -s value"

# Git pip dependencies must be pinned to full commit SHAs, not mutable tags.
grep -qE 'git\+https://github\.com/OncoHarmony-Network/majiq_academic@[0-9a-f]{40}[[:space:]]*$' envs/upstream/MAJIQ.yaml || fail "envs/upstream/MAJIQ.yaml must pin majiq_academic to a full commit SHA"
grep -qE 'git\+https://github\.com/ratschlab/spladder@[0-9a-f]{40}[[:space:]]*$' envs/upstream/spladder.yaml || fail "envs/upstream/spladder.yaml must pin spladder to a full commit SHA"
if grep -RnE 'git\+https://[^[:space:]]+@(v[0-9]|main|master|dev)([[:space:]]|$)' envs/upstream/*.yaml >/dev/null; then
  fail "mutable git tag/branch found in envs pip requirements"
fi

echo "==> static shell / config / container audit"
python3 -B test/static_audit.py

echo "==> env-pin audit"
python3 -B test/env_pin_audit.py

echo "==> exact env closure audit"
python3 -B test/check_env_locks.py .

echo "==> validate"
"$OXO" validate main.oxoflow

echo "==> lint (warnings are acceptable, errors are not)"
"$OXO" lint main.oxoflow

echo "==> dry-run with default config"
"$OXO" dry-run main.oxoflow --samples first:1 -d "$TMP/dry-default" > "$TMP/dry-default.txt" 2>&1
grep -qE "would (execute|run)" "$TMP/dry-default.txt" || { cat "$TMP/dry-default.txt"; fail "dry-run headline missing"; }
grep -qF 'auto_strand=2' "$TMP/dry-default.txt" || fail "default dry-run featureCounts shell missing fr-firststrand auto derivation"
grep -qF 'safe_rm_rf' "$TMP/dry-default.txt" || fail "default dry-run missing fail-closed stale cleanup"
if grep -q '{config\.' "$TMP/dry-default.txt"; then fail "unexpanded {config.*} placeholder in default dry-run output"; fi
if grep -q 'SCI-FEATURECOUNTS-STRAND' "$TMP/dry-default.txt"; then
  fail "featureCounts preflight still reports missing strandness flag with explicit -s"
fi

echo "==> dry-run with fixture override"
read -r -a FIXTURE_ARGS <<< "$(tr -d '\r' < test/fixtures/fixture.args)"
"$OXO" dry-run main.oxoflow --samples first:1 "${FIXTURE_ARGS[@]}" -d "$TMP/dry-fixture" > "$TMP/dry-fixture.txt" 2>&1
grep -qE "would (execute|run)" "$TMP/dry-fixture.txt" || { cat "$TMP/dry-fixture.txt"; fail "fixture dry-run headline missing"; }
if grep -q '{config\.' "$TMP/dry-fixture.txt"; then fail "unexpanded {config.*} placeholder in fixture dry-run output"; fi
grep -qE '^75$' "$TMP/dry-fixture.txt" || fail "fixture dry-run did not render read_len=75 into the quoted argument block"

echo "==> dry-run gated MAJIQ branch + explicit featureCounts strand override"
"$OXO" dry-run main.oxoflow --samples first:1 --arg run_majiq=true --skip-ref-build -d "$TMP/dry-majiq" > "$TMP/dry-majiq.txt" 2>&1
grep -qE "would (execute|run)" "$TMP/dry-majiq.txt" || fail "run_majiq dry-run headline missing"
grep -q 'majiq_create_ini_cohort_sample_01' "$TMP/dry-majiq.txt" || fail "run_majiq=true did not schedule MAJIQ rules"
grep -qE '\[(run|RUN)' "$TMP/dry-majiq.txt" || fail "run_majiq plan has no run entries"
"$OXO" dry-run main.oxoflow --samples first:1 --arg featurecounts_strand=2 -d "$TMP/dry-strand" > "$TMP/dry-strand.txt" 2>&1
grep -qE "would (execute|run)" "$TMP/dry-strand.txt" || fail "strand override dry-run headline missing"

echo "==> debug: expanded commands contain no literal placeholders"
"$OXO" debug main.oxoflow > "$TMP/debug.txt" 2>&1
if grep -q '{sample}' "$TMP/debug.txt"; then fail "unexpanded {sample} in debug output"; fi
if grep -q '{config\.' "$TMP/debug.txt"; then fail "unexpanded {config.*} in debug output"; fi
if grep -q '{source}' "$TMP/debug.txt"; then fail "unexpanded {source} in debug output"; fi
if grep -q 'unresolved placeholder' "$TMP/debug.txt"; then fail "unresolved placeholder warning in debug output"; fi

echo "==> documentation-claim guards (README/metadata vs workflow + engine dry-run probes)"
python3 -B test/docs_claims_test.py

echo "==> executed deterministic boundary tests (alignment rules)"
python3 -B test/boundary_alignment.py

echo "==> executed deterministic boundary tests (AS-calling rules)"
python3 -B test/boundary_as_calling.py

echo "==> strand-config, MAJIQ gating, special-path quoting"
python3 -B test/strand_knobs.py
python3 -B test/boundary_quoting.py

echo "==> engine-level oxo-flow run stub tests (34 rules + 3 reference builders)"
python3 -B test/engine_run_test.py

echo "==> mutation / revert-sensitivity tests"
python3 -B test/boundary_mutations.py

echo "PASS (fixtures + static/env audits + validate/lint/dry-run/debug + docs claims + engine-level run + boundary/knob/quoting/mutation tests)"
