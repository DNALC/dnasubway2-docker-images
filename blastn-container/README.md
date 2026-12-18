# BLASTN Docker container

This image runs NCBI BLASTN against project nucleotide databases mounted from
host storage at `/data/blastdb`. The database is deliberately **not copied into
the image**, so large database files remain on `/data/webmaster/blastdb` (or another host
filesystem) and do not consume Docker image storage on the root filesystem.

| `--clade` | BLAST database prefix |
|---|---|
| `default` | `phydb202610_physical` |
| `v` | `viral-genomes-202002` |

BLAST+ is pinned to version **2.17.0**.

## Production database provisioning

The image does not contain the large production BLAST databases; they are built and maintained on host storage and mounted read-only at runtime. See [Production BLAST database provisioning and provenance](PRODUCTION_DATABASE.md) for the Blue Line `core_nt` subset build procedure, verification, build manifest, and reproducibility limitations.

The current `default` database prefix is configured in `run_blastn.py`. Keep the generated alias name synchronized with that mapping when rolling the database forward; the monthly alias label is not discovered automatically.


## Host directory layout

For example:

```text
blastn-container/
├── Dockerfile
├── run_blastn.py
├── README.md
├── .dockerignore
├── blastdb/
│   ├── phydb202610_physical...  # actual BLAST database files
│   ├── viral-genomes-202002...  # actual BLAST database files
│   └── ...
├── input/
│   └── query.fasta
└── output/
```

The `blastdb` directory must contain all files required by both database
prefixes, including their index/volume files and any alias files. The database
is checked at runtime by `run_blastn.py` using `blastdbcmd`; a missing or
incomplete selected database produces a JSON error and a nonzero exit code.

## Build

Run from this directory:

```bash
docker build -t blastn-job .
```

The `.dockerignore` excludes `blastdb/` from the build context. This is
intentional: the database is supplied as a read-only bind mount at runtime.
The image contains BLAST+ 2.17.0 and Python 3.12, but not the database files.

## Run

Run from `blastn-container` (or adjust the host paths as needed):

```bash
mkdir -p input output

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/input:/input:ro" \
  -v "$PWD/blastdb:/data/blastdb:ro" \
  -v "$PWD/output:/output" \
  blastn-job \
  --input /input/query.fasta \
  --clade default \
  --results-file /output/results.json
```

Use the viral database with `--clade v` instead:

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/input:/input:ro" \
  -v "$PWD/blastdb:/data/blastdb:ro" \
  -v "$PWD/output:/output" \
  blastn-job \
  --input /input/query.fasta \
  --clade v \
  --results-file /output/results.json
```

`--clade` is required; accepted values are exactly `default` and `v`.

## Output and status

The wrapper writes exactly one JSON object to standard output. Diagnostic
messages go to standard error. The result uses the repository-wide contract:
schema_version, tool, status, message, outputs, data, and error.

A successful response has this shape:

~~~json
{
  "schema_version": "1.0",
  "tool": "blastn",
  "status": "success",
  "message": "",
  "outputs": {"results_file": "/output/results.json"},
  "data": {
    "clade": "default",
    "database": "phydb202610_physical",
    "result_count": 1,
    "results": [
      {
        "accession": "...",
        "details": "...",
        "length": "...",
        "bitscore": "...",
        "evalue": "...",
        "mismatches": "...",
        "sequence": "..."
      }
    ]
  },
  "error": null
}
~~~

A successful search with no matches returns status success and an empty
data.results array. Invalid input, a missing/incomplete database, a BLASTN
error, or malformed tabular output returns status error, an empty or partial
outputs object, and an error object containing type and message. The process
exits nonzero on failure. The optional results file contains the same envelope.
## BLAST options

The wrapper uses the settings:

- `-task blastn`
- `-num_threads 4`
- `-max_target_seqs 50`
- `-max_hsps 1`
- `-evalue 1e-10`
- `-word_size 11`
- `-reward 2 -penalty -3`
- `-show_gis -dust no`
- `-outfmt "6 saccver stitle length bitscore evalue mismatch sseq"`

## Notes

- Paths passed to `--input` and `--results-file` must be container paths.
- The host database directory is mounted read-only at `/data/blastdb`.
- Updating database files does not require rebuilding the image.
- The base image's `/usr/local/bin/_entrypoint.sh` is retained so the
  micromamba `base` environment is activated before the wrapper runs.
