# PHYLIP ML Docker container

This container runs **PHYLIP DNAML 3.697** on a FASTA multiple-sequence alignment (for example, MUSCLE output) and writes a Newick tree plus machine-readable JSON status.

## Build

```bash
docker build -t phylip-ml-job .
```

## Run

From the container folder, with `input/alignment.fasta` and writable `output/` directories:

```bash
mkdir -p output tmp

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/input:/input:ro" \
  -v "$PWD/output:/output" \
  -v "$PWD/tmp:/work-tmp" \
  phylip-ml-job \
  --alignment /input/alignment.fasta \
  --outgroup "horsefly" \
  --output-dir /output \
  --sample-name horsefly \
  --temp-dir /work-tmp
```

`--outgroup` accepts either the complete FASTA header (without `>`) or its first
whitespace-delimited identifier. An unmatched outgroup is an input error: the
wrapper exits nonzero and returns a JSON error result rather than silently
rooting the tree on the first sequence.

## Outputs

For `--sample-name horsefly`:

- `/output/horsefly.nwk` — Newick tree with original FASTA headers restored.
- `/output/horsefly.json` — status, Newick text, output paths, alignment dimensions, and outgroup metadata.

The wrapper also prints a one-line JSON result envelope to standard output and
writes the same envelope to the `.json` output. The envelope contains
`schema_version`, `tool`, `status`, `message`, `outputs`, `data`, and `error`.
It exits with code `0` on success and nonzero on failure.

## What the wrapper does

1. Reads the FASTA alignment and checks that it has at least three records, unique headers, equal sequence lengths, and valid DNA/IUPAC alignment symbols.
2. Renames sequences to short PHYLIP-compatible labels (`seq_001`, etc.) while preserving an original-header mapping.
3. Writes a strict 10-character-name interleaved PHYLIP file named `infile` in an isolated temporary working directory.
4. Runs `dnaml` with the standard working-directory filenames `infile`, `outfile`, and `outtree`.
5. Keeps DNAML's default maximum-likelihood settings, disables progress output and the redundant tree diagram, and enables outgroup rooting using the selected 1-based sequence index.
6. Restores original FASTA headers in the Newick labels and writes the `.nwk` and `.json` outputs.
7. Removes temporary PHYLIP files automatically when the run finishes or fails.

The wrapper deliberately creates `infile` and uses DNAML's conventional `outfile`/`outtree` names in a fresh directory. That avoids interactive file-name and overwrite prompts. The menu responses are `2`, `3`, `O`, the outgroup index, and `Y`. It does **not** send `F`: in PHYLIP DNAML, `F` toggles empirical base frequencies and then prompts for explicit base frequencies; it is not a filename choice. The default empirical base-frequency setting is retained.

## Options

```text
--alignment PATH       Required FASTA alignment
--outgroup NAME        Required outgroup header or first-token ID
--output-dir DIR       Output directory (default: /output)
--sample-name NAME     Output filename prefix (default: phylip_ml)
--temp-dir DIR         Optional location for temporary working files
--timeout-seconds N    Optional DNAML timeout; no timeout by default
```

For large jobs or a host with a small root filesystem, mount a temporary directory from a larger filesystem (for example `/mnt/data2`) and pass it with `--temp-dir` as shown above.

## Notes

- DNAML is a maximum-likelihood tree search, not the bootstrap Neighbor-Joining pipeline. This container does not run SEQBOOT or CONSENSE.
- DNAML's default settings use empirical base frequencies, interleaved input, a transition/transversion ratio of 2.0, constant site rates, and tree search. The wrapper only changes progress/tree-printing options and the requested outgroup.
- PHYLIP DNAML treats alignment gaps (`-`) as unknown nucleotides; it does not treat shared gaps as phylogenetic evidence. Consider whether this is appropriate for the alignment before interpreting the tree.
- Temporary files are kept outside the image and are deleted after execution.

## Validation

The Python wrapper can be syntax-checked with:

```bash
python -m py_compile run_phylip_ml.py
```

A full Docker build and biological run require access to Docker and an actual alignment file.
