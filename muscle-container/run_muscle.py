#!/usr/bin/env python3
"""Run MUSCLE 3 on one or more FASTA files and summarize the alignment."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from Bio import AlignIO, SeqIO
from Bio.Seq import Seq
from Bio.SeqRecord import SeqRecord

VALID_BASES = set("ACGT")
BASES_FOR_VARIATION = set("ACTGN")
MAX_SEQUENCES_FOR_SIMILARITY = 50


def error_payload(message: str, error_type: str = "JobError") -> dict[str, Any]:
    text = str(message)
    return {
        "schema_version": "1.0",
        "tool": "muscle",
        "status": "error",
        "message": text,
        "outputs": {},
        "data": {},
        "error": {"type": error_type, "message": text},
    }


def write_json(payload: dict[str, Any], results_path: Path | None) -> None:
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)
    if results_path is not None:
        results_path.parent.mkdir(parents=True, exist_ok=True)
        results_path.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)


def parse_inputs(file_specs: list[list[str]]) -> list[tuple[Path, str]]:
    """Parse repeated [FASTA_PATH, optional_direction] argument groups."""
    if not file_specs:
        raise ValueError("At least one --input FASTA file is required.")

    inputs: list[tuple[Path, str]] = []
    for spec in file_specs:
        if len(spec) not in {1, 2}:
            raise ValueError(
                "Each --input must be followed by a FASTA path and optionally F or R."
            )
        raw_path = spec[0]
        direction = spec[1].upper() if len(spec) == 2 else "F"
        if direction not in {"F", "R"}:
            raise ValueError(f"Invalid read direction {direction!r}; expected F or R.")
        path = Path(raw_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Input FASTA does not exist or is not a file: {path}")
        inputs.append((path, direction))
    return inputs


def load_fasta_records(inputs: list[tuple[Path, str]]) -> list[SeqRecord]:
    """Load records from all inputs, reverse-complementing R-direction files."""
    records: list[SeqRecord] = []
    used_ids: set[str] = set()

    for fasta_path, direction in inputs:
        file_records = list(SeqIO.parse(str(fasta_path), "fasta"))
        if not file_records:
            raise ValueError(f"No FASTA records were found in {fasta_path}")

        for record in file_records:
            if direction == "R":
                record.seq = record.seq.reverse_complement()

            # The downstream JSON uses FASTA IDs as object keys. Make IDs
            # unique if separate input files contain identical identifiers.
            original_id = record.id
            candidate_id = original_id
            suffix = 2
            while candidate_id in used_ids or candidate_id == "consensus":
                candidate_id = f"{original_id}_{suffix}"
                suffix += 1
            if candidate_id != original_id:
                description_tail = record.description[len(original_id):]
                record.id = candidate_id
                record.name = candidate_id
                record.description = candidate_id + description_tail
            used_ids.add(candidate_id)
            records.append(record)

    if not records:
        raise ValueError("No FASTA records were provided.")
    return records


def get_trimmed_range(sequence: str | Seq) -> tuple[int, int]:
    """Return indexes excluding leading and trailing alignment gaps."""
    sequence_text = str(sequence)
    start = 0
    end = len(sequence_text)
    while start < end and sequence_text[start] == "-":
        start += 1
    while end > start and sequence_text[end - 1] == "-":
        end -= 1
    return start, end


def pairwise_trimmed_similarity(seq_a: str | Seq, seq_b: str | Seq) -> str:
    """Calculate identity in the aligned window, excluding gap columns."""
    a_start, a_end = get_trimmed_range(seq_a)
    b_start, b_end = get_trimmed_range(seq_b)
    a_span = a_end - a_start
    b_span = b_end - b_start

    if a_span <= b_span:
        shorter, longer = str(seq_a), str(seq_b)
        start, end = a_start, a_end
    else:
        shorter, longer = str(seq_b), str(seq_a)
        start, end = b_start, b_end

    trimmed_len = end - start
    if trimmed_len <= 0:
        return "N/A"

    # Aligned FASTA records should have the same width. Check explicitly to
    # provide a useful failure instead of an IndexError for malformed input.
    if len(shorter) != len(longer):
        return "N/A"

    match_count = 0
    gaps = 0
    for index in range(start, end):
        base_short = shorter[index].upper()
        base_long = longer[index].upper()
        if base_short == "-" or base_long == "-":
            gaps += 1
        if base_short in VALID_BASES and base_short == base_long:
            match_count += 1

    denominator = trimmed_len - gaps
    if denominator <= 0:
        return "N/A"
    return f"{(match_count / denominator * 100):.2f}"


def calculate_consensus(alignment: Any) -> Seq:
    """Calculate a majority consensus; ties follow alignment record order."""
    consensus: list[str] = []
    for column_index in range(alignment.get_alignment_length()):
        column = [
            str(record.seq[column_index]).upper()
            for record in alignment
            if str(record.seq[column_index]) != "-"
        ]
        counts = Counter(column)
        consensus.append(counts.most_common(1)[0][0] if counts else "-")
    return Seq("".join(consensus))


def calculate_conservation_and_variation(
    alignment: Any, consensus: Seq
) -> tuple[list[str], list[list[str]], dict[str, list[str]], dict[str, dict[str, str]]]:
    conservations: list[str] = []
    variations: list[list[str]] = []
    sequences: dict[str, list[str]] = {record.id: [] for record in alignment}
    matches: dict[str, dict[str, str]] = {}
    total_sequences = len(alignment)

    if total_sequences <= MAX_SEQUENCES_FOR_SIMILARITY:
        matches["consensus"] = {"consensus": "-"}

    for column_index, consensus_base in enumerate(str(consensus)):
        variation: list[str] = []
        conservation = 1.0
        consensus_base = consensus_base.upper()

        for record in alignment:
            if record.id == "consensus":
                continue
            align_base = str(record.seq[column_index]).upper()

            if (
                align_base in BASES_FOR_VARIATION
                and consensus_base != align_base
                and align_base != "N"
            ):
                conservation -= 1 / total_sequences
                if align_base not in variation:
                    variation.append(align_base)
                sequences[record.id].append(align_base)
            elif align_base in {"N", "-"}:
                sequences[record.id].append(align_base)
            else:
                sequences[record.id].append("")

        conservations.append(f"{round(conservation * 100, 1):.1f}")
        variations.append(variation)

    if total_sequences <= MAX_SEQUENCES_FOR_SIMILARITY:
        for record in alignment:
            if record.id == "consensus":
                continue

            record_similarity = pairwise_trimmed_similarity(record.seq, consensus)
            matches["consensus"][record.id] = record_similarity
            matches[record.id] = {"consensus": record_similarity}

            for compared_record in alignment:
                if record.id != compared_record.id:
                    if compared_record.id not in matches[record.id]:
                        matches[record.id][compared_record.id] = (
                            pairwise_trimmed_similarity(record.seq, compared_record.seq)
                        )
                    if compared_record.id not in matches:
                        matches[compared_record.id] = {}
                    matches[compared_record.id][record.id] = matches[record.id][compared_record.id]
                else:
                    matches[record.id][compared_record.id] = "-"

    return conservations, variations, sequences, matches


def run_muscle(
    inputs: list[tuple[Path, str]], alignment_path: Path
) -> tuple[dict[str, Any], str]:
    muscle_executable = shutil.which("muscle3") or shutil.which("muscle")
    if muscle_executable is None:
        raise RuntimeError("MUSCLE 3 executable was not found in PATH.")

    alignment_path.parent.mkdir(parents=True, exist_ok=True)
    records = load_fasta_records(inputs)

    with tempfile.TemporaryDirectory(prefix="muscle-") as temp_dir:
        combined_input = Path(temp_dir) / "combined_input.fasta"
        SeqIO.write(records, str(combined_input), "fasta")

        command = [
            muscle_executable,
            "-in", str(combined_input),
            "-out", str(alignment_path),
        ]
        completed = subprocess.run(
            command,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if completed.returncode != 0:
            details = completed.stderr.strip() or completed.stdout.strip()
            raise RuntimeError(
                f"MUSCLE exited with status {completed.returncode}"
                + (f": {details}" if details else ".")
            )

    if not alignment_path.is_file() or alignment_path.stat().st_size == 0:
        raise RuntimeError("MUSCLE completed without creating a non-empty alignment file.")

    alignment = AlignIO.read(str(alignment_path), "fasta")
    consensus = calculate_consensus(alignment)
    conservations, variations, sequences, similarity = calculate_conservation_and_variation(
        alignment, consensus
    )

    data: dict[str, Any] = {
        "consensus": str(consensus),
        "conservations": conservations,
        "variations": variations,
        "sequences": sequences,
        "similarity": similarity,
        "sequence_count": len(alignment),
        "alignment_length": alignment.get_alignment_length(),
    }
    return data, completed.stderr.strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Combine FASTA files, apply optional read directions, and align with MUSCLE 3."
    )
    parser.add_argument(
        "--input", "--fasta", dest="file_specs", action="append", nargs="+", required=True,
        metavar="FASTA [F|R]",
        help=(
            "Input FASTA followed optionally by its read direction F or R. "
            "Repeat --input for each file; direction defaults to F."
        ),
    )
    parser.add_argument(
        "--output-dir", default="/output",
        help="Directory for the alignment and JSON result (default: /output).",
    )
    parser.add_argument(
        "--alignment-file", default=None,
        help="Alignment FASTA output path (default: OUTPUT_DIR/alignment.fasta).",
    )
    parser.add_argument(
        "--results-file", default=None,
        help="JSON output path (default: OUTPUT_DIR/results.json).",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    output_dir = Path(args.output_dir).expanduser()
    alignment_path = Path(args.alignment_file).expanduser() if args.alignment_file else output_dir / "alignment.fasta"
    results_path = Path(args.results_file).expanduser() if args.results_file else output_dir / "results.json"

    try:
        inputs = parse_inputs(args.file_specs)
        data, muscle_stderr = run_muscle(inputs, alignment_path)
        payload: dict[str, Any] = {
            "schema_version": "1.0",
            "tool": "muscle",
            "status": "success",
            "message": "Multiple sequence alignment completed.",
            "outputs": {
                "alignment_file": str(alignment_path.resolve()),
                "results_file": str(results_path.resolve()),
            },
            "data": data,
            "error": None,
        }
        if muscle_stderr:
            payload["data"]["muscle_stderr"] = muscle_stderr
        try:
            write_json(payload, results_path)
        except OSError as exc:
            payload = error_payload(f"Unable to write JSON results to {results_path}: {exc}", "OSError")
            print(json.dumps(payload, indent=2), flush=True)
            return 1
        return 0
    except Exception as exc:  # Return a machine-readable failure for the calling service.
        payload = error_payload(exc, type(exc).__name__)
        try:
            write_json(payload, results_path)
        except OSError as write_exc:
            print(json.dumps({**payload, "results_write_error": str(write_exc)}, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
