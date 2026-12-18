#!/usr/bin/env python3
"""Run BLASTN against one of the bundled project nucleotide databases.

The program writes one JSON object to stdout. Diagnostic messages are written
only to stderr so callers can safely parse stdout as JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

BLASTDB = "/data/blastdb/"
SPECIES_MAP = {
    "default": "phydb202610_physical",
    "v": "viral-genomes-202002",
}

OUTFMT_FIELDS = "6 saccver stitle length bitscore evalue mismatch sseq"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search a FASTA query against a bundled BLAST nucleotide database."
    )
    parser.add_argument(
        "--input",
        required=True,
        help="Path to the query FASTA file inside the container.",
    )
    parser.add_argument(
        "--clade",
        choices=tuple(SPECIES_MAP),
        required=True,
        help="Database key: default or v.",
    )
    parser.add_argument(
        "--results-file",
        help="Optional path at which to also write the JSON status/results object.",
    )
    return parser.parse_args()


def emit(payload: dict[str, Any], results_file: str | None = None) -> bool:
    """Write the standard job-result envelope to stdout and optionally a file."""
    status = "success" if payload.get("status") == "success" else "error"
    message = str(payload.get("message") or "")
    excluded = {"status", "message", "error", "error_type", "outputs"}
    data = {key: value for key, value in payload.items() if key not in excluded}
    result = {
        "schema_version": "1.0",
        "tool": "blastn",
        "status": status,
        "message": message,
        "outputs": {"results_file": results_file} if results_file else {},
        "data": data,
        "error": None if status == "success" else {
            "type": str(payload.get("error_type") or "JobError"),
            "message": message or str(payload.get("error") or "BLASTN job failed."),
        },
    }
    serialized = json.dumps(result, ensure_ascii=False)
    if results_file:
        try:
            destination = Path(results_file)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(serialized + "\n", encoding="utf-8")
        except OSError as exc:
            if status == "success":
                message = f"Could not write result JSON to {results_file}: {exc}"
                result = {
                    "schema_version": "1.0",
                    "tool": "blastn",
                    "status": "error",
                    "message": message,
                    "outputs": {},
                    "data": {},
                    "error": {"type": "OSError", "message": message},
                }
                serialized = json.dumps(result, ensure_ascii=False)
                status = "error"
    print(serialized)
    return status == "success"


def main() -> int:
    args = parse_args()
    input_path = Path(args.input)
    database = SPECIES_MAP[args.clade]
    env = os.environ.copy()
    env["BLASTDB"] = BLASTDB

    if not input_path.is_file():
        emit(
            {
                "status": "error",
                "message": f"Input FASTA does not exist or is not a file: {input_path}",
                "clade": args.clade,
                "database": database,
                "results": [],
            },
            args.results_file,
        )
        return 1

    database_dir = Path(BLASTDB)
    if not database_dir.is_dir():
        emit(
            {
                "status": "error",
                "message": f"BLAST database directory is missing: {database_dir}",
                "clade": args.clade,
                "database": database,
                "results": [],
            },
            args.results_file,
        )
        return 1

    # Fail early with a clear error if the selected BLAST database prefix is
    # absent or incomplete. blastdbcmd uses the same BLASTDB environment as
    # blastn, so database names remain relative to /data/blastdb/.
    try:
        db_check = subprocess.run(
            ["blastdbcmd", "-db", database, "-info"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    except OSError as exc:
        emit(
            {
                "status": "error",
                "message": f"Could not start blastdbcmd to check database '{database}': {exc}",
                "clade": args.clade,
                "database": database,
                "results": [],
            },
            args.results_file,
        )
        return 1

    if db_check.returncode != 0:
        diagnostic = (db_check.stderr or db_check.stdout or "No database diagnostic was returned.").strip()
        emit(
            {
                "status": "error",
                "message": f"BLAST database '{database}' is unavailable or incomplete: {diagnostic}",
                "returncode": db_check.returncode,
                "clade": args.clade,
                "database": database,
                "results": [],
            },
            args.results_file,
        )
        return 1

    blastn_command = [
        "blastn",
        "-task",
        "blastn",
        "-num_threads",
        "4",
        "-max_target_seqs",
        "50",
        "-max_hsps",
        "1",
        "-evalue",
        "1e-10",
        "-word_size",
        "11",
        "-reward",
        "2",
        "-penalty",
        "-3",
        "-show_gis",
        "-dust",
        "no",
        "-db",
        database,
        "-query",
        str(input_path),
        "-outfmt",
        OUTFMT_FIELDS,
    ]

    try:
        result = subprocess.run(
            blastn_command,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    except OSError as exc:
        emit(
            {
                "status": "error",
                "message": f"Could not start blastn: {exc}",
                "clade": args.clade,
                "database": database,
                "results": [],
            },
            args.results_file,
        )
        return 1

    if result.returncode != 0:
        diagnostic = (result.stderr or result.stdout or "No BLASTN diagnostic was returned.").strip()
        emit(
            {
                "status": "error",
                "message": f"blastn exited with code {result.returncode}: {diagnostic}",
                "returncode": result.returncode,
                "clade": args.clade,
                "database": database,
                "results": [],
            },
            args.results_file,
        )
        return 1

    results: list[dict[str, str]] = []
    for line_number, line in enumerate(result.stdout.splitlines(), start=1):
        if not line:
            continue
        fields = line.split("\t", 6)
        if len(fields) != 7:
            emit(
                {
                    "status": "error",
                    "message": (
                        "Unexpected BLAST tabular output on line "
                        f"{line_number}: expected 7 tab-separated fields, got {len(fields)}"
                    ),
                    "clade": args.clade,
                    "database": database,
                    "results": [],
                },
                args.results_file,
            )
            return 1

        results.append(
            {
                "accession": fields[0],
                "details": fields[1],
                "length": fields[2],
                "bitscore": fields[3],
                "evalue": fields[4],
                "mismatches": fields[5],
                "sequence": fields[6],
            }
        )

    payload = {
        "status": "success",
        "message": "BLASTN search completed.",
        "clade": args.clade,
        "database": database,
        "result_count": len(results),
        "results": results,
    }
    return 0 if emit(payload, args.results_file) else 1


if __name__ == "__main__":
    sys.exit(main())
