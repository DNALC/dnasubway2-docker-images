# Porechop container

This image runs Porechop on one Nanopore FASTQ or FASTQ.GZ input file. It writes an
uncompressed chopped FASTQ file, the original combined Porechop log, and an HTML
version of that log.

## Build

From this directory:

```bash
docker build -t porechop-job .
```

The image uses Debian's `porechop` package version `0.2.4+dfsg-6` and
`ansi2html` version `1.9.5`.

## Run

Mount the host directory containing the input and output directories. For example,
from a project directory containing `input/`:

```bash
mkdir -p output

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD:/work" \
  porechop-job \
  --input /work/input/barcode01.fastq.gz \
  --output-dir /work/output
```

The default output prefix is derived from the input filename. For
`barcode01.fastq.gz`, the output directory receives:

- `barcode01.chopped.fastq`
- `barcode01.porechop.log`
- `barcode01.porechop.html`

To choose another prefix, add `--output-prefix sample01`.

The example runs under your host user's UID/GID so files written to the
bind-mounted output directory are not owned by root.

## Status and logs

The entrypoint prints one JSON result envelope to stdout and writes the same
envelope to output/status.json. The common envelope contains schema_version
"1.0", tool "porechop", status ("success" or "error"), message, outputs, data,
and error. The outputs object lists the chopped FASTQ, plain-text log, HTML
log, and status file. The data object includes the process exit code. error is
null on success and otherwise contains type and message.

The container exits with code 0 on success and a non-zero code on failure. Use
the container exit code as the authoritative job status.

Both the plain-text .log and converted .html log are retained because both
are requested outputs. The wrapper captures Porechop's stdout and stderr in the
same log and then converts that content with ansi2html.
## Porechop maintenance note

**The original Porechop project states that it has been unsupported since October
2018.** This container packages the Debian-packaged Porechop `0.2.4`; pinning the
Debian package version makes the tool version explicit, but does not change the
upstream maintenance status. Test its behavior against your current Nanopore
library preparation before relying on it in a production workflow.
