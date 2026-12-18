#!/usr/bin/env python3
"""Run small, real application-level integration tests inside built images."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
UID_GID = f"{os.getuid()}:{os.getgid()}"


class IntegrationFailure(RuntimeError):
    pass


def docker_run(
    image: str,
    *command: str,
    extra_mounts: tuple[tuple[Path, str, str], ...] = (),
    entrypoint: str | None = None,
) -> subprocess.CompletedProcess[str]:
    args = [
        "docker", "run", "--rm",
        "--user", UID_GID,
        "--volume", f"{ROOT / 'tests' / 'fixtures'}:/fixtures:ro",
        "--volume", f"{CURRENT_WORKDIR}:/work",
        "--workdir", "/work",
    ]
    for host_path, container_path, mode in extra_mounts:
        args.extend(["--volume", f"{host_path}:{container_path}:{mode}"])
    if entrypoint:
        args.extend(["--entrypoint", entrypoint])
    args.append(image)
    args.extend(command)
    return subprocess.run(args, text=True, capture_output=True, check=False)


def require_process(
    completed: subprocess.CompletedProcess[str],
    label: str,
) -> None:
    if completed.returncode != 0:
        raise IntegrationFailure(
            f"{label} exited {completed.returncode}.\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )


def parse_result(
    completed: subprocess.CompletedProcess[str],
    tool: str,
    expected_status: str = "success",
) -> dict[str, Any]:
    if expected_status == "success":
        require_process(completed, f"{tool} container job")
    elif completed.returncode == 0:
        raise IntegrationFailure(f"{tool} error-path test unexpectedly exited successfully")
    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise IntegrationFailure(
            f"{tool} did not print exactly one JSON result to stdout: {exc}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        ) from exc

    expected_keys = {
        "schema_version", "tool", "status", "message",
        "outputs", "data", "error",
    }
    if set(result) != expected_keys:
        raise IntegrationFailure(
            f"{tool} result keys differ from the common contract: "
            f"{sorted(result)}"
        )
    if result["schema_version"] != "1.0" or result["tool"] != tool:
        raise IntegrationFailure(f"{tool} returned incorrect schema/tool identifiers: {result}")
    if result["status"] != expected_status:
        raise IntegrationFailure(
            f"{tool} returned status {result['status']!r}, expected "
            f"{expected_status!r}: {result}"
        )
    if not isinstance(result["outputs"], dict) or not isinstance(result["data"], dict):
        raise IntegrationFailure(f"{tool} outputs/data must be JSON objects: {result}")
    if expected_status == "success" and result["error"] is not None:
        raise IntegrationFailure(f"{tool} success result must have error=null: {result}")
    if expected_status == "error" and not isinstance(result["error"], dict):
        raise IntegrationFailure(f"{tool} error result must describe the error: {result}")
    return result


def require_files(result: dict[str, Any], *keys: str) -> None:
    for key in keys:
        path = result["outputs"].get(key)
        if not path:
            raise IntegrationFailure(f"Result did not include output path {key!r}: {result}")
        host_path = CURRENT_WORKDIR / Path(path).relative_to("/work")
        if not host_path.is_file() or host_path.stat().st_size == 0:
            raise IntegrationFailure(f"Expected non-empty output file for {key}: {host_path}")


def test_fastp(image: str) -> None:
    completed = docker_run(
        image,
        "--input", "/fixtures/reads.fastq",
        "--output-dir", "/work/fastp",
        "--report-title", "Container integration test",
    )
    result = parse_result(completed, "fastp")
    require_files(result, "filtered_file", "fastp_json", "fastp_html", "status_file")
    failed = docker_run(
        image, "--input", "/work/missing.fastq",
        "--output-dir", "/work/fastp-error",
        "--report-title", "Expected failure",
    )
    parse_result(failed, "fastp", expected_status="error")


def test_porechop(image: str) -> None:
    completed = docker_run(
        image, "--input", "/fixtures/reads.fastq",
        "--output-dir", "/work/porechop",
    )
    result = parse_result(completed, "porechop")
    require_files(result, "chopped_fastq", "log_file", "html_log_file", "status_file")
    failed = docker_run(
        image, "--input", "/work/missing.fastq",
        "--output-dir", "/work/porechop-error",
    )
    parse_result(failed, "porechop", expected_status="error")


def test_muscle(image: str) -> None:
    completed = docker_run(
        image, "--input", "/fixtures/alignment.fasta",
        "--output-dir", "/work/muscle",
    )
    result = parse_result(completed, "muscle")
    require_files(result, "alignment_file", "results_file")
    if result["data"].get("sequence_count") != 4:
        raise IntegrationFailure(f"MUSCLE did not return all 4 fixture records: {result}")
    failed = docker_run(
        image, "--input", "/work/missing.fasta",
        "--output-dir", "/work/muscle-error",
    )
    parse_result(failed, "muscle", expected_status="error")


def test_phylip_ml(image: str) -> None:
    completed = docker_run(
        image, "--alignment", "/fixtures/alignment.fasta",
        "--outgroup", "outgroup",
        "--output-dir", "/work/phylip-ml",
        "--sample-name", "ci",
    )
    result = parse_result(completed, "phylip-ml")
    require_files(result, "tree_file", "json_file")
    if result["data"].get("outgroup_used") != "outgroup reference":
        raise IntegrationFailure(f"PHYLIP ML should preserve the resolved outgroup header: {result}")
    failed = docker_run(
        image, "--alignment", "/fixtures/alignment.fasta",
        "--outgroup", "not-a-taxon",
        "--output-dir", "/work/phylip-ml-error",
    )
    parse_result(failed, "phylip-ml", expected_status="error")


def test_phylip_nj(image: str) -> None:
    completed = docker_run(
        image, "--alignment", "/fixtures/alignment.fasta",
        "--outgroup", "outgroup",
        "--output-dir", "/work/phylip-nj",
        "--sample-name", "ci",
        "--replicates", "5",
    )
    result = parse_result(completed, "phylip-nj")
    require_files(result, "tree_file", "json_file")
    if result["data"].get("outgroup_used") != "outgroup reference":
        raise IntegrationFailure(f"PHYLIP NJ should preserve the resolved outgroup header: {result}")
    failed = docker_run(
        image, "--alignment", "/fixtures/alignment.fasta",
        "--outgroup", "not-a-taxon",
        "--output-dir", "/work/phylip-nj-error",
    )
    parse_result(failed, "phylip-nj", expected_status="error")


def test_blastn(image: str) -> None:
    database_dir = CURRENT_WORKDIR / "blastdb"
    database_dir.mkdir(exist_ok=True)
    built_db = docker_run(
        image, "makeblastdb",
        "-in", "/fixtures/blast_subject.fasta",
        "-dbtype", "nucl",
        "-out", "/work/blastdb/phydb202610_physical",
        entrypoint="/usr/local/bin/_entrypoint.sh",
    )
    require_process(built_db, "makeblastdb fixture database creation")
    completed = docker_run(
        image, "--input", "/fixtures/blast_query.fasta",
        "--clade", "default",
        "--results-file", "/work/blastn/results.json",
        extra_mounts=(
            (database_dir, "/data/blastdb", "ro"),
        ),
    )
    result = parse_result(completed, "blastn")
    require_files(result, "results_file")
    if result["data"].get("result_count", 0) < 1:
        raise IntegrationFailure(f"BLASTN did not find the exact fixture subject: {result}")
    failed = docker_run(
        image, "--input", "/work/missing-query.fasta",
        "--clade", "default",
    )
    parse_result(failed, "blastn", expected_status="error")


def test_medaka_cpu(image: str) -> None:
    listed = docker_run(
        image, "medaka", "tools", "list_models",
        entrypoint="/usr/local/bin/_entrypoint.sh",
    )
    require_process(listed, "Medaka model-list command")
    completed = docker_run(
        image, "--input", "/work/does-not-exist.fastq",
        "--output-dir", "/work/medaka-error",
    )
    result = parse_result(completed, "medaka", expected_status="error")
    status_file = CURRENT_WORKDIR / "medaka-error" / "status.json"
    if not status_file.is_file():
        raise IntegrationFailure("Medaka failure path did not persist status.json")


def test_medaka_gpu(image: str) -> None:
    completed = docker_run(
        image, "-c",
        "import torch, medaka; assert torch.version.cuda is not None",
        entrypoint="python",
    )
    require_process(completed, "Medaka CUDA PyTorch import/version check")
    failed = docker_run(
        image, "--input", "/work/does-not-exist.fastq",
        "--output-dir", "/work/medaka-gpu-error",
    )
    parse_result(failed, "medaka", expected_status="error")


TESTS = {
    "blastn": test_blastn,
    "fastp": test_fastp,
    "medaka-cpu": test_medaka_cpu,
    "medaka-gpu": test_medaka_gpu,
    "muscle": test_muscle,
    "phylip-ml": test_phylip_ml,
    "phylip-nj": test_phylip_nj,
    "porechop": test_porechop,
}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: run_container_tests.py TOOL IMAGE")
    tool, image = sys.argv[1:]
    if tool not in TESTS:
        raise SystemExit(f"Unknown integration test tool: {tool}")
    inspected = subprocess.run(
        ["docker", "inspect", "--format={{.Config.User}}", image],
        text=True,
        capture_output=True,
        check=False,
    )
    if inspected.returncode != 0:
        raise IntegrationFailure(f"Could not inspect {image}: {inspected.stderr}")
    configured_user = inspected.stdout.strip()
    if not configured_user or configured_user in {"0", "0:0", "root", "root:root"}:
        raise IntegrationFailure(
            f"{image} must default to a non-root user; configured user is {configured_user!r}"
        )
    with tempfile.TemporaryDirectory(prefix=f"dnasubway2-{tool}-") as temporary:
        CURRENT_WORKDIR = Path(temporary)
        (CURRENT_WORKDIR / "fastp").mkdir()
        TESTS[tool](image)
    print(f"PASS: {tool} container integration test", flush=True)
