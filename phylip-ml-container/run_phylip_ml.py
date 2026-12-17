#!/usr/bin/env python3
"""Run PHYLIP DNAML on a FASTA multiple-sequence alignment."""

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

TAXON_RE = re.compile(r"(?<![A-Za-z0-9_])seq_\d+(?![A-Za-z0-9_])")
VALID_DNA = set("ACGTUNRYSWKMBDHVX?-O")


def parse_fasta(path: Path) -> list[tuple[str, str]]:
    """Read a FASTA alignment, preserving each complete header."""
    if not path.is_file():
        raise ValueError(f"Alignment file does not exist or is not a regular file: {path}")

    records: list[tuple[str, str]] = []
    header: str | None = None
    sequence_chunks: list[str] = []

    try:
        with path.open("r", encoding="utf-8") as handle:
            for line_number, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith(">"):
                    if header is not None:
                        sequence = "".join(sequence_chunks).upper()
                        if not sequence:
                            raise ValueError(f"Empty sequence for FASTA header {header!r}")
                        records.append((header, sequence))
                    header = line[1:].strip()
                    if not header:
                        raise ValueError(f"Empty FASTA header on line {line_number}")
                    sequence_chunks = []
                else:
                    if header is None:
                        raise ValueError("Sequence data appears before the first FASTA header")
                    sequence_chunks.append(re.sub(r"\s+", "", line))
    except OSError as exc:
        raise ValueError(f"Could not read alignment FASTA {path}: {exc}") from exc

    if header is not None:
        sequence = "".join(sequence_chunks).upper()
        if not sequence:
            raise ValueError(f"Empty sequence for FASTA header {header!r}")
        records.append((header, sequence))

    if len(records) < 3:
        raise ValueError(f"PHYLIP DNAML requires at least 3 aligned sequences; found {len(records)}")

    headers = [name for name, _ in records]
    if len(headers) != len(set(headers)):
        raise ValueError("FASTA headers must be unique; duplicate full headers were found")

    lengths = {len(sequence) for _, sequence in records}
    if len(lengths) != 1:
        raise ValueError(
            "Input must be a multiple-sequence alignment: all FASTA sequences must have equal length"
        )
    if not records[0][1]:
        raise ValueError("The alignment contains no nucleotide sites")

    for name, sequence in records:
        invalid = sorted(set(sequence) - VALID_DNA)
        if invalid:
            raise ValueError(
                f"Sequence {name!r} contains unsupported DNA alignment characters: {''.join(invalid)}"
            )

    # PHYLIP's strict sequential/interleaved taxon name field is 10 characters.
    # Labels are seq_ plus up to six digits (10 characters total).
    if len(records) > 999_999:
        raise ValueError("This wrapper supports at most 999,999 sequences (10-character PHYLIP labels)")

    return records


def write_phylip_interleaved(
    records: list[tuple[str, str]], output_path: Path
) -> dict[str, str]:
    """Write a strict 10-character-name PHYLIP interleaved DNA alignment."""
    count = len(records)
    width = max(3, len(str(count)))
    mapping: dict[str, str] = {}
    labels: list[str] = []

    for index, (header, _sequence) in enumerate(records, start=1):
        label = f"seq_{index:0{width}d}"
        if len(label) > 10:
            raise ValueError("Generated PHYLIP sequence label exceeds 10 characters")
        mapping[header] = label
        labels.append(label)

    sequence_length = len(records[0][1])
    with output_path.open("w", encoding="ascii", newline="\n") as handle:
        handle.write(f"{count:5d}{sequence_length:6d}\n")
        # DNAML defaults to interleaved input. Use 10-site blocks and repeat
        # taxa names only in the first block, as required by PHYLIP.
        for block_start in range(0, sequence_length, 10):
            if block_start:
                handle.write("\n")
            for (_header, sequence), label in zip(records, labels):
                name_field = label.ljust(10) if block_start == 0 else " " * 10
                handle.write(f"{name_field}{sequence[block_start:block_start + 10]}\n")

    return mapping


def resolve_outgroup(
    requested_name: str,
    records: list[tuple[str, str]],
) -> tuple[int, str]:
    """Return the 1-based sequence index and resolved original FASTA header."""
    requested = requested_name.strip()
    if requested.startswith(">"):
        requested = requested[1:].strip()

    for index, (header, _sequence) in enumerate(records, start=1):
        first_token = header.split()[0]
        if requested == header or requested == first_token:
            return index, header

    raise ValueError(
        f"Outgroup {requested_name!r} does not match any full FASTA header "
        "or first-token sequence ID. Refusing to infer a tree with an unintended root."
    )


def quote_newick_label(label: str) -> str:
    """Quote a label containing whitespace or Newick-special characters."""
    if label and not any(ch.isspace() or ch in "(),:;[]'\"" for ch in label):
        return label
    return "'" + label.replace("'", "''") + "'"


def restore_original_headers(tree_text: str, mapping: dict[str, str]) -> str:
    """Replace only generated leaf labels, without altering branch lengths."""
    reverse_mapping = {generated: original for original, generated in mapping.items()}
    return TAXON_RE.sub(
        lambda match: quote_newick_label(
            reverse_mapping.get(match.group(0), match.group(0))
        ),
        tree_text,
    )


def run_dnaml(
    cwd: Path,
    outgroup_index: int,
    timeout_seconds: int | None = None,
) -> tuple[str, str]:
    """Execute DNAML using its standard working-directory filenames.

    Creating ``infile`` in an isolated temporary directory avoids PHYLIP's
    interactive filename prompts. ``outfile`` and ``outtree`` are intentionally
    absent before launch, so PHYLIP creates them without overwrite prompts.
    """
    executable = shutil.which("dnaml")
    if not executable:
        raise RuntimeError("Required PHYLIP executable 'dnaml' was not found in PATH")

    # PHYLIP 3.697 DNAML defaults to empirical base frequencies, interleaved
    # input, tree search, and writing a Newick tree to ./outtree. Option 2
    # suppresses progress chatter; option 3 suppresses the redundant tree
    # diagram in outfile; O enables outgroup rooting and requests its index.
    control = f"2\n3\nO\n{outgroup_index}\nY\n"
    result = subprocess.run(
        [executable],
        input=control,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=os.environ.copy(),
        check=False,
        timeout=timeout_seconds,
    )

    tree_file = cwd / "outtree"
    missing = [name for name in ("outfile", "outtree") if not (cwd / name).is_file() or (cwd / name).stat().st_size == 0]
    if result.returncode != 0 or missing:
        details: list[str] = []
        if result.returncode != 0:
            details.append(f"exit code {result.returncode}")
        if missing:
            details.append(f"missing or empty output(s): {', '.join(missing)}")
        log = (result.stdout + "\n" + result.stderr).strip()
        if len(log) > 12000:
            log = log[-12000:]
        raise RuntimeError(f"DNAML failed ({'; '.join(details)}).\n{log}")

    tree_text = tree_file.read_text(encoding="utf-8", errors="replace").strip()
    if not tree_text:
        raise RuntimeError("DNAML produced an empty Newick tree")
    return tree_text, (result.stdout + "\n" + result.stderr).strip()


def execute_pipeline(
    alignment: Path,
    outgroup: str,
    output_dir: Path,
    sample_name: str,
    temp_dir: Path | None,
    timeout_seconds: int | None,
) -> dict:
    records = parse_fasta(alignment)
    safe_sample = re.sub(r"[^A-Za-z0-9_.-]+", "_", sample_name).strip("._-") or "phylip_ml"
    output_dir.mkdir(parents=True, exist_ok=True)
    tree_path = output_dir / f"{safe_sample}.nwk"
    json_path = output_dir / f"{safe_sample}.json"

    if temp_dir is not None:
        temp_dir.mkdir(parents=True, exist_ok=True)

    outgroup_index, resolved_outgroup = resolve_outgroup(outgroup, records)

    with tempfile.TemporaryDirectory(prefix="phylip-ml-", dir=temp_dir) as temporary:
        work = Path(temporary)
        mapping = write_phylip_interleaved(records, work / "infile")
        tree_text, _log = run_dnaml(
            cwd=work,
            outgroup_index=outgroup_index,
            timeout_seconds=timeout_seconds,
        )
        restored_tree = restore_original_headers(tree_text, mapping).strip()
        if not restored_tree.endswith(";"):
            restored_tree += ";"

    tree_path.write_text(restored_tree + "\n", encoding="utf-8")
    payload = {
        "schema_version": "1.0",
        "tool": "phylip-ml",
        "status": "success",
        "message": "Maximum-likelihood tree inference completed.",
        "outputs": {"tree_file": str(tree_path), "json_file": str(json_path)},
        "data": {
            "tree": restored_tree,
            "sequence_count": len(records),
            "alignment_length": len(records[0][1]),
            "outgroup_requested": outgroup,
            "outgroup_used": resolved_outgroup,
            "outgroup_taxon_index": outgroup_index,
            "method": "PHYLIP DNAML maximum likelihood",
            "phylip_version": "3.697",
        },
        "error": None,
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="PHYLIP DNAML maximum-likelihood tree inference from a FASTA alignment"
    )
    parser.add_argument(
        "--alignment", required=True,
        help="Input multiple-sequence alignment in FASTA format (for example, MUSCLE output)",
    )
    parser.add_argument(
        "--outgroup", required=True,
        help="Outgroup's full FASTA header or first-token sequence identifier",
    )
    parser.add_argument(
        "--output-dir", default="/output",
        help="Directory for Newick and JSON outputs (default: /output)",
    )
    parser.add_argument("--sample-name", default="phylip_ml", help="Output filename prefix")
    parser.add_argument(
        "--temp-dir", default=None,
        help="Optional parent directory for temporary PHYLIP files (use a mounted data disk for large jobs)",
    )
    parser.add_argument(
        "--timeout-seconds", type=int, default=None,
        help="Optional DNAML timeout; by default there is no time limit",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.timeout_seconds is not None and args.timeout_seconds <= 0:
            raise ValueError("--timeout-seconds must be a positive integer")
        result = execute_pipeline(
            alignment=Path(args.alignment),
            outgroup=args.outgroup,
            output_dir=Path(args.output_dir),
            sample_name=args.sample_name,
            temp_dir=Path(args.temp_dir) if args.temp_dir else None,
            timeout_seconds=args.timeout_seconds,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except subprocess.TimeoutExpired as exc:
        message = f"DNAML exceeded the configured timeout of {exc.timeout} seconds"
        payload = {
            "schema_version": "1.0", "tool": "phylip-ml", "status": "error",
            "message": message, "outputs": {}, "data": {},
            "error": {"type": "TimeoutExpired", "message": message},
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 1
    except Exception as exc:  # Machine-readable status for a calling job service.
        message = str(exc)
        payload = {
            "schema_version": "1.0", "tool": "phylip-ml", "status": "error",
            "message": message, "outputs": {}, "data": {},
            "error": {"type": type(exc).__name__, "message": message},
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
