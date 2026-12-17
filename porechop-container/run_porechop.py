#!/usr/bin/env python3
"""Run Porechop on one FASTQ/FASTQ.GZ file and save text and HTML logs."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from ansi2html import Ansi2HTMLConverter


def fastq_stem(path: Path) -> str:
    """Remove a common FASTQ suffix to create a sensible output prefix."""
    name = path.name
    for suffix in (".fastq.gz", ".fq.gz", ".fastq", ".fq"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Trim adapters from a Nanopore FASTQ/FASTQ.GZ file with Porechop."
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Input FASTQ or FASTQ.GZ file (must be mounted inside the container)",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Directory in which the chopped FASTQ and logs will be written",
    )
    parser.add_argument(
        "--output-prefix",
        help="Output filename prefix (default: input filename without its FASTQ suffix)",
    )
    return parser


def emit_status(
    status: str,
    exit_code: int,
    chopped_file: Path,
    log_file: Path,
    html_log_file: Path,
    error: str | None = None,
) -> None:
    result = {
        "status": status,
        "exit_code": exit_code,
        "chopped_file": str(chopped_file),
        "log_file": str(log_file),
        "html_log_file": str(html_log_file),
    }
    if error:
        result["error"] = error
    print(json.dumps(result))


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    input_file: Path = args.input
    output_dir: Path = args.output_dir

    if not input_file.is_file():
        print(
            f"Error: input file does not exist or is not a file: {input_file}",
            file=sys.stderr,
        )
        return 2

    prefix = args.output_prefix or fastq_stem(input_file)
    if not prefix or Path(prefix).name != prefix or prefix in {".", ".."}:
        print(
            "Error: --output-prefix must be a non-empty filename prefix, not a path",
            file=sys.stderr,
        )
        return 2

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"Error: cannot create output directory {output_dir}: {exc}", file=sys.stderr)
        return 2

    chopped_file = output_dir / f"{prefix}.chopped.fastq"
    log_file = output_dir / f"{prefix}.porechop.log"
    html_log_file = output_dir / f"{prefix}.porechop.html"

    # Use an argument list instead of shell=True so paths containing spaces or
    # shell metacharacters are handled safely. The .fastq extension plus
    # --format fastq makes the requested output explicitly uncompressed.
    command = [
        "porechop",
        "-i",
        str(input_file),
        "-o",
        str(chopped_file),
        "--format",
        "fastq",
    ]

    try:
        with log_file.open("w", encoding="utf-8") as log_handle:
            try:
                completed = subprocess.run(
                    command,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    check=False,
                    text=True,
                )
                exit_code = completed.returncode
            except FileNotFoundError:
                log_handle.write("Error: porechop executable was not found in the container.\n")
                exit_code = 127
            except OSError as exc:
                log_handle.write(f"Error: could not start porechop: {exc}\n")
                exit_code = 127

        # Convert the complete combined stdout/stderr log to a standalone HTML
        # document. Keep the original .log as well because both formats are
        # listed as job outputs.
        log_content = log_file.read_text(encoding="utf-8", errors="replace")
        html_content = Ansi2HTMLConverter().convert(log_content)
        html_log_file.write_text(html_content, encoding="utf-8")
    except OSError as exc:
        print(f"Error: could not write output or log files: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # Keep conversion failures visible in job status.
        emit_status(
            "failed",
            1,
            chopped_file,
            log_file,
            html_log_file,
            error=f"Could not convert the Porechop log to HTML: {exc}",
        )
        return 1

    status = "success" if exit_code == 0 else "failed"
    emit_status(status, exit_code, chopped_file, log_file, html_log_file)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
