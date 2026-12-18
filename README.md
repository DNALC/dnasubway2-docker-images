# DNA Subway 2 Docker images

This repository contains separate Docker images and command-line wrappers for the
bioinformatics jobs used by DNA Subway 2. Each tool has its own build context,
versioned application dependency, README, and standardized machine-readable job
result.

## Containers

| Container | Application | Pinned application version | Documentation |
|---|---|---:|---|
| BLASTN | NCBI nucleotide sequence search | 2.17.0 | [blastn-container](blastn-container/README.md) |
| fastp | FASTQ filtering and reports | 1.4.0 | [fastp-container](fastp-container/README.md) |
| Medaka CPU / Medaka GPU (experimental) | Nanopore consensus polishing | 2.3.0 | [medaka-container](medaka-container/README.md) |
| MUSCLE | Multiple sequence alignment (MUSCLE 3 CLI) | 3.8.1551 | [muscle-container](muscle-container/README.md) |
| PHYLIP ML | Maximum-likelihood DNA tree (DNAML) | 3.697 | [phylip-ml-container](phylip-ml-container/README.md) |
| PHYLIP NJ | Bootstrap Neighbor-Joining tree | 3.697 | [phylip-nj-container](phylip-nj-container/README.md) |
| Porechop | Nanopore adapter trimming | 0.2.4 | [porechop-container](porechop-container/README.md) |

Medaka has separate CPU and NVIDIA GPU image variants. **The NVIDIA GPU image is experimental:** it builds and passes the standard container checks, but has not yet passed end-to-end inference validation on an actual NVIDIA GPU. Use the CPU image for production until that validation is complete. The fastp image is intentionally retained as the selected fastp-based workflow; it is not silently substituted with fastplong.

## Build images

Run these commands from the repository root:

~~~bash
for tool in blastn fastp muscle phylip-ml phylip-nj porechop; do
  docker build -t "dnasubway2/$tool:local" "$tool-container"
done

docker build -t dnasubway2/medaka-cpu:local medaka-container
docker build -f medaka-container/Dockerfile.gpu \
  -t dnasubway2/medaka-gpu:local medaka-container
~~~

For a single tool, build from its directory using the command in that tool's
README. The BLAST database is not part of the image or build context; it is
mounted at runtime from host storage.

## Runtime and JSON result contract

Each wrapper writes exactly one JSON object to standard output for a job-level
success or failure. Standard output is intended for machine parsing; diagnostic
logs belong on standard error or in the tool-specific log files. The common
schema is:

~~~json
{
  "schema_version": "1.0",
  "tool": "tool-name",
  "status": "success",
  "message": "Human-readable summary.",
  "outputs": {
    "result_file": "/output/result.ext"
  },
  "data": {
    "tool_specific_result": "..."
  },
  "error": null
}
~~~

For failures, status is "error" and error is an object with type and
message fields. outputs and data remain JSON objects and may be empty.
tool is the stable tool identifier used by the calling service. Output paths
are container paths.

The container exit code is authoritative: zero means success and nonzero means
failure. Where a tool has a persistent status file, it uses the same JSON
envelope as standard output. Argument-parser usage errors are emitted by
argparse before job execution and are not job-result records.

Mount input data read-only where practical and mount a writable host directory
for outputs. BLAST databases are mounted read-only at /data/blastdb and are
never copied into the image. For bind mounts, the examples use
**--user "$(id -u):$(id -g)"** so generated files are owned by the invoking host
user. Images that do not inherit a non-root base image also have a non-root
default user.

## Published images

A release is published when a vX.Y.Z Git tag is pushed after the CI matrix has
passed. Images are published to GitHub Container Registry (GHCR):

~~~text
ghcr.io/<owner>/dnasubway2-blastn:X.Y.Z
ghcr.io/<owner>/dnasubway2-fastp:X.Y.Z
ghcr.io/<owner>/dnasubway2-medaka-cpu:X.Y.Z
ghcr.io/<owner>/dnasubway2-medaka-gpu:X.Y.Z
ghcr.io/<owner>/dnasubway2-muscle:X.Y.Z
ghcr.io/<owner>/dnasubway2-phylip-ml:X.Y.Z
ghcr.io/<owner>/dnasubway2-phylip-nj:X.Y.Z
ghcr.io/<owner>/dnasubway2-porechop:X.Y.Z
~~~

Each release also updates the latest tag for the corresponding image. The
publishing workflow attaches OCI source/version labels, BuildKit provenance,
and an SBOM. The CI workflow also uploads per-image CycloneDX SBOM artifacts.
The repository/organization must allow GitHub Actions to publish packages.
After the first package is created, set its GHCR visibility to public if these
images are intended for unauthenticated deployment pulls.

To release 1.2.3, push the tag v1.2.3. Use a new tag for each release; do
not move a published version tag. The latest tag is mutable, while the
version-specific tags should be treated as immutable by downstream deployments.

After all images are published, the `release-smoke-test` matrix runs on
separate, fresh GitHub-hosted Ubuntu runners. Each job pulls the versioned and
`latest` tags from GHCR, checks that they identify the same image, and reruns
the application integration harness against the registry image using the
documented non-root UID/GID and volume-mount runtime pattern. This checks the
images actually available from GHCR rather than only the local build outputs.

## Continuous integration and security

For each image variant, CI builds the image and runs the real application
against small checked-in fixture data. The tests exercise FASTQ filtering,
adapter trimming, sequence alignment, tree inference, local BLAST database
creation/search, Medaka command availability/error handling, and the common
JSON success/error contract. PHYLIP-specific unit tests also cover invalid
alignment alphabets, empty alignments, and unmatched outgroups.

The tag-release workflow then pulls every published GHCR image on a separate
runner and repeats its application integration test. Standard GitHub-hosted
runners do not provide an NVIDIA GPU, so this matrix checks the GPU image's
CUDA-enabled PyTorch installation and wrapper contract, not actual GPU
inference. The manually dispatched
[GPU Runtime Validation workflow](.github/workflows/gpu-runtime-validation.yml)
performs real Medaka consensus inference on a configured NVIDIA runner.

CI scans built images for fixed critical/high vulnerabilities and generates a
CycloneDX SBOM for each. Dependency/base-image updates are proposed through
Dependabot. Base images are pinned by digest as well as tag; application versions
are pinned in their Dockerfiles.

### Trivy VEX exception

The CI image scan supplies the local OpenVEX statement at
`security/vex/pip-vendored-setuptools.openvex.json`. It applies only to the
exact PURL `pkg:pypi/setuptools@70.3.0` and CVE-2025-47273. In these images,
that PURL appears only in pip 26.3.1's embedded CycloneDX inventory: pip's
vendoring policy strips the setuptools package and retains only
`pkg_resources`, so the vendored source does not contain the vulnerable
`setuptools.package_index.PackageIndex.download` implementation. The pip
maintainers have confirmed that this CVE is not relevant to pip
([pip issue #14031](https://github.com/pypa/pip/issues/14031)). Each Conda-based
image pins the full standalone setuptools package to 84.2.1 and asserts that
version at build time. Re-review this VEX if the pip version or vendoring
policy changes.

This is not a claim of bit-for-bit reproducibility. OS package repositories and
transitive Conda/pip dependencies are still resolved during builds; complete
lockfiles for every platform and transitive dependency have not yet been
introduced. Vulnerability scanning and SBOMs improve visibility but do not
replace periodic application-level validation.

## License

See [LICENSE](LICENSE).
