#!/usr/bin/env python3
"""Run Porechop on one FASTQ/FASTQ.GZ file and save text and HTML logs."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence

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
    parser.add_argument("--input", required=True, type=Path, help="Input FASTQ or FASTQ.GZ file")
    parser.add_argument("--output-dir", required=True, type=Path, help="Directory in which the chopped FASTQ and logs will be written")
    parser.add_argument("--output-prefix", help="Output filename prefix (default: input filename without its FASTQ suffix)")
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
        "tool": "porechop",
        "status": status,
        "message": message,
        "outputs": outputs or {},
        "data": data or {},
        "error": None if status == "success" else {
            "type": error_type or "JobError",
            "message": message,
        },
    }


def emit_result(result: dict[str, Any], status_path: Path | None = None) -> bool:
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
    input_file: Path = args.input
    output_dir: Path = args.output_dir
    status_path = output_dir / "status.json"

    if not input_file.is_file():
        emit_result(make_result("error", f"Input file does not exist or is not a file: {input_file}", error_type="FileNotFoundError"), status_path)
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

    chopped_file = output_dir / f"{prefix}.chopped.fastq"
    log_file = output_dir / f"{prefix}.porechop.log"
    html_log_file = output_dir / f"{prefix}.porechop.html"
    outputs = {
        "chopped_fastq": str(chopped_file),
        "log_file": str(log_file),
        "html_log_file": str(html_log_file),
        "status_file": str(status_path),
    }

    command = ["porechop", "-i", str(input_file), "-o", str(chopped_file), "--format", "fastq"]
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

        log_content = log_file.read_text(encoding="utf-8", errors="replace")
        html_content = Ansi2HTMLConverter().convert(log_content)
        html_log_file.write_text(html_content, encoding="utf-8")
    except OSError as exc:
        emit_result(make_result("error", f"Could not write Porechop output or logs: {exc}", outputs, error_type="OSError"), status_path)
        return 1
    except Exception as exc:
        emit_result(make_result("error", f"Could not convert the Porechop log to HTML: {exc}", outputs, error_type=type(exc).__name__), status_path)
        return 1

    if exit_code != 0:
        emit_result(make_result(
            "error",
            f"Porechop exited with status {exit_code}",
            outputs,
            data={"process_exit_code": exit_code},
            error_type="SubprocessError",
        ), status_path)
        return exit_code or 1

    result = make_result(
        "success",
        "Porechop adapter trimming completed.",
        outputs,
        data={"process_exit_code": 0},
    )
    return 0 if emit_result(result, status_path) else 1


if __name__ == "__main__":
    raise SystemExit(main())
