#!/usr/bin/env python3
"""Run a real reference-based Medaka inference job with Docker's NVIDIA runtime.

The small FASTQ/reference pair is from the Medaka 2.3.0 test workflow at the
pinned upstream commit below. Git blob hashes make the downloaded fixtures
content-addressed and prevent a changed upstream file from silently changing
this validation.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen


MEDAKA_SOURCE_COMMIT = "31e396157d6eceb0289879ca499bdb6235eefa75"
MEDAKA_SOURCE_BASE = (
    "https://raw.githubusercontent.com/nanoporetech/medaka/"
    f"{MEDAKA_SOURCE_COMMIT}/medaka/test/data/workflow"
)
FIXTURES = {
    "reads.fq.gz": "59a881386e509ee3d239ba0ef1644998d427c2d5",
    "reference.fasta": "e7eed49d71deac3dd639926d6a9f3dbd1046ba43",
}


class ValidationError(RuntimeError):
    pass


def git_blob_sha1(data: bytes) -> str:
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def download_fixtures(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for filename, expected_sha in FIXTURES.items():
        url = f"{MEDAKA_SOURCE_BASE}/{filename}"
        with urlopen(url, timeout=90) as response:
            data = response.read()
        actual_sha = git_blob_sha1(data)
        if actual_sha != expected_sha:
            raise ValidationError(
                f"Medaka test fixture {filename} failed its pinned Git blob hash: "
                f"expected {expected_sha}, got {actual_sha}"
            )
        (destination / filename).write_bytes(data)


def run_gpu_inference(image: str, fixture_dir: Path, work_dir: Path) -> None:
    command = [
        "docker", "run", "--rm", "--gpus", "all",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--volume", f"{fixture_dir}:/fixtures:ro",
        "--volume", f"{work_dir}:/work",
        "--workdir", "/work",
        image,
        "--input", "/fixtures/reads.fq.gz",
        "--reference", "/fixtures/reference.fasta",
        "--output-dir", "/work/medaka-gpu-validation",
        "--sample-name", "gha_gpu_validation",
        "--threads", "2",
        "--batch-size", "32",
    ]
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    if completed.returncode != 0:
        raise ValidationError(
            f"Medaka GPU inference exited {completed.returncode}.\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )

    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            "Medaka did not write exactly one JSON result object to stdout.\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        ) from exc

    expected_keys = {
        "schema_version", "tool", "status", "message",
        "outputs", "data", "error",
    }
    if set(result) != expected_keys:
        raise ValidationError(f"Medaka result keys violate the common JSON contract: {result}")
    if result["schema_version"] != "1.0" or result["tool"] != "medaka":
        raise ValidationError(f"Medaka returned incorrect schema/tool identifiers: {result}")
    if result["status"] != "success" or result["error"] is not None:
        raise ValidationError(f"Medaka did not report a successful inference job: {result}")

    compute = result.get("data", {}).get("compute", {})
    if compute.get("device") != "cuda" or not compute.get("gpu"):
        raise ValidationError(
            "The wrapper did not report a visible CUDA GPU after inference: "
            f"{compute}"
        )
    if "Model device: cuda" not in completed.stderr:
        raise ValidationError(
            "Medaka's inference process did not log that its model was placed on CUDA.\n"
            f"stderr:\n{completed.stderr}"
        )

    output_path = work_dir / "medaka-gpu-validation" / "final_consensus.fasta"
    status_path = work_dir / "medaka-gpu-validation" / "status.json"
    for path in (output_path, status_path):
        if not path.is_file() or path.stat().st_size == 0:
            raise ValidationError(f"Expected non-empty runtime output was not created: {path}")

    persisted = json.loads(status_path.read_text(encoding="utf-8"))
    if persisted.get("status") != "success":
        raise ValidationError(f"Persisted status.json is not successful: {persisted}")
    if not output_path.read_text(encoding="utf-8").lstrip().startswith(">"):
        raise ValidationError(f"Final consensus is not valid FASTA output: {output_path}")


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: run_medaka_gpu_inference.py IMAGE")
    image = sys.argv[1]
    with tempfile.TemporaryDirectory(prefix="dnasubway2-medaka-gpu-") as temporary:
        work_dir = Path(temporary)
        fixture_dir = work_dir / "fixtures"
        download_fixtures(fixture_dir)
        run_gpu_inference(image, fixture_dir, work_dir)
    print("PASS: Medaka reference-based inference completed on CUDA", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValidationError as exc:
        print(f"FAIL: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)
