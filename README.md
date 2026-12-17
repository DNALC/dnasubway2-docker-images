# DNA Subway 2 Docker images

This repository contains separate Docker images and command-line wrappers for the
bioinformatics jobs used by DNA Subway 2. Each tool has its own build context,
versioned application dependency, README, and machine-readable job status.

## Containers

| Container | Application | Pinned application version | Documentation |
|---|---|---:|---|
| BLASTN | NCBI nucleotide sequence search | 2.17.0 | [blastn-container](blastn-container/README.md) |
| fastp | FASTQ filtering and reports | 1.4.0 | [fastp-container](fastp-container/README.md) |
| Medaka | Nanopore consensus polishing | 2.3.0 | [medaka-container](medaka-container/README.md) |
| MUSCLE | Multiple sequence alignment (MUSCLE 3 CLI) | 3.8.1551 | [muscle-container](muscle-container/README.md) |
| PHYLIP ML | Maximum-likelihood DNA tree (DNAML) | 3.697 | [phylip-ml-container](phylip-ml-container/README.md) |
| PHYLIP NJ | Bootstrap Neighbor-Joining tree | 3.697 | [phylip-nj-container](phylip-nj-container/README.md) |
| Porechop | Nanopore adapter trimming | 0.2.4 | [porechop-container](porechop-container/README.md) |

Medaka also has an NVIDIA GPU variant built from
`medaka-container/Dockerfile.gpu`. The fastp image is intentionally retained as
the selected fastp-based workflow; it is not silently substituted with fastplong.

## Build images

Run these commands from the repository root:

```bash
for tool in blastn fastp medaka muscle phylip-ml phylip-nj porechop; do
  docker build -t "dnasubway2/$tool:local" "$tool-container"
done

docker build \
  -f medaka-container/Dockerfile.gpu \
  -t dnasubway2/medaka-gpu:local \
  medaka-container
```

For a single tool, build from its directory using the command in that tool's
README. Its Docker build context is deliberately kept local to that tool.

## Runtime conventions

- Mount input data read-only where practical and mount a writable host directory
  for outputs. BLAST databases are supplied as a read-only runtime mount; they
  are deliberately not copied into the image.
- For jobs that write to bind mounts, use
  `--user "$(id -u):$(id -g)"` so output files are owned by the invoking host user.
  The examples in the individual READMEs follow this convention.
- Each wrapper prints a machine-readable JSON status/result to standard output.
  Treat the container exit code as authoritative: zero means success and a
  nonzero exit code means the job failed. Exact JSON fields and output filenames
  are documented per tool.
- Paths passed to a wrapper are paths inside the container, not host paths.

## Continuous integration

The Container CI workflow runs Python syntax checks and PHYLIP input-validation
tests, builds every image variant, and runs each wrapper with `--help` to verify
that its entrypoint and installed runtime dependencies start successfully.

## Dependency and image updates

Application versions are pinned in their Dockerfiles. Dependabot checks Docker
base images and GitHub Actions references for updates; CI rebuilds the images
when changes are proposed.

This does not yet guarantee bit-for-bit reproducible images: operating-system
packages and transitive Conda/pip dependencies may be resolved again at build
time, and tags such as `debian:trixie-slim` are mutable. A future dependency-lock
update can pin the complete resolved environment once lock files are generated
and validated for each platform.

## License

See [LICENSE](LICENSE).
