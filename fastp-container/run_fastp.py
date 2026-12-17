#!/usr/bin/env python3
"""Run fastp on a single-end FASTQ/FASTQ.GZ input file."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Sequence, Any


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
    parser.add_argument("--output-dir", required=True, type=Path, help="Directory in which output files will be written")
    parser.add_argument("--report-title", required=True, help="Title shown in the fastp HTML report")
    parser.add_argument("--output-prefix", help="Output filename prefix (default: input filename without its FASTQ suffix)")
    parser.add_argument("--reads-to-process", type=non_negative_int)
    parser.add_argument("--qualified-quality-phred", type=non_negative_int)
    parser.add_argument("--average-quality", type=non_negative_int)
    parser.add_argument("--length-required", type=non_negative_int)
    parser.add_argument("--length-limit", type=non_negative_int)
    parser.add_argument("--adapter-sequence", help="Adapter sequence; takes precedence over --adapter-fasta if both are supplied")
    parser.add_argument("--adapter-fasta", type=Path, help="FASTA file containing adapter sequences (used when --adapter-sequence is absent)")
    return parser


def make_result(
    status: str,
    message: str,
    outputs: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    error_type: str | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "tool": "fastp",
        "status": status,
        "message": message,
        "outputs": outputs or {},
        "data": data or {},
        "error": None if status == "success" else {
            "type": error_type or "JobError",
            "message": message,
        },
    }


def emit_result(
    result: dict[str, Any],
    status_path: Path | None = None,
) -> bool:
    """Write one JSON result to stdout and, where possible, to status.json."""
    if status_path is not None:
        result["outputs"].setdefault("status_file", str(status_path))
        try:
            status_path.parent.mkdir(parents=True, exist_ok=True)
            status_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError as exc:
            if result["status"] == "success":
                message = f"Could not write status JSON to {status_path}: {exc}"
                result = make_result("error", message, data=result["data"], error_type="OSError")
            else:
                result["data"]["status_file_write_error"] = str(exc)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result["status"] == "success"


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    status_path = args.output_dir / "status.json"

    input_file: Path = args.input
    output_dir: Path = args.output_dir
    adapter_fasta: Path | None = args.adapter_fasta

    if not input_file.is_file():
        emit_result(make_result("error", f"Input file does not exist or is not a file: {input_file}", error_type="FileNotFoundError"), status_path)
        return 1

    if not args.adapter_sequence and adapter_fasta is not None and not adapter_fasta.is_file():
        emit_result(make_result("error", f"Adapter FASTA does not exist or is not a file: {adapter_fasta}", error_type="FileNotFoundError"), status_path)
        return 1

    prefix = args.output_prefix or fastq_stem(input_file)
    if not prefix or Path(prefix).name != prefix or prefix in {".", ".."}:
        emit_result(make_result("error", "--output-prefix must be a non-empty filename prefix, not a path", error_type="ValueError"), status_path)
        return 1

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        emit_result(make_result("error", f"Cannot create output directory {output_dir}: {exc}", error_type="OSError"), None)
        return 1

    filtered_file = output_dir / f"{prefix}.filtered.fastq.gz"
    json_file = output_dir / f"{prefix}.fastp.json"
    html_file = output_dir / f"{prefix}.fastp.html"
    outputs = {
        "filtered_file": str(filtered_file),
        "fastp_json": str(json_file),
        "fastp_html": str(html_file),
        "status_file": str(status_path),
    }

    command = [
        "fastp", "-i", str(input_file), "-o", str(filtered_file),
        "-j", str(json_file), "-h", str(html_file), "-R", args.report_title,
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
        completed = subprocess.run(command, check=False)
    except FileNotFoundError:
        emit_result(make_result("error", "fastp executable was not found in the container", outputs, error_type="FileNotFoundError"), status_path)
        return 127
    except OSError as exc:
        emit_result(make_result("error", f"Could not start fastp: {exc}", outputs, error_type="OSError"), status_path)
        return 1

    if completed.returncode != 0:
        emit_result(make_result(
            "error",
            f"fastp exited with status {completed.returncode}",
            outputs,
            data={"process_exit_code": completed.returncode},
            error_type="SubprocessError",
        ), status_path)
        return completed.returncode or 1

    result = make_result(
        "success",
        "FASTQ filtering completed.",
        outputs,
        data={"process_exit_code": 0},
    )
    return 0 if emit_result(result, status_path) else 1


if __name__ == "__main__":
    raise SystemExit(main())
