# Medaka Docker container

This container runs **Medaka 2.3.0** and supports two workflows:

- **Reference-based polishing:** `medaka_consensus` using the supplied reference/draft FASTA.
- **De novo single-molecule consensus:** converts the input FASTQ/FASTQ.GZ to FASTA with Medaka-compatible headers and runs `medaka smolecule` when no reference is supplied.

Two image variants are provided:

- `Dockerfile`: CPU-only PyTorch. Use this on ordinary workstations or hosts without an NVIDIA GPU.
- `Dockerfile.gpu`: **Experimental.** NVIDIA CUDA 12.8 + CUDA-enabled PyTorch 2.9.1. It is available for evaluation on compatible NVIDIA hosts, but has not yet passed end-to-end inference validation on physical NVIDIA hardware. **Use the CPU image for production workloads until GPU validation is complete.**

Medaka 2.3.0 uses PyTorch 2.9.x. The images install the official Medaka PyPI package and provide the external command-line tools (`samtools`, `minimap2`, `tabix`/`bgzip`, and `bcftools`) required by Medaka. Medaka's documentation specifically describes the CPU-only PyTorch installation option and CUDA support. See [Medaka installation and GPU notes](https://github.com/nanoporetech/medaka#installation).

## Build the CPU image

```bash
docker build -t medaka-job .
```

## Build the NVIDIA GPU image (experimental)

```bash
docker build -f Dockerfile.gpu -t medaka-job-gpu .
```

The GPU image uses the PyTorch 2.9.1 CUDA 12.8 wheel. The NVIDIA driver is provided by the host, not installed in the image. On the host, `nvidia-smi` must work and Docker must be configured with the NVIDIA Container Toolkit.

Verify that the GPU is visible in the container:

```bash
docker run --rm --gpus all \
  --entrypoint python medaka-job-gpu \
  -c 'import torch; print("CUDA available:", torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else "No CUDA GPU detected")'
```

Then run the job with `--gpus all` as shown in the examples below. If the GPU is not visible, PyTorch cannot use it; check the host driver and NVIDIA Container Toolkit configuration.

## Input and output layout

The container accepts `.fastq`, `.fq`, `.fastq.gz`, and `.fq.gz` input files. Mount the host directory containing your input and reference into the container. **All paths passed to the entrypoint must be container paths**, not host paths.

For either mode, the output directory contains:

```text
output/
├── medaka_output/                 # Complete Medaka working/output directory
│   ├── consensus.fasta            # Medaka's consensus (may contain multiple records)
│   └── ...                        # BAMs, indexes, HDF and other Medaka files
├── final_consensus.fasta          # Combined final FASTA containing every consensus record
├── final_consensus_files/         # One individual FASTA per consensus record
│   ├── barcode01_consensus_1.fasta  # Example reference-mode output
│   └── barcode01_consensus_2.fasta  # Example reference-mode output
└── status.json                    # Machine-readable job status and output paths
```

In de novo mode, the output directory also contains:

```text
input_medaka_headers.fasta         # FASTA converted from input reads for medaka smolecule
```

## Reference-based example (CPU)

From a project directory containing `input/reads.fastq.gz` and `input/reference.fasta`:

```bash
mkdir -p output

docker run --rm \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/work" \
  medaka-job \
  --input /work/input/reads.fastq.gz \
  --reference /work/input/reference.fasta \
  --output-dir /work/output \
  --sample-name barcode01 \
  --threads 8
```

## Reference-based example (GPU)

Use the same parameters, but run the GPU image with `--gpus all`:

```bash
docker run --rm --gpus all \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/work" \
  medaka-job-gpu \
  --input /work/input/reads.fastq.gz \
  --reference /work/input/reference.fasta \
  --output-dir /work/output \
  --sample-name barcode01 \
  --threads 8 \
  --batch-size 100
```

## De novo example (no reference)

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/work" \
  medaka-job \
  --input /work/input/reads.fastq.gz \
  --output-dir /work/output \
  --sample-name barcode01 \
  --threads 8
```

For GPU inference in de novo mode, use `medaka-job-gpu` and add `--gpus all` to the `docker run` command.

## Workflow details

### Reference-based

This runs the equivalent of:

```bash
medaka_consensus \
  -i /work/input/reads.fastq.gz \
  -d /work/input/reference.fasta \
  -g \
  -o /work/output/medaka_output \
  -t 8
```

After polishing, the wrapper normalizes the single-record `_0` header when present, indexes Medaka's draft alignments when present, indexes the consensus FASTA, maps the reads back to the polished consensus with `minimap2 -ax map-ont`, sorts/indexes the resulting BAM, and writes `final_consensus.fasta`.

### De novo single-molecule mode

When `--reference` is omitted, the wrapper converts the input FASTQ to `input_medaka_headers.fasta`, adding the common `amp_rep` prefix to each read name, and then runs `medaka smolecule`.

**Important:** Medaka's `smolecule` command is for making consensus sequences from subreads belonging to the same original molecule. **This wrapper deliberately groups every input read as one molecule, following the supplied pseudocode. This is suitable only when the file contains multiple reads representing one target/amplicon. It is not a general-purpose de novo assembler for mixed-genome sequencing data, multiple unrelated targets, or metagenomic samples.**

If your input contains reads from multiple distinct amplicons/targets, group them separately before invoking `medaka smolecule`, with a distinct prefix for each group. For general de novo assembly of arbitrary Nanopore reads, use an assembler such as Flye first, then supply its draft assembly as `--reference` for Medaka polishing.

## Optional arguments

```text
--input          Required FASTQ/FASTQ.GZ input.
--reference      Optional reference/draft FASTA. If omitted, run medaka smolecule.
--output-dir     Required output directory.
--sample-name    Name used for final FASTA headers (default: input basename).
--threads        Thread count (default: 4).
--model          Optional explicit Medaka model. Otherwise Medaka attempts automatic model selection.
--batch-size     Medaka inference batch size in reference mode (default: 100).
--depth          Minimum number of subreads for a de novo molecule (default: 3).
```

If automatic model selection fails because basecaller metadata is missing from the FASTQ headers, supply `--model` matching the basecaller chemistry/model used to generate the reads. Consult `medaka tools list_models` inside the image for available model names.

## GPU memory and performance

Medaka uses PyTorch for neural-network inference and can use CUDA when a compatible GPU is visible. Alignment, FASTQ conversion, and parts of the de novo `smolecule` workflow remain CPU work, so not every stage is accelerated.

The default batch size is 100. If a GPU runs out of memory, reduce it, for example with `--batch-size 50` or `--batch-size 25`. The Medaka documentation gives batch size 100 as a suitable starting point for an approximately 11 GB GPU.

The GPU image is specifically for NVIDIA CUDA. It does not provide AMD ROCm support. The CPU image remains available and does not need an NVIDIA driver or container toolkit.

## Outputs

- `status.json` and one JSON result envelope on stdout. The envelope uses the common
  `schema_version`, `tool`, `status`, `message`, `outputs`, `data`, and `error` fields;
  status is `success` or `error`.
- `medaka_output/`: the complete Medaka output directory.
- `input_medaka_headers.fasta`: only in de novo mode.
- `final_consensus.fasta`: combined final FASTA containing all consensus records, with normalized application-friendly headers.
- `final_consensus_files/`: one single-record FASTA file per consensus sequence. The files follow the supplied naming convention: reference mode uses `<sample>_consensus_<n>.fasta` when there are multiple records (or `<sample>_consensus.fasta` for one); de novo mode uses `<sample>_<zero-padded-index>_<last-header-token>.fasta` when there are multiple records (or `<sample>.fasta` for one). Non-word characters in headers are normalized to underscores.
- The result `outputs` object lists the Medaka working directory, consensus FASTAs,
  individual FASTA directory, per-record FASTA paths/lengths, and status file.
  The `data` object includes the mode, consensus sequence count, and Medaka
  version/CUDA metadata.
- In reference mode, `medaka_output/calls_to_consensus.bam` and its index are generated by mapping the input reads back to the final Medaka consensus.
- The status record includes the Medaka version and whether PyTorch detected CUDA.

## Version checks

```bash
# CPU image
docker run --rm --entrypoint medaka medaka-job --version

# GPU image
docker run --rm --entrypoint medaka medaka-job-gpu --version
```

## Automated GPU inference validation

The **GPU Runtime Validation** GitHub Actions workflow can be run manually against
a published GPU image tag. It requires a runner with an NVIDIA GPU, a working
NVIDIA driver, Docker, and the NVIDIA Container Toolkit configured for
`docker run --gpus all`. Supply the runner's configured name/label and the
image tag (for example, `0.1.0`).

The workflow pulls the published image and runs this wrapper end to end on
Medaka's small reference-polishing test dataset. The input files are fetched
from the Medaka 2.3.0 source commit pinned in the test script and checked
against their Git blob object IDs before use. The test requires Medaka's
inference log to report `Model device: cuda`, checks the JSON result contract,
and verifies that the final consensus FASTA was written. A normal
`ubuntu-latest` runner cannot perform this check because it has no NVIDIA GPU.

