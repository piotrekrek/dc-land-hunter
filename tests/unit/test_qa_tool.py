"""scripts/dclh_qa.sh, the closed list of commands behind `ssh dclh-qa`, with stand-ins for docker and friends."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from dclh_pipeline.settings import REPO_ROOT

TOOL = REPO_ROOT / "scripts" / "dclh_qa.sh"
PATH_LINE = "export PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
REPORTS = ("sources", "powiaty", "scoring", "top100", "granice", "gpz")


@pytest.fixture
def run(tmp_path: Path):  # type: ignore[no-untyped-def]
    """Runs the tool with a fake `docker` that writes down how it was called."""
    calls = tmp_path / "calls"
    calls.write_text("")
    fakes = tmp_path / "bin"
    fakes.mkdir()
    (fakes / "docker").write_text(
        f'#!/bin/bash\nprintf "%s\\n" "$*" >>"{calls}"\n'
        'case "$*" in *"stat -c"*) echo "${FAKE_SIZE:-10}" ;; *" cat "*) echo "{}" ;; esac\n'
        'if [ "$2" = -i ]; then cat; fi\n'
    )
    (fakes / "journalctl").write_text(
        f'#!/bin/bash\necho "journalctl $*" >>"{calls}"\n'
        'case "$*" in *_TRANSPORT=kernel*) echo "kernel: Out of memory: Killed process 7" ;;\n'
        '  *) echo "1798000000.123456 host first line"; echo "1798000001.5 host next" ;; esac\n'
    )
    (fakes / "runuser").write_text('#!/bin/bash\nshift 3\nexec "$@"\n')
    for fake in fakes.iterdir():
        fake.chmod(0o755)
    body = TOOL.read_text()
    assert PATH_LINE in body
    script = tmp_path / "tool.sh"
    script.write_text(
        body.replace(PATH_LINE, f'export PATH="{fakes}:$PATH"')
        .replace("repo=/home/piotr/dc-land-hunter", f"repo={REPO_ROOT}")
        .replace("backups=/home/piotr/backups", f"backups={tmp_path}")
    )

    def call(asked: str, **env: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        calls.write_text("")
        done = subprocess.run(
            ["bash", str(script), asked], capture_output=True, text=True, timeout=30, env=os.environ | env
        )
        return done, calls.read_text().splitlines()

    return call


@pytest.mark.parametrize(
    "asked",
    [
        "bash",
        "sql select 1",
        "sources ../../etc/passwd",
        "sources; id",
        "jobs 100",
        "version --help",
        "scoring --write",
        "logs worker 5000",
        "logs worker -f",
        "logs db",
        "logs ../x 5",
        "logs worker 5 extra",
        "$(id)",
        "report sources",
        "qa_reports",
        "build",
    ],
)
def test_anything_outside_the_list_is_refused_before_docker_is_called(run, asked: str) -> None:  # type: ignore[no-untyped-def]
    done, calls = run(asked)
    assert done.returncode == 2
    assert calls == []
    assert "uid=" not in done.stdout + done.stderr


@pytest.mark.parametrize("name", REPORTS)
def test_a_report_only_prints_the_file_prepared_earlier(run, name: str) -> None:  # type: ignore[no-untyped-def]
    done, calls = run(name)
    assert (done.returncode, done.stdout) == (0, "{}\n")
    assert calls == [
        f"exec dclh-api-1 stat -c %s /data/qa/latest/{name}.json",
        f"exec dclh-api-1 cat /data/qa/latest/{name}.json",
    ]


def test_a_report_that_grew_too_large_is_not_printed(run) -> None:  # type: ignore[no-untyped-def]
    done, calls = run("top100", FAKE_SIZE=str(6 * 1024 * 1024))
    assert done.returncode == 3 and done.stdout == "" and len(calls) == 1


def test_version_and_resources_pass_the_host_facts_on_stdin(run) -> None:  # type: ignore[no-untyped-def]
    done, calls = run("version")
    assert done.returncode == 0, done.stderr
    assert "exec -i dclh-api-1 dclh qa version" in calls
    keys = [line.split("=")[0] for line in done.stdout.splitlines()]
    assert keys[:3] == ["checkout_commit", "expected_python", "expected_web"]
    done, calls = run("resources")
    assert done.returncode == 0, done.stderr
    assert "exec -i dclh-api-1 dclh qa resources" in calls
    assert {"cores", "load1", "mem_available_kb", "disk_free_kb"} <= {
        line.split("=")[0] for line in done.stdout.splitlines()
    }


def test_no_command_and_help_list_the_commands(run) -> None:  # type: ignore[no-untyped-def]
    for asked in ("", "help"):
        done, calls = run(asked)
        assert done.returncode == 0 and calls == []
        assert all(name in done.stdout for name in (*REPORTS, "jobs", "version", "resources"))


def test_the_host_sample_writes_one_line_of_numbers(tmp_path: Path) -> None:
    script = REPO_ROOT / "infra" / "host_sample.sh"
    for _ in range(2):
        subprocess.run(["sh", str(script)], check=True, env=os.environ | {"DCLH_DATA_DIR": str(tmp_path)})
    lines = (tmp_path / "qa" / "host_samples.csv").read_text().splitlines()
    assert len(lines) == 2
    assert all(len(line.split(",")) == 4 and all(p.isdigit() for p in line.split(",")) for line in lines)


DONE = "2026-12-29T07:20:01+01:00 backup 1.8G /b/dclh-nightly-20261229-0715.dump; kept 7\n"
SENT = "r2 backups/dclh-nightly-20261229-0715.dump 1855251129 B sha256\n0f0f\nusunięto 1 starszych\n"


@pytest.mark.parametrize(
    ("log", "upload"),
    [
        (SENT + DONE, "ok"),
        ("WARNING: R2 upload failed (exit 1); the dump is only on the local disk\n" + DONE, "failed"),
        ("R2 not configured: dump kept on the local disk only\n" + DONE, "not_configured"),
        (DONE, None),  # R2_UPLOAD=0 skips the upload and says nothing
        (SENT + DONE + DONE, None),  # the newest run counts, not the one before
        (SENT, None),  # a run that has not finished
        ("", None),
    ],
)
def test_an_upload_is_ok_only_when_the_log_proves_it(
    run, tmp_path: Path, log: str, upload: str | None
) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "backup.log").write_text(log)
    done, _ = run("resources")
    assert done.returncode == 0, done.stderr
    said = [ln for ln in done.stdout.splitlines() if ln.startswith("backup_upload=")]
    assert said == ([f"backup_upload={upload}"] if upload else [])


def test_out_of_memory_kills_are_counted_across_restarts(run) -> None:  # type: ignore[no-untyped-def]
    done, calls = run("resources")
    assert "oom_kills_7d=1" in done.stdout and "journal_from=1798000000" in done.stdout
    kernel = next(c for c in calls if "_TRANSPORT=kernel" in c)
    assert " -k" not in kernel and " -b" not in kernel  # both mean "this boot only"
