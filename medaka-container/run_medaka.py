#!/usr/bin/env python3
"""Run Medaka consensus in reference-based or single-molecule de novo mode."""

from __future__ import annotations

import argparse
import gzip
from importlib.metadata import PackageNotFoundError, version as package_version
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Iterator, TextIO


FASTQ_SUFFIXES = (".fastq.gz", ".fq.gz", ".fastq", ".fq")


def installed_medaka_version() -> str:
    """Return the installed Medaka package version without hard-coding it."""
    try:
        return package_version("medaka")
    except PackageNotFoundError:
        return "unknown"


def detect_compute_device() -> dict[str, str | None]:
    """Report whether this Medaka environment can see an NVIDIA CUDA device."""
    try:
        import torch
    except Exception:
        return {"device": "unknown", "gpu": None}

    if torch.cuda.is_available():
        try:
            return {"device": "cuda", "gpu": torch.cuda.get_device_name(0)}
        except Exception:
            return {"device": "cuda", "gpu": "available"}
    return {"device": "cpu", "gpu": None}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a Nanopore consensus using Medaka."
    )
    parser.add_argument("--input", required=True, help="Input FASTQ or FASTQ.GZ file.")
    parser.add_argument(
        "--reference",
        help="Optional reference/draft FASTA. Omit to use medaka smolecule.",
    )
    parser.add_argument(
        "--output-dir", required=True, help="Directory for Medaka and final outputs."
    )
    parser.add_argument(
        "--sample-name",
        help="Sample name used in the final FASTA headers (defaults to input filename).",
    )
    parser.add_argument(
        "--threads", type=int, default=4, help="Number of threads (default: 4)."
    )
    parser.add_argument(
        "--model",
        help="Optional Medaka model name. By default Medaka attempts model selection.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Medaka inference batch size in reference mode (default: 100).",
    )
    parser.add_argument(
        "--depth",
        type=int,
        default=3,
        help="Minimum subreads per molecule in de novo mode (default: 3).",
    )
    return parser.parse_args()


def strip_fastq_suffix(filename: str) -> str:
    lower = filename.lower()
    for suffix in FASTQ_SUFFIXES:
        if lower.endswith(suffix):
            return filename[: -len(suffix)]
    return Path(filename).stem


def open_fastq(path: Path) -> TextIO:
    if path.name.lower().endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("rt", encoding="utf-8", newline="")


def fastq_to_medaka_fasta(input_path: Path, output_path: Path) -> int:
    """Convert FASTQ to FASTA, assigning one common Medaka molecule prefix.

    Medaka smolecule groups FASTA records by the portion of the record name
    before the first underscore. amp_rep_000001, amp_rep_000002, etc. therefore
    form one single-molecule read with multiple subreads, matching the requested
    workflow.
    """
    count = 0
    with open_fastq(input_path) as source, output_path.open(
        "w", encoding="utf-8", newline="\n"
    ) as destination:
        while True:
            header = source.readline()
            if header == "":
                break
            if not header.startswith("@"):
                raise ValueError(
                    f"Invalid FASTQ record {count + 1}: expected '@' header in {input_path}."
                )

            # Support wrapped FASTQ sequence and quality lines, not just the
            # common four-line representation.
            sequence_parts: list[str] = []
            while True:
                line = source.readline()
                if line == "":
                    raise ValueError(f"Truncated FASTQ record {count + 1}: missing '+'.")
                if line.startswith("+"):
                    break
                sequence_parts.append(line.strip())

            sequence = "".join(sequence_parts)
            if not sequence:
                raise ValueError(f"FASTQ record {count + 1} has an empty sequence.")

            quality_length = 0
            while quality_length < len(sequence):
                quality_line = source.readline()
                if quality_line == "":
                    raise ValueError(f"Truncated FASTQ quality in record {count + 1}.")
                quality_length += len(quality_line.rstrip("\r\n"))
            if quality_length != len(sequence):
                raise ValueError(
                    f"FASTQ record {count + 1} has sequence/quality length mismatch."
                )

            count += 1
            # The requested workflow prefixes the existing read name with
            # amp_rep. Medaka groups names on the first underscore, making
            # these records one molecule while retaining the original IDs.
            original_name = header[1:].rstrip("\r\n")
            destination.write(f">amp_rep{original_name}\n")
            for offset in range(0, len(sequence), 80):
                destination.write(sequence[offset : offset + 80] + "\n")

    if count == 0:
        raise ValueError(f"No FASTQ reads found in {input_path}.")
    return count


def read_fasta(path: Path) -> list[tuple[str, str]]:
    records: list[tuple[str, str]] = []
    current_header: str | None = None
    sequence_parts: list[str] = []

    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current_header is not None:
                    records.append((current_header, "".join(sequence_parts)))
                current_header = line[1:].strip()
                sequence_parts = []
            else:
                if current_header is None:
                    raise ValueError(f"Invalid FASTA: sequence before first header in {path}.")
                sequence_parts.append(line)

    if current_header is not None:
        records.append((current_header, "".join(sequence_parts)))

    if not records or any(not sequence for _, sequence in records):
        raise ValueError(f"No valid FASTA sequences found in {path}.")
    return records


def write_fasta(path: Path, records: list[tuple[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for header, sequence in records:
            handle.write(f">{header}\n")
            for offset in range(0, len(sequence), 80):
                handle.write(sequence[offset : offset + 80] + "\n")


def safe_header(value: str) -> str:
    cleaned = re.sub(r"\W+", "_", value, flags=re.UNICODE).strip("_")
    return cleaned or "consensus"


def run_command(command: list[str], label: str) -> None:
    print(f"[{label}] $ {shlex.join(command)}", file=sys.stderr, flush=True)
    subprocess.run(command, check=True, stdout=sys.stderr, stderr=sys.stderr)


def run_alignment_pipeline(
    consensus_fasta: Path,
    input_fastq: Path,
    output_bam: Path,
    threads: int,
) -> None:
    """Align input reads back to consensus with a checked, shell-free pipeline."""
    minimap_command = [
        "minimap2", "-ax", "map-ont", "-t", str(threads),
        str(consensus_fasta), str(input_fastq),
    ]
    view_command = ["samtools", "view", "-Sb", "-"]
    sort_command = [
        "samtools", "sort", "-@", str(threads), "-o", str(output_bam), "-",
    ]

    print(f"[align consensus] $ {shlex.join(minimap_command)} | "
          f"{shlex.join(view_command)} | {shlex.join(sort_command)}",
          file=sys.stderr, flush=True)

    minimap = subprocess.Popen(minimap_command, stdout=subprocess.PIPE, stderr=sys.stderr)
    assert minimap.stdout is not None
    view = subprocess.Popen(
        view_command, stdin=minimap.stdout, stdout=subprocess.PIPE, stderr=sys.stderr
    )
    minimap.stdout.close()
    assert view.stdout is not None
    sort = subprocess.Popen(sort_command, stdin=view.stdout, stderr=sys.stderr)
    view.stdout.close()

    sort_rc = sort.wait()
    view_rc = view.wait()
    minimap_rc = minimap.wait()
    if minimap_rc != 0 or view_rc != 0 or sort_rc != 0:
        raise subprocess.CalledProcessError(
            minimap_rc or view_rc or sort_rc,
            minimap_command,
            "minimap2/samtools alignment pipeline failed",
        )


def build_final_consensus(
    consensus_fasta: Path,
    combined_fasta: Path,
    individual_dir: Path,
    sample_name: str,
    reference_mode: bool,
) -> list[dict[str, object]]:
    """Write a combined FASTA and one FASTA file for each consensus record.

    The output names follow the Django-side naming convention supplied with
    the job specification. Individual files are placed in a dedicated folder
    so they cannot collide with the combined FASTA or Medaka intermediates.
    """
    records = read_fasta(consensus_fasta)
    total = len(records)
    digits = len(str(total))
    output_records: list[tuple[str, str]] = []
    individual_outputs: list[dict[str, object]] = []
    individual_dir.mkdir(parents=True, exist_ok=True)

    for index, (description, sequence) in enumerate(records, start=1):
        # Biopython SeqRecord.description contains the full FASTA header;
        # the original application uses its final whitespace-delimited token
        # for de novo naming (not the first token / record ID).
        description_tokens = description.split()
        record_label = description_tokens[-1] if description_tokens else "consensus"

        if reference_mode:
            name = (
                f"{sample_name}_consensus_{index}"
                if total > 1
                else f"{sample_name}_consensus"
            )
        else:
            name = (
                f"{sample_name}_{str(index).zfill(digits)}_{record_label}"
                if total > 1
                else sample_name
            )

        header = safe_header(name)
        output_records.append((header, sequence))

        individual_path = individual_dir / f"{header}.fasta"
        write_fasta(individual_path, [(header, sequence)])
        individual_outputs.append({
            "name": header,
            "path": str(individual_path),
            "length": len(sequence),
        })

    write_fasta(combined_fasta, output_records)
    return individual_outputs


def run_job(args: argparse.Namespace) -> dict[str, object]:
    input_path = Path(args.input).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()
    reference_path = (
        Path(args.reference).expanduser().resolve() if args.reference else None
    )

    if not input_path.is_file():
        raise FileNotFoundError(f"Input file does not exist or is not a file: {input_path}")
    if not any(input_path.name.lower().endswith(s) for s in FASTQ_SUFFIXES):
        raise ValueError("Input must have a .fastq, .fq, .fastq.gz, or .fq.gz suffix.")
    if reference_path is not None and not reference_path.is_file():
        raise FileNotFoundError(
            f"Reference FASTA does not exist or is not a file: {reference_path}"
        )
    if args.threads < 1:
        raise ValueError("--threads must be at least 1.")
    if args.batch_size < 1:
        raise ValueError("--batch-size must be at least 1.")
    if args.depth < 1:
        raise ValueError("--depth must be at least 1.")

    sample_name = args.sample_name or strip_fastq_suffix(input_path.name)
    medaka_output_dir = output_dir / "medaka_output"
    final_consensus_path = output_dir / "final_consensus.fasta"
    individual_consensus_dir = output_dir / "final_consensus_files"
    header_fasta_path: Path | None = None

    output_dir.mkdir(parents=True, exist_ok=True)
    medaka_output_dir.mkdir(parents=True, exist_ok=True)

    if reference_path is not None:
        command = [
            "medaka_consensus",
            "-i", str(input_path),
            "-d", str(reference_path),
            "-g",
            "-o", str(medaka_output_dir),
            "-t", str(args.threads),
            "-b", str(args.batch_size),
            "-f",
        ]
        if args.model:
            command.extend(["-m", args.model])
        run_command(command, "reference-based Medaka consensus")

        consensus_fasta_path = medaka_output_dir / "consensus.fasta"
        if not consensus_fasta_path.is_file():
            raise FileNotFoundError(
                f"Medaka completed without creating {consensus_fasta_path}."
            )

        records = read_fasta(consensus_fasta_path)
        if len(records) == 1:
            header, sequence = records[0]
            record_id = header.split()[0]
            if record_id.endswith("_0"):
                clean_id = record_id[:-2]
                write_fasta(consensus_fasta_path, [(clean_id, sequence)])

        draft_bam = medaka_output_dir / "calls_to_draft.bam"
        if draft_bam.is_file():
            run_command(
                ["samtools", "index", "-f", str(draft_bam)],
                "index draft alignments",
            )

        run_command(
            ["samtools", "faidx", "-f", str(consensus_fasta_path)],
            "index consensus FASTA",
        )

        consensus_bam = medaka_output_dir / "calls_to_consensus.bam"
        consensus_bam.unlink(missing_ok=True)
        Path(str(consensus_bam) + ".bai").unlink(missing_ok=True)
        run_alignment_pipeline(
            consensus_fasta_path, input_path, consensus_bam, args.threads
        )
        if consensus_bam.is_file():
            run_command(
                ["samtools", "index", "-f", str(consensus_bam)],
                "index consensus alignments",
            )

    else:
        header_fasta_path = output_dir / "input_medaka_headers.fasta"
        read_count = fastq_to_medaka_fasta(input_path, header_fasta_path)
        print(
            f"[de novo] Converted {read_count} reads to {header_fasta_path}",
            file=sys.stderr,
            flush=True,
        )

        command = [
            "medaka", "smolecule",
            "--length", "0",
            "--depth", str(args.depth),
            "--threads", str(args.threads),
        ]
        if args.model:
            command.extend(["--model", args.model])
        command.extend([str(medaka_output_dir), str(header_fasta_path)])
        run_command(command, "de novo Medaka smolecule")

        consensus_fasta_path = medaka_output_dir / "consensus.fasta"
        if not consensus_fasta_path.is_file():
            raise FileNotFoundError(
                f"Medaka smolecule completed without creating {consensus_fasta_path}."
            )

    individual_consensus_files = build_final_consensus(
        consensus_fasta_path,
        final_consensus_path,
        individual_consensus_dir,
        sample_name,
        reference_mode=reference_path is not None,
    )
    total_sequences = len(individual_consensus_files)

    return {
        "status": "success",
        "mode": "reference-based" if reference_path is not None else "de-novo-smolecule",
        "input": str(input_path),
        "reference": str(reference_path) if reference_path is not None else None,
        "medaka_output_dir": str(medaka_output_dir),
        "medaka_consensus_fasta": str(consensus_fasta_path),
        "medaka_headers_fasta": str(header_fasta_path) if header_fasta_path else None,
        "final_consensus_fasta": str(final_consensus_path),
        "final_consensus_files_dir": str(individual_consensus_dir),
        "final_consensus_fastas": individual_consensus_files,
        "consensus_sequence_count": total_sequences,
        "threads": args.threads,
        "medaka_version": installed_medaka_version(),
        "compute": detect_compute_device(),
    }


def make_result(
    status: str,
    message: str,
    outputs: dict[str, object] | None = None,
    data: dict[str, object] | None = None,
    error_type: str | None = None,
) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "tool": "medaka",
        "status": status,
        "message": message,
        "outputs": outputs or {},
        "data": data or {},
        "error": None if status == "success" else {
            "type": error_type or "JobError",
            "message": message,
        },
    }


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir).expanduser().resolve()
    status_path = output_dir / "status.json"

    try:
        raw = run_job(args)
        output_keys = {
            "medaka_output_dir",
            "medaka_consensus_fasta",
            "medaka_headers_fasta",
            "final_consensus_fasta",
            "final_consensus_files_dir",
            "final_consensus_fastas",
        }
        outputs = {key: raw[key] for key in output_keys if raw.get(key) is not None}
        outputs["status_file"] = str(status_path)
        data = {key: value for key, value in raw.items() if key not in output_keys | {"status"}}
        result = make_result(
            "success",
            "Medaka consensus generation completed.",
            outputs=outputs,
            data=data,
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        status_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result), flush=True)
        return 0
    except Exception as exc:  # Emit both a machine-readable status and stderr detail.
        message = str(exc)
        result = make_result(
            "error",
            message,
            outputs={"status_file": str(status_path)},
            data={},
            error_type=type(exc).__name__,
        )
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            status_path.write_text(
                json.dumps(result, indent=2) + "\n", encoding="utf-8"
            )
        except OSError:
            pass
        print(f"Medaka job failed: {exc}", file=sys.stderr, flush=True)
        print(json.dumps(result), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
