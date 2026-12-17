#!/usr/bin/env python3
"""Run a PHYLIP bootstrap neighbor-joining pipeline on a FASTA alignment."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Iterable


TAXON_RE = re.compile(r"(?<![A-Za-z0-9_])seq_\d+(?![A-Za-z0-9_])")
NEWICK_RESERVED = set("(),:;[]'\" whitespace")


def parse_fasta(path: Path) -> list[tuple[str, str]]:
    """Return (full FASTA description, sequence) records."""
    records: list[tuple[str, str]] = []
    header: str | None = None
    chunks: list[str] = []

    try:
        with path.open("r", encoding="utf-8") as handle:
            for line_number, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith(">"):
                    if header is not None:
                        sequence = "".join(chunks).upper()
                        if not sequence:
                            raise ValueError(f"Empty FASTA sequence for header {header!r}")
                        records.append((header, sequence))
                    header = line[1:].strip()
                    if not header:
                        raise ValueError(f"Empty FASTA header on line {line_number}")
                    chunks = []
                else:
                    if header is None:
                        raise ValueError("FASTA sequence data found before the first header")
                    chunks.append(re.sub(r"\s+", "", line))
    except OSError as exc:
        raise ValueError(f"Could not read alignment FASTA {path}: {exc}") from exc

    if header is not None:
        sequence = "".join(chunks).upper()
        if not sequence:
            raise ValueError(f"Empty FASTA sequence for header {header!r}")
        records.append((header, sequence))

    if len(records) < 3:
        raise ValueError(f"Neighbor-joining requires at least 3 sequences; found {len(records)}")

    lengths = {len(sequence) for _, sequence in records}
    if len(lengths) != 1:
        raise ValueError("Input FASTA must be a multiple sequence alignment: all sequences must have equal length")
    if not records[0][1]:
        raise ValueError("The alignment contains no nucleotide sites")

    allowed = set("ACGTUNRYSWKMBDHVX?-O")
    for header, sequence in records:
        invalid = sorted(set(sequence) - allowed)
        if invalid:
            raise ValueError(
                f"Sequence {header!r} contains unsupported alignment characters: {''.join(invalid)}"
            )

    headers = [header for header, _ in records]
    if len(headers) != len(set(headers)):
        raise ValueError("FASTA headers must be unique; duplicate full headers were found")

    if len(records) > 99999:
        raise ValueError("This wrapper supports at most 99,999 sequences (PHYLIP taxon labels are limited to 10 characters)")

    return records


def write_phylip_interleaved(records: list[tuple[str, str]], output_path: Path) -> dict[str, str]:
    """Write strict 10-character-name PHYLIP interleaved DNA input."""
    mapping: dict[str, str] = {}
    labels: list[str] = []
    for index, (header, _sequence) in enumerate(records, start=1):
        label = f"seq_{index:03d}"
        mapping[header] = label
        labels.append(label)

    sequence_length = len(records[0][1])
    with output_path.open("w", encoding="ascii", newline="\n") as handle:
        handle.write(f"{len(records):5d}{sequence_length:6d}\n")
        # PHYLIP's default input mode is interleaved. Write 10-base blocks,
        # with names in the first block and blank name fields afterwards.
        for block_start in range(0, sequence_length, 10):
            if block_start:
                handle.write("\n")
            for (header, sequence), label in zip(records, labels):
                name_field = label.ljust(10) if block_start == 0 else " " * 10
                handle.write(f"{name_field}{sequence[block_start:block_start + 10]}\n")

    return mapping


def resolve_outgroup(outgroup_name: str, records: list[tuple[str, str]], mapping: dict[str, str]) -> str:
    """Resolve an outgroup by full FASTA description or first-token ID.

    A mismatch is an input error rather than a silent change in the inferred root.
    """
    requested = outgroup_name.strip()
    if requested.startswith(">"):
        requested = requested[1:].strip()

    for header, _sequence in records:
        first_token = header.split()[0]
        if requested == header or requested == first_token:
            return mapping[header]

    raise ValueError(
        f"Outgroup {outgroup_name!r} does not match any full FASTA header "
        "or first-token sequence ID. Refusing to infer a tree with an unintended root."
    )


def run_phylip(program: str, control: str, cwd: Path, expected_outputs: Iterable[Path]) -> tuple[str, str]:
    executable = shutil.which(program)
    if not executable:
        raise RuntimeError(f"Required PHYLIP executable {program!r} was not found in PATH")

    result = subprocess.run(
        [executable],
        input=control,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        check=False,
        env=os.environ.copy(),
    )

    missing = [str(path.name) for path in expected_outputs if not path.is_file() or path.stat().st_size == 0]
    if result.returncode != 0 or missing:
        details = []
        if result.returncode != 0:
            details.append(f"exit code {result.returncode}")
        if missing:
            details.append(f"missing or empty output(s): {', '.join(missing)}")
        log = (result.stdout + "\n" + result.stderr).strip()
        if len(log) > 12000:
            log = log[-12000:]
        raise RuntimeError(f"{program} failed ({'; '.join(details)}).\n{log}")

    return result.stdout, result.stderr


def first_tree_taxa(tree_text: str) -> list[str]:
    first_tree = tree_text.split(";", 1)[0]
    taxa = TAXON_RE.findall(first_tree)
    # Preserve first occurrence order and avoid duplicate captures.
    return list(dict.fromkeys(taxa))


def quote_newick_label(label: str) -> str:
    """Quote labels containing Newick-special characters."""
    if label and not any(ch.isspace() or ch in "(),:;[]'\"" for ch in label):
        return label
    return "'" + label.replace("'", "''") + "'"


def restore_headers(tree_text: str, mapping: dict[str, str]) -> str:
    reverse_mapping = {generated: original for original, generated in mapping.items()}
    return TAXON_RE.sub(lambda match: quote_newick_label(reverse_mapping.get(match.group(0), match.group(0))), tree_text)


def execute_pipeline(
    alignment: Path,
    outgroup: str,
    output_dir: Path,
    sample_name: str,
    replicates: int,
    seed: int,
) -> dict:
    records = parse_fasta(alignment)
    safe_sample = re.sub(r"[^A-Za-z0-9_.-]+", "_", sample_name).strip("._-") or "phylip_nj"
    output_dir.mkdir(parents=True, exist_ok=True)
    tree_path = output_dir / f"{safe_sample}.nwk"
    json_path = output_dir / f"{safe_sample}.json"

    with tempfile.TemporaryDirectory(prefix="phylip-nj-") as temp_dir:
        work = Path(temp_dir)
        infile = work / "infile"
        mapping = write_phylip_interleaved(records, infile)
        generated_outgroup = resolve_outgroup(outgroup, records, mapping)
        resolved_outgroup = next(
            header for header, _sequence in records
            if mapping[header] == generated_outgroup
        )

        # SEQBOOT: bootstrap is the default; set the seed explicitly. 100 is
        # the requested replicate count and a deterministic seed.
        run_phylip(
            "seqboot",
            f"R\n{replicates}\nY\n{seed}\n",
            work,
            [work / "outfile"],
        )

        # Pass the bootstrap alignment to DNADIST as its conventional infile.
        os.replace(work / "outfile", work / "infile")

        # DNADIST: retain defaults (F84, empirical base frequencies, square
        # machine-readable matrix), then enable processing of the bootstrap sets.
        run_phylip(
            "dnadist",
            f"M\nD\n{replicates}\nY\n",
            work,
            [work / "outfile"],
        )
        os.replace(work / "outfile", work / "infile")

        # NEIGHBOR: default is Neighbor-Joining. Enabling M also enables one
        # jumble per data set; provide the same deterministic random seed.
        run_phylip(
            "neighbor",
            f"M\n{replicates}\n{seed}\nY\n",
            work,
            [work / "outfile", work / "outtree"],
        )
        (work / "outfile").unlink(missing_ok=True)
        os.replace(work / "outtree", work / "intree")

        neighbor_tree_text = (work / "intree").read_text(encoding="utf-8", errors="replace")
        taxa_order = first_tree_taxa(neighbor_tree_text)
        if not taxa_order:
            raise RuntimeError("NEIGHBOR produced a tree file but no generated taxon labels could be read")
        if generated_outgroup not in taxa_order:
            raise RuntimeError(
                f"Resolved outgroup {generated_outgroup!r} is absent from the NEIGHBOR tree."
            )
        outgroup_index = taxa_order.index(generated_outgroup) + 1

        # CONSENSE defaults to extended majority-rule consensus. O prompts
        # immediately for the taxon number to use as outgroup root.
        run_phylip(
            "consense",
            f"O\n{outgroup_index}\nY\n",
            work,
            [work / "outtree"],
        )

        raw_tree = (work / "outtree").read_text(encoding="utf-8", errors="replace").strip()
        if not raw_tree:
            raise RuntimeError("CONSENSE produced an empty Newick tree")
        restored_tree = restore_headers(raw_tree, mapping).strip()
        if not restored_tree.endswith(";"):
            restored_tree += ";"

    tree_path.write_text(restored_tree + "\n", encoding="utf-8")
    payload = {
        "schema_version": "1.0",
        "tool": "phylip-nj",
        "status": "success",
        "message": "Bootstrap Neighbor-Joining tree inference completed.",
        "outputs": {"tree_file": str(tree_path), "json_file": str(json_path)},
        "data": {
            "tree": restored_tree,
            "sequence_count": len(records),
            "alignment_length": len(records[0][1]),
            "bootstrap_replicates": replicates,
            "random_seed": seed,
            "outgroup_requested": outgroup,
            "outgroup_used": resolved_outgroup,
            "outgroup_taxon_index": outgroup_index,
        },
        "error": None,
    }
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PHYLIP bootstrap Neighbor-Joining pipeline")
    parser.add_argument("--alignment", required=True, help="Input multiple-sequence alignment in FASTA format")
    parser.add_argument("--outgroup", required=True, help="Outgroup FASTA header or first-token sequence ID")
    parser.add_argument("--output-dir", default="/output", help="Directory for Newick and JSON outputs (default: /output)")
    parser.add_argument("--sample-name", default="phylip_nj", help="Output filename prefix")
    parser.add_argument("--replicates", type=int, default=100, help="Bootstrap replicates (default: 100)")
    parser.add_argument("--seed", type=int, default=101, help="Odd PHYLIP random seed (default: 101)")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.replicates < 1:
            raise ValueError("--replicates must be a positive integer")
        if args.seed <= 0 or args.seed % 2 == 0:
            raise ValueError("--seed must be a positive odd integer (PHYLIP requirement)")
        result = execute_pipeline(
            alignment=Path(args.alignment),
            outgroup=args.outgroup,
            output_dir=Path(args.output_dir),
            sample_name=args.sample_name,
            replicates=args.replicates,
            seed=args.seed,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:  # report machine-readable errors to calling job service
        message = str(exc)
        payload = {
            "schema_version": "1.0", "tool": "phylip-nj", "status": "error",
            "message": message, "outputs": {}, "data": {},
            "error": {"type": type(exc).__name__, "message": message},
        }
        print(json.dumps(payload, ensure_ascii=False), file=sys.stdout)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
