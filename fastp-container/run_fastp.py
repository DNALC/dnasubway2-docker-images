#!/usr/bin/env python3
"""Run fastp on a single-end FASTQ/FASTQ.GZ input file."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Sequence


def fastq_stem(path: Path) -> str:
    """Remove common FASTQ suffixes to create a sensible output prefix."""
    name = path.name
    for suffix in (".fastq.gz", ".fq.gz", ".fastq", ".fq"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def non_negative_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Filter a single-end FASTQ/FASTQ.GZ file with fastp."
    )
    parser.add_argument("--input", required=True, type=Path, help="Input FASTQ or FASTQ.GZ file")
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Directory in which output files will be written",
    )
    parser.add_argument("--report-title", required=True, help="Title shown in the fastp HTML report")
    parser.add_argument(
        "--output-prefix",
        help="Output filename prefix (default: input filename without its FASTQ suffix)",
    )
    parser.add_argument("--reads-to-process", type=non_negative_int)
    parser.add_argument("--qualified-quality-phred", type=non_negative_int)
    parser.add_argument("--average-quality", type=non_negative_int)
    parser.add_argument("--length-required", type=non_negative_int)
    parser.add_argument("--length-limit", type=non_negative_int)
    parser.add_argument(
        "--adapter-sequence",
        help="Adapter sequence; takes precedence over --adapter-fasta if both are supplied",
    )
    parser.add_argument(
        "--adapter-fasta",
        type=Path,
        help="FASTA file containing adapter sequences (used when --adapter-sequence is absent)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    input_file: Path = args.input
    output_dir: Path = args.output_dir
    adapter_fasta: Path | None = args.adapter_fasta

    if not input_file.is_file():
        print(f"Error: input file does not exist or is not a file: {input_file}", file=sys.stderr)
        return 2

    # An adapter sequence wins when both adapter inputs are present, matching
    # the precedence in the supplied pseudocode. With neither present, fastp's
    # default adapter handling is left enabled.
    if not args.adapter_sequence and adapter_fasta is not None and not adapter_fasta.is_file():
        print(f"Error: adapter FASTA does not exist or is not a file: {adapter_fasta}", file=sys.stderr)
        return 2

    prefix = args.output_prefix or fastq_stem(input_file)
    if not prefix or Path(prefix).name != prefix or prefix in {".", ".."}:
        print("Error: --output-prefix must be a non-empty filename prefix, not a path", file=sys.stderr)
        return 2

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"Error: cannot create output directory {output_dir}: {exc}", file=sys.stderr)
        return 2

    filtered_file = output_dir / f"{prefix}.filtered.fastq.gz"
    json_file = output_dir / f"{prefix}.fastp.json"
    html_file = output_dir / f"{prefix}.fastp.html"

    command = [
        "fastp",
        "-i",
        str(input_file),
        "-o",
        str(filtered_file),
        "-j",
        str(json_file),
        "-h",
        str(html_file),
        "-R",
        args.report_title,
    ]

    optional_options = (
        ("--reads_to_process", args.reads_to_process),
        ("-q", args.qualified_quality_phred),
        ("-e", args.average_quality),
        ("-l", args.length_required),
        ("--length_limit", args.length_limit),
    )
    for option, value in optional_options:
        if value is not None:
            command.extend([option, str(value)])

    if args.adapter_sequence:
        command.extend(["--adapter_sequence", args.adapter_sequence])
    elif adapter_fasta is not None:
        command.extend(["--adapter_fasta", str(adapter_fasta)])

    try:
        subprocess.run(command, check=True)
    except FileNotFoundError:
        print("Error: fastp executable was not found in the container", file=sys.stderr)
        return 127
    except subprocess.CalledProcessError as exc:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "exit_code": exc.returncode,
                    "filtered_file": str(filtered_file),
                    "json_file": str(json_file),
                    "html_file": str(html_file),
                }
            ),
            file=sys.stdout,
        )
        return exc.returncode or 1

    print(
        json.dumps(
            {
                "status": "success",
                "exit_code": 0,
                "filtered_file": str(filtered_file),
                "json_file": str(json_file),
                "html_file": str(html_file),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
