# fastp container

This image runs `fastp` on a single-end FASTQ or FASTQ.GZ input and writes a filtered
FASTQ.GZ file plus fastp JSON and HTML reports.

## fastp version and build

The Dockerfile builds **OpenGene fastp v1.4.0** from its upstream Git tag. The build
uses Debian Trixie's `libisal-dev`, `libdeflate-dev`, and `libhwy-dev` packages, as
specified by the upstream fastp build instructions. Compiler tools and development
headers are kept in a separate build stage and are not included in the runtime image.

```bash
docker build -t fastp-job .
```

To build a different tagged version, override the build argument, for example:

```bash
docker build --build-arg FASTP_VERSION=v1.4.0 -t fastp-job .
```

## Run

Mount the input and output directories into the container. For example:

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/data" \
  fastp-job \
  --input /data/nanopore.fastq.gz \
  --output-dir /data/results \
  --report-title "Nanopore quality filtering" \
  --reads-to-process 100000 \
  --qualified-quality-phred 15 \
  --average-quality 20 \
  --length-required 100 \
  --length-limit 10000
```

Omit any optional filtering argument to leave it at fastp's default. Adapter options are
also optional:

```bash
# Provide one adapter sequence
--adapter-sequence ACGTACGT

# Or provide an adapter FASTA file
--adapter-fasta /data/adapters.fasta
```

When both adapter options are provided, `--adapter-sequence` takes precedence. When
neither is provided, neither adapter option is passed to fastp and its default adapter
handling is used.

## Outputs and status

For input nanopore.fastq.gz, the output directory receives:

- nanopore.filtered.fastq.gz
- nanopore.fastp.json
- nanopore.fastp.html
- status.json

The wrapper prints one JSON result envelope to stdout and writes the same
envelope to status.json. The envelope has schema_version "1.0", tool "fastp",
status ("success" or "error"), message, outputs, data, and error. The outputs
object contains the filtered FASTQ, fastp JSON/HTML reports, and status-file
paths. The data object includes the process exit code. error is null on success
and otherwise contains type and message. The container exit code remains the
authoritative job status.

You can override the output filename prefix with --output-prefix.
## Nanopore note

This repository intentionally retains `fastp` and its existing command-line
contract; it is not being replaced by `fastplong`. OpenGene also maintains
[fastplong](https://github.com/OpenGene/fastplong) as a separate long-read tool.
Validate `fastp` output on representative Nanopore datasets before relying on it
for production filtering.
