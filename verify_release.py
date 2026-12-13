"""Refresh documentation in the frozen December release and replay it locally."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
CSV_HASH = "721e3ad4da8cc61f646040e897413f34845364e74a227c344e02f99395f238cc"
ZIP_HASH = "39ed28853cb226a3cf03539ff2beaf63b556f2a06e9a8adff2cd713c0f62128a"
DOCS = ("README.md", "docs/architecture.svg", "docs/playback.svg")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def main():
    source = ROOT / "code.zip"
    backup = ROOT / "code.before-readme.zip"
    data = ROOT / "dataset"
    check(digest(source) == ZIP_HASH, "Expected the audited CLI archive. No files replaced.")
    check(digest(ROOT / "output.csv") == CSV_HASH, "Submission CSV differs from the audited run.")
    check(not backup.exists(), "Backup already exists. Preserve it before proceeding.")
    check((data / "marketing_requests.csv").is_file(), "Missing kickoff dataset.")
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        work = Path(temp)
        candidate = work / "code.zip"
        with ZipFile(source) as old, ZipFile(candidate, "w", ZIP_DEFLATED) as new:
            check(old.testzip() is None, "Corrupt original archive.")
            for item in old.infolist():
                if item.filename not in DOCS:
                    new.writestr(item.filename, old.read(item))
            for name in DOCS:
                new.write(ROOT / "code" / name, name)
        with ZipFile(candidate) as archive:
            names = archive.namelist()
            check(len(names) == len(set(names)), "Duplicate archive path.")
            check(archive.testzip() is None, "Archive integrity check failed.")
            for name in (*DOCS, "solution.py", "cli.py", "requirements.txt",
                         "evaluation/evaluation.md", "evaluation/usage_report.md",
                         "evaluation/traces/scored.jsonl"):
                check(name in names, f"Missing {name}")
            archive.extractall(work / "code")
        # The archive expects the original dataset beside code/. Run the tests
        # against the checkout and the isolated batch replay with explicit paths.
        env = dict(os.environ, VISION_REQUEST_LIMIT="0", VISION_FREE_PROVIDER="")
        def run(folder, *args):
            subprocess.run([sys.executable, "-B", "-X", "utf8", *args],
                           check=True, cwd=folder, env=env)
        run(ROOT, "-m", "unittest", "discover", "-s", "code/tests")
        run(work, "code/solution.py", "--dataset", str(data), "--output", "replay.csv",
            "--reports", "reports")
        check(digest(work / "replay.csv") == CSV_HASH, "Replay CSV mismatch.")
        with (work / "replay.csv").open(encoding="utf-8", newline="") as stream:
            ids = [row["case_id"] for row in csv.DictReader(stream)]
        check(len(ids) == len(set(ids)) == 500, "Unexpected case coverage.")
        for folder in (work / "code/evaluation", work / "reports"):
            traces = (folder / "traces/scored.jsonl").read_text(encoding="utf-8").splitlines()
            check([json.loads(t)["case_id"] for t in traces] == ids, "Trace coverage mismatch.")
            for name in ("evaluation.md", "usage_report.md"):
                check(CSV_HASH in (folder / name).read_text(encoding="utf-8"), f"Wrong hash in {name}")
        check(digest(source) == ZIP_HASH and digest(ROOT / "output.csv") == CSV_HASH,
              "Input files changed during verification.")
        with backup.open("xb") as handle:
            handle.write(source.read_bytes())
        check(digest(backup) == ZIP_HASH, "Backup check failed.")
        os.replace(candidate, source)
        print("PASS | 500 identical predictions | updated code.zip SHA-256", digest(source))
        print("Previous archive retained as", backup.name)


if __name__ == "__main__":
    main()
