#!/usr/bin/env python3
"""Deterministic boundary-stub tool scripts used by boundary_rules.py etc."""
import textwrap

PREAMBLE = r'''
import json, os, sys
def emit(tool, sub=""):
    with open(os.environ.get("STUB_ARGS", "/dev/null"), "a") as fh:
        fh.write(json.dumps({"tool": tool, "sub": sub, "argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
def fail_check(tool, sub=""):
    spec = os.environ.get("STUB_FAIL_TOOL", "")
    return spec in (tool, tool + ":" + sub)
def skip_check(tool, sub=""):
    spec = os.environ.get("STUB_SKIP_OUTPUT_TOOL", "")
    return spec in (tool, tool + ":" + sub)
def assert_states():
    for p in json.loads(os.environ.get("STUB_ASSERT_ABSENT", "[]")):
        if os.path.exists(p):
            sys.stderr.write("stub: path should have been cleared before tool: " + p + "\n")
            sys.exit(99)
    for p in json.loads(os.environ.get("STUB_ASSERT_PRESENT", "[]")):
        if not os.path.exists(p):
            sys.stderr.write("stub: expected path missing: " + p + "\n")
            sys.exit(98)
def opt(argv, flag, n=1, default=None):
    if flag not in argv:
        return default
    i = argv.index(flag)
    if n == 1:
        return argv[i + 1] if i + 1 < len(argv) else default
    return argv[i + 1:i + 1 + n]
def parse_long(argv):
    opts = {}
    pos = []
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
            pos.append(a)
            i += 1
    return opts, pos
'''

STUB_FASTP = r'''
args = sys.argv[1:]
emit("fastp")
if fail_check("fastp"):
    sys.exit(1)
assert_states()
i1, i2 = opt(args, "-i"), opt(args, "-I")
o, o2 = opt(args, "-o"), opt(args, "-O")
html, js = opt(args, "--html"), opt(args, "--json")
for label, p in (("-i", i1), ("-I", i2)):
    if not p or not os.path.isfile(p):
        sys.stderr.write("fastp stub: missing input %s %r\n" % (label, p))
        sys.exit(2)
if skip_check("fastp"):
    sys.exit(0)
import gzip
for p in (o, o2):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with gzip.open(p, "wb") as fh:
        fh.write(b"@read1\nACGTACGT\n+\nIIIIIIII\n")
with open(html, "w") as fh:
    fh.write("<html>fastp stub</html>\n")
with open(js, "w") as fh:
    json.dump({"length_required": opt(args, "--length_required"),
               "qualified_quality_phred": opt(args, "--qualified_quality_phred"),
               "unqualified_percent_limit": opt(args, "--unqualified_percent_limit"),
               "n_base_limit": opt(args, "--n_base_limit"),
               "thread": opt(args, "--thread")}, fh)
sys.exit(0)
'''

STUB_STAR = r'''
args = sys.argv[1:]
opts, pos = parse_long(args)
mode = (opts.get("--runMode") or ["align"])[0]
sub = "genomeGenerate" if mode == "genomeGenerate" else "align"
emit("STAR", sub)
if fail_check("STAR", sub) or fail_check("STAR"):
    sys.exit(1)
assert_states()
if skip_check("STAR", sub) or skip_check("STAR"):
    sys.exit(0)
if sub == "genomeGenerate":
    gd = (opts.get("--genomeDir") or [None])[0]
    gf = (opts.get("--genomeFastaFiles") or [None])[0]
    gtf = (opts.get("--sjdbGTFfile") or [None])[0]
    if not gd or not os.path.isdir(gd):
        sys.stderr.write("STAR stub: genomeDir missing: %r\n" % gd); sys.exit(2)
    for label, p in (("--genomeFastaFiles", gf), ("--sjdbGTFfile", gtf)):
        if not p or not os.path.isfile(p):
            sys.stderr.write("STAR stub: missing %s %r\n" % (label, p)); sys.exit(2)
    overhang = (opts.get("--sjdbOverhang") or ["100"])[0]
    sa_index = (opts.get("--genomeSAindexNbases") or ["14"])[0]
    with open(os.path.join(gd, "genomeParameters.txt"), "w") as fh:
        fh.write("versionGenome 2.7.7a\nsjdbGTFfile %s\nsjdbOverhang %s\ngenomeSAindexNbases %s\n"
                 % (gtf, overhang, sa_index))
    sys.exit(0)
prefix = (opts.get("--outFileNamePrefix") or [None])[0]
reads = opts.get("--readFilesIn") or []
genome = (opts.get("--genomeDir") or [None])[0]
tmpdir = (opts.get("--outTmpDir") or [None])[0]
if not prefix or len(reads) != 2:
    sys.stderr.write("STAR stub: bad prefix/reads: %r %r\n" % (prefix, reads)); sys.exit(2)
for p in reads:
    if not os.path.isfile(p):
        sys.stderr.write("STAR stub: missing read file %r\n" % p); sys.exit(2)
if not genome or not os.path.isdir(genome):
    sys.stderr.write("STAR stub: genomeDir missing: %r\n" % genome); sys.exit(2)
if tmpdir and os.path.exists(tmpdir):
    sys.stderr.write("STAR stub: outTmpDir must not pre-exist: %r\n" % tmpdir); sys.exit(2)
os.makedirs(os.path.dirname(prefix) or ".", exist_ok=True)
with open(prefix + "Aligned.out.bam", "wb") as fh:
    fh.write(b"BAMSTUB:" + reads[0].encode() + b":" + reads[1].encode() + b"\n")
with open(prefix + "Log.final.out", "w") as fh:
    fh.write("Number of input reads | 100\n")
with open(prefix + "ReadsPerGene.out.tab", "w") as fh:
    fh.write("N_unmapped\t5\t5\t5\n")
sys.exit(0)
'''

STUB_SAMTOOLS = r'''
args = sys.argv[1:]
sub = args[0] if args else ""
emit("samtools", sub)
if fail_check("samtools", sub) or fail_check("samtools"):
    sys.exit(1)
assert_states()
if skip_check("samtools", sub) or skip_check("samtools"):
    sys.exit(0)
i = 1
opts = {}
pos = []
while i < len(args):
    a = args[i]
    if a in ("-@", "-m", "-T", "-o"):
        opts[a] = args[i + 1] if i + 1 < len(args) else None
        i += 2
    elif a.startswith("-"):
        opts[a] = True
        i += 1
    else:
        pos.append(a)
        i += 1
if sub == "sort":
    inp = pos[0] if pos else None
    out = opts.get("-o")
    if not inp or not os.path.isfile(inp):
        sys.stderr.write("samtools stub: missing sort input %r\n" % inp); sys.exit(2)
    if not out or not opts.get("-T"):
        sys.stderr.write("samtools stub: sort needs -o and -T\n"); sys.exit(2)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(inp, "rb") as fh:
        data = fh.read()
    with open(out, "wb") as fh:
        fh.write(b"SORTED:" + data)
elif sub == "index":
    if len(pos) != 2 or not os.path.isfile(pos[0]):
        sys.stderr.write("samtools stub: bad index args %r\n" % pos); sys.exit(2)
    os.makedirs(os.path.dirname(pos[1]) or ".", exist_ok=True)
    with open(pos[1], "wb") as fh:
        fh.write(b"BAI:" + pos[0].encode() + b"\n")
else:
    sys.stderr.write("samtools stub: unknown subcommand %r\n" % sub); sys.exit(2)
sys.exit(0)
'''

STUB_FEATURECOUNTS = r'''
args = sys.argv[1:]
emit("featureCounts")
if fail_check("featureCounts"):
    sys.exit(1)
assert_states()
if skip_check("featureCounts"):
    sys.exit(0)
i = 0
opts = {}
pos = []
while i < len(args):
    a = args[i]
    if a in ("-T", "-t", "-g", "-s", "-a", "-o"):
        opts[a] = args[i + 1] if i + 1 < len(args) else None
        i += 2
    elif a == "-p":
        opts[a] = True
        i += 1
    elif a.startswith("-"):
        opts[a] = True
        i += 1
    else:
        pos.append(a)
        i += 1
bam = pos[0] if pos else None
ref = opts.get("-a")
out = opts.get("-o")
if not bam or not os.path.isfile(bam) or not ref or not os.path.isfile(ref) or not out:
    sys.stderr.write("featureCounts stub: missing inputs/out: %r\n" % ((bam, ref, out),)); sys.exit(2)
os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
with open(out, "w") as fh:
    fh.write("Geneid\tChr\tStart\tEnd\tStrand\tLength\tCount\n")
    fh.write("gene1\tchr1\t1\t100\t+\t100\t42\n")
    fh.write("gene2\tchr1\t1\t200\t-\t100\t7\n")
with open(out + ".summary", "w") as fh:
    fh.write("Status\tCount\nAssigned\t49\n")
sys.exit(0)
'''

STUB_SALMON = r'''
args = sys.argv[1:]
sub = args[0] if args else ""
emit("salmon", sub)
if fail_check("salmon", sub) or fail_check("salmon"):
    sys.exit(1)
assert_states()
if skip_check("salmon", sub) or skip_check("salmon"):
    sys.exit(0)
if sub == "index":
    t, idx = opt(args, "-t"), opt(args, "-i")
    if not t or not os.path.isfile(t):
        sys.stderr.write("salmon stub: missing transcripts %r\n" % t); sys.exit(2)
    os.makedirs(idx, exist_ok=True)
    with open(os.path.join(idx, "complete_ref_lens.bin"), "wb") as fh:
        fh.write(b"ref_lens\n")
    with open(os.path.join(idx, "info.json"), "w") as fh:
        fh.write('{"stub": true}\n')
elif sub == "quant":
    idx, lib = opt(args, "-i"), opt(args, "-l")
    f1, f2 = opt(args, "-1"), opt(args, "-2")
    out = opt(args, "-o")
    if not idx or not os.path.isdir(idx):
        sys.stderr.write("salmon stub: missing index %r\n" % idx); sys.exit(2)
    for p in (f1, f2):
        if not p or not os.path.isfile(p):
            sys.stderr.write("salmon stub: missing fastq %r\n" % p); sys.exit(2)
    if not out:
        sys.exit(2)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "quant.sf"), "w") as fh:
        fh.write("Name\tLength\tEffectiveLength\tTPM\tNumReads\n")
        fh.write("ENST000001.1|ENSG000001.1|GENE1-201|GENE1|1000|processed_transcript|\t1000\t900.0\t42.5\t10\n")
        fh.write("ENST000002.1|ENSG000002.1|GENE2-201|GENE2|800|processed_transcript|\t800\t700.0\t7.5\t2\n")
        fh.write("TX3\t500\t450.0\t0.0\t0\n")
    with open(os.path.join(out, "lib_format_counts.json"), "w") as fh:
        fh.write('{"library_type": "%s"}\n' % lib)
    with open(os.path.join(out, "cmd_info.json"), "w") as fh:
        fh.write('{"cmd": "quant"}\n')
    os.makedirs(os.path.join(out, "aux_info"), exist_ok=True)
    with open(os.path.join(out, "aux_info", "meta_info.json"), "w") as fh:
        fh.write('{"num_processed": 3}\n')
else:
    sys.stderr.write("salmon stub: unknown subcommand %r\n" % sub); sys.exit(2)
sys.exit(0)
'''

STUB_MFS = r'''
args = sys.argv[1:]
emit("multipleFieldSelection.py")
if fail_check("multipleFieldSelection.py"):
    sys.exit(1)
assert_states()
if skip_check("multipleFieldSelection.py"):
    sys.exit(0)
inp, kf, fld, out = opt(args, "-i"), opt(args, "-k"), opt(args, "-f"), opt(args, "-o")
if not inp or not os.path.isfile(inp) or not out:
    sys.stderr.write("multipleFieldSelection stub: bad args\n"); sys.exit(2)
lines = open(inp).read().splitlines()
if not lines:
    open(out, "w").write("")
    sys.exit(0)
selected = int(fld) - 1
key_idx = int(kf) - 1
parent = os.path.basename(os.path.dirname(os.path.abspath(inp)))
out_lines = [parent]
for line in lines[1:]:
    if not line:
        continue
    parts = line.split("\t")
    key = parts[key_idx] if key_idx < len(parts) else ""
    val = parts[selected] if selected < len(parts) else "0"
    out_lines.append(key + "\t" + val)
with open(out, "w") as fh:
    fh.write("\n".join(out_lines) + "\n")
print("INFO: %s closed." % out)
sys.exit(0)
'''

STUB_SUPPA = r'''
args = sys.argv[1:]
sub = args[0] if args else ""
emit("suppa.py", sub)
if fail_check("suppa.py", sub) or fail_check("suppa.py"):
    sys.exit(1)
assert_states()
if skip_check("suppa.py", sub) or skip_check("suppa.py"):
    sys.exit(0)
if sub == "generateEvents":
    inp, prefix, fmt = opt(args, "-i"), opt(args, "-o"), opt(args, "-f")
    if not inp or not os.path.isfile(inp):
        sys.stderr.write("suppa stub: missing GTF %r\n" % inp); sys.exit(2)
    if os.environ.get("STUB_SUPPA_NO_EVENTS") == "1":
        sys.exit(0)
    with open(prefix + "_SE_strict.ioe", "w") as fh:
        fh.write("seqname\tgene_id\tstart\tend\tstrand\tevent_id\n")
        fh.write("chr1\tgene1\t1\t10\t+\tSE1\n")
        fh.write("chr1\tgene2\t1\t10\t+\tSE2\n")
    with open(prefix + "_MX_strict.ioe", "w") as fh:
        fh.write("seqname\tgene_id\tstart\tend\tstrand\tevent_id\n")
        fh.write("chr1\tgene3\t1\t10\t+\tMX1\n")
    sys.exit(0)
if sub == "psiPerEvent":
    events, min_tpm, expr, prefix = opt(args, "-i"), opt(args, "-f"), opt(args, "-e"), opt(args, "-o")
    for p in (events, expr):
        if not p or not os.path.isfile(p):
            sys.stderr.write("suppa stub: missing input %r\n" % p); sys.exit(2)
    mt = float(min_tpm)
    tpms = []
    for line in open(expr).read().splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) > 1:
            try:
                tpms.append(float(parts[1]))
            except ValueError:
                pass
    with open(prefix + ".psi", "w") as fh:
        fh.write("event_id\tpsi\n")
        for idx, t in enumerate(tpms[:2]):
            fh.write("EV%d\t%.4f\n" % (idx + 1, t / (t + mt) if (t + mt) else 0.0))
    sys.exit(0)
sys.stderr.write("suppa stub: unknown subcommand %r\n" % sub)
sys.exit(2)
'''

STUB_RMATS = r'''
args = sys.argv[1:]
emit("rmats.py")
if fail_check("rmats.py"):
    sys.exit(1)
assert_states()
if skip_check("rmats.py"):
    sys.exit(0)
b1, gtf = opt(args, "--b1"), opt(args, "--gtf")
od, tmp = opt(args, "--od"), opt(args, "--tmp")
if not b1 or not os.path.isfile(b1) or not gtf or not os.path.isfile(gtf):
    sys.stderr.write("rmats stub: missing b1/gtf %r %r\n" % (b1, gtf)); sys.exit(2)
if not od or not tmp or not os.path.isdir(tmp):
    sys.stderr.write("rmats stub: missing od/tmp %r %r\n" % (od, tmp)); sys.exit(2)
os.makedirs(od, exist_ok=True)
with open(os.path.join(od, "SE.MATS.JC.txt"), "w") as fh:
    fh.write("ID\tIJC_SAMPLE_1\tSJC_SAMPLE_1\tIncFormLen\tSkipFormLen\tPValue\tFDR\tIncLevel1\tIncLevel2\n")
    fh.write("SE1\t10\t10\t100\t100\tNA\tNA\t0.500\t0.500\n")
with open(os.path.join(od, "fromGTF.SE.txt"), "w") as fh:
    fh.write("SE1\n")
sys.exit(0)
'''

STUB_MAJIQ = r'''
args = sys.argv[1:]
sub = "build" if "build" in args else ("psi" if "psi" in args else "")
emit("majiq", sub)
if fail_check("majiq", sub) or fail_check("majiq"):
    sys.exit(1)
assert_states()
if skip_check("majiq", sub) or skip_check("majiq"):
    sys.exit(0)
lic = opt(args, "--license")
if not lic or not os.path.isfile(lic):
    sys.stderr.write("majiq stub: missing license %r\n" % lic); sys.exit(2)
if sub == "build":
    idx = args.index("build")
    gff = args[idx + 1] if idx + 1 < len(args) else None
    ini, outdir = opt(args, "-c"), opt(args, "-o")
    if not gff or not os.path.isfile(gff) or not ini or not os.path.isfile(ini) or not outdir:
        sys.stderr.write("majiq stub: bad build args\n"); sys.exit(2)
    sample = None
    in_exp = False
    for line in open(ini).read().splitlines():
        if line.strip() == "[experiments]":
            in_exp = True
            continue
        if in_exp and "=" in line:
            sample = line.split("=", 1)[0].strip()
            break
    if not sample:
        sample = "sample"
    os.makedirs(outdir, exist_ok=True)
    stem = os.path.join(outdir, sample + "_Aligned.sortedByCoord.out")
    with open(stem + ".majiq", "w") as fh:
        fh.write("majiq_graph\n")
    with open(stem + ".sj", "w") as fh:
        fh.write("junctions\n")
    with open(os.path.join(outdir, "splicegraph.sql"), "w") as fh:
        fh.write("SQLite format 3 stub\n")
elif sub == "psi":
    idx = args.index("psi")
    infile = args[idx + 1] if idx + 1 < len(args) else None
    sample, outdir = opt(args, "-n"), opt(args, "-o")
    if not infile or not os.path.isfile(infile) or not sample or not outdir:
        sys.stderr.write("majiq stub: bad psi args\n"); sys.exit(2)
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, sample + ".psi.tsv"), "w") as fh:
        fh.write("LSV_id\tpsi\nLSV1\t0.75\n")
    with open(os.path.join(outdir, sample + ".psi.voila"), "w") as fh:
        fh.write("voila stub\n")
else:
    sys.stderr.write("majiq stub: unknown subcommand\n"); sys.exit(2)
sys.exit(0)
'''

STUB_VOILA = r'''
args = sys.argv[1:]
sub = "modulize" if "modulize" in args else ("tsv" if "tsv" in args else "")
emit("voila", sub)
if fail_check("voila", sub) or fail_check("voila"):
    sys.exit(1)
assert_states()
if skip_check("voila", sub) or skip_check("voila"):
    sys.exit(0)
lic = opt(args, "--license")
if not lic or not os.path.isfile(lic):
    sys.stderr.write("voila stub: missing license %r\n" % lic); sys.exit(2)
if sub == "modulize":
    idx = args.index("-d")
    outdir = args[idx + 1] if idx + 1 < len(args) else None
    sql = args[idx + 2] if idx + 2 < len(args) else None
    voila_file = args[idx + 3] if idx + 3 < len(args) else None
    if not outdir or not sql or not voila_file or not os.path.isfile(sql) or not os.path.isfile(voila_file):
        sys.stderr.write("voila stub: bad modulize args\n"); sys.exit(2)
    if os.path.exists(outdir):
        sys.stderr.write("voila stub: output dir already exists: %r\n" % outdir); sys.exit(2)
    os.makedirs(outdir)
    with open(os.path.join(outdir, "module1.tsv"), "w") as fh:
        fh.write("module\tpsi\nM1\t0.75\n")
elif sub == "tsv":
    fidx = args.index("-f")
    out = args[fidx + 1] if fidx + 1 < len(args) else None
    sql = args[fidx + 2] if fidx + 2 < len(args) else None
    voila_file = args[fidx + 3] if fidx + 3 < len(args) else None
    if not out or not sql or not voila_file or not os.path.isfile(sql) or not os.path.isfile(voila_file):
        sys.stderr.write("voila stub: bad tsv args\n"); sys.exit(2)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w") as fh:
        fh.write("event\tpsi\nLSV1\t0.75\n")
else:
    sys.stderr.write("voila stub: unknown subcommand\n"); sys.exit(2)
sys.exit(0)
'''

STUB_SPLADDER = r'''
args = sys.argv[1:]
emit("spladder")
if fail_check("spladder"):
    sys.exit(1)
assert_states()
if skip_check("spladder"):
    sys.exit(0)
if not args or args[0] != "build":
    sys.stderr.write("spladder stub: expected build subcommand\n"); sys.exit(2)
opts, pos = parse_long(args[1:])
bam = (opts.get("--bams") or [None])[0]
ann = (opts.get("--annotation") or [None])[0]
out = (opts.get("--outdir") or [None])[0]
if not bam or not os.path.isfile(bam) or not ann or not os.path.isfile(ann):
    sys.stderr.write("spladder stub: missing bams/annotation %r %r\n" % (bam, ann)); sys.exit(2)
if not out or not os.path.isdir(out):
    sys.stderr.write("spladder stub: outdir missing %r\n" % out); sys.exit(2)
with open(ann + ".pickle", "w") as fh:
    fh.write("FRESH-ANNOTATION-PICKLE\n")
with open(os.path.join(out, "spladder_events.tsv"), "w") as fh:
    fh.write("event_id\tpsi\nSE1\t0.5\n")
sys.exit(0)
'''

STUBS = {
    "fastp": STUB_FASTP,
    "STAR": STUB_STAR,
    "samtools": STUB_SAMTOOLS,
    "featureCounts": STUB_FEATURECOUNTS,
    "salmon": STUB_SALMON,
    "multipleFieldSelection.py": STUB_MFS,
    "suppa.py": STUB_SUPPA,
    "rmats.py": STUB_RMATS,
    "majiq": STUB_MAJIQ,
    "voila": STUB_VOILA,
    "spladder": STUB_SPLADDER,
}


def install_all_stubs(bindir, defaults=None, log_path=None, fail_tool=None, skip_tool=None):
    """Install stub tools. Optional embedded defaults survive the engine's
    cleared rule environment (used by the engine-level `run` tests)."""
    bindir.mkdir(parents=True, exist_ok=True)
    d = dict(defaults or {})
    if log_path is not None:
        d["STUB_ARGS"] = str(log_path)
    if fail_tool:
        d["STUB_FAIL_TOOL"] = fail_tool
    if skip_tool:
        d["STUB_SKIP_OUTPUT_TOOL"] = skip_tool
    preamble = PREAMBLE.strip("\n")
    if d:
        inject = ("\n_DEFAULTS = %r\nfor _k, _v in _DEFAULTS.items():\n"
                  "    os.environ.setdefault(_k, _v)\n") % (d,)
        preamble = preamble.replace("import json, os, sys\n",
                                    "import json, os, sys\n" + inject, 1)
    for name, code in STUBS.items():
        path = bindir / name
        path.write_text("#!/usr/bin/env python3\n" + preamble + "\n" + textwrap.dedent(code).lstrip("\n"))
        path.chmod(0o755)
    return bindir
