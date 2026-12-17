# MUSCLE 3 Docker container

This container combines one or more nucleotide FASTA files, optionally reverse-complements files marked `R`, aligns the combined records with **MUSCLE 3**, and writes a JSON summary plus the aligned FASTA file.

MUSCLE 3 is pinned to Bioconda package version `3.8.1551`. This is intentional: the wrapper uses the MUSCLE 3 command-line interface (`-in` and `-out`), not the incompatible MUSCLE 5 command line.

## Files

- `Dockerfile` — installs MUSCLE 3.8.1551 and Biopython 1.86.
- `run_muscle.py` — input preparation, alignment, consensus/conservation/variation/similarity calculation, and JSON output.

## Build

```bash
docker build -t muscle-job .
```

## Run with one FASTA file

Read direction defaults to `F`:

```bash
mkdir -p output

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/input:/input:ro" \
  -v "$PWD/output:/output" \
  muscle-job \
  --input /input/sequences.fasta
```

## Run with multiple FASTA files and directions

Repeat `--input` in the order you want the records combined. Put the optional direction immediately after its corresponding path. If omitted, the direction defaults to `F`.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/input:/input:ro" \
  -v "$PWD/output:/output" \
  muscle-job \
  --input /input/read1.fasta F \
  --input /input/read2.fasta R \
  --input /input/read3.fasta
```

The second file is reverse-complemented before alignment. `R` is case-insensitive (`r` is also accepted). Only `F` and `R` are valid.

## Output

By default, the container writes:

~~~text
output/
├── alignment.fasta
└── results.json
~~~

The result JSON and stdout use the repository-wide envelope:
schema_version "1.0", tool "muscle", status ("success" or "error"), message,
outputs, data, and error. The outputs object contains alignment_file and
results_file paths. The data object contains:

- consensus — majority consensus, including columns that are gaps in every record;
- conservations — per-column conservation percentages;
- variations — distinct non-consensus A/C/G/T bases per column;
- sequences — per-record variation strings, with N and alignment gaps retained;
- similarity — pairwise trimmed similarity matrix when there are at most 50 aligned sequences;
- sequence_count and alignment_length.

For more than 50 records, data.similarity is an empty object to avoid the
quadratic pairwise calculation, matching the supplied algorithm's threshold.
A success result has error=null. A failure result has status=error and an
error object containing type and message. The process exits nonzero on failure.
## Host file permissions

The examples use `--user "$(id -u):$(id -g)"` so files written to the bind-mounted output directory are owned by your host user. Create the output directory before running:

```bash
mkdir -p output
```

## Notes

- Input files must be nucleotide FASTA files.
- FASTA records from all input files are concatenated in the requested file order before alignment.
- If duplicate FASTA IDs occur across the inputs (or an ID is `consensus`), the wrapper appends a numeric suffix to later duplicates so the JSON per-record keys remain unique.
- This image is CPU-only. MUSCLE 3 does not use the Medaka/PyTorch GPU setup.
