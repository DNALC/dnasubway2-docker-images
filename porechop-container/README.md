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

The host directory is made available through the `-v "$PWD:/work"` mount.

To have output files owned by your host user rather than root, add this option
to `docker run`:

```bash
--user "$(id -u):$(id -g)"
```

## Status and logs

The entrypoint prints a JSON status record to stdout. The container exits with
code `0` on success and a non-zero code on failure. Use the container exit code
as the authoritative job status.

Both the plain-text `.log` and converted `.html` log are retained because both
are requested outputs. The wrapper captures Porechop's stdout and stderr in the
same log and then converts that content with `ansi2html`.

## Porechop maintenance note

The original Porechop project states that it has been unsupported since October
2018. This container packages the Debian-packaged Porechop `0.2.4`; pinning the
Debian package version makes the tool version explicit, but does not change the
upstream maintenance status. Test its behavior against your current Nanopore
library preparation before relying on it in a production workflow.
