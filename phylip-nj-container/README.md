# PHYLIP Neighbor-Joining Docker container

This container runs a bootstrap Neighbor-Joining phylogeny pipeline using PHYLIP 3.697:

1. Convert a MUSCLE FASTA alignment to strict 10-character-name, interleaved PHYLIP format.
2. `seqboot` to generate bootstrap replicates (default: 100; seed: 101).
3. `dnadist` using the default F84 distance model, with multiple datasets enabled.
4. `neighbor` using the Neighbor-Joining method, analyzing the bootstrap distance matrices.
5. `consense` using the default extended majority-rule consensus and rooting on the requested outgroup.
6. Restore the original FASTA headers in the resulting Newick tree.

## Build

```bash
docker build -t phylip-nj-job .
```

## Run

Mount the input and output directories. Use the original FASTA header (without `>`) as `--outgroup`; either the complete header or its first whitespace-delimited token is accepted.

```bash
mkdir -p output

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/input:/input:ro" \
  -v "$PWD/output:/output" \
  phylip-nj-job \
  --alignment /input/alignment.fasta \
  --outgroup horsefly \
  --output-dir /output \
  --sample-name horsefly
```

Optional settings:

```bash
  --replicates 1000 \
  --seed 101
```

PHYLIP requires the random seed to be a positive odd integer.

## Outputs

For `--sample-name horsefly`:

- `horsefly.nwk`: Newick consensus tree with original FASTA headers restored.
- `horsefly.json`: status, Newick text, sequence/alignment metadata, bootstrap settings, and outgroup selection.

The wrapper prints the common JSON result envelope to stdout and writes the same
envelope to the `.json` output. It contains `schema_version`, `tool`, `status`,
`message`, `outputs`, `data`, and `error`. Exit status is `0` on success and
nonzero on failure.

## Outgroup resolution

Generated PHYLIP taxon labels (`seq_001`, `seq_002`, ...) avoid PHYLIP's ten-character name limitation. The wrapper determines the outgroup's ordinal position using the tip order in the first NEIGHBOR Newick tree, then supplies that index to CONSENSE. This follows the supplied `find_outgroup_index` intent without relying on matching every occurrence of the letter `s` in the tree text.

If `--outgroup` does not match a full FASTA header or first-token ID, the wrapper
returns a JSON error and exits nonzero. It no longer silently falls back to
taxon 1, since doing so can produce a plausible-looking tree with an unintended
root. Empty alignments are rejected before PHYLIP starts.

## Notes

- Input must be a nucleotide multiple-sequence alignment: at least three records, equal sequence lengths, unique FASTA headers.
- PHYLIP is run in a temporary directory. Intermediate files are automatically removed after the tree is produced.
- The pipeline uses PHYLIP's default F84 distance model, square distance matrices, Neighbor-Joining, and extended majority-rule consensus, matching the intended workflow defaults.
- The 100-replicate default is the PHYLIP SEQBOOT default. For more stable bootstrap support, consider increasing to 1,000 or more, balancing runtime against desired precision.
