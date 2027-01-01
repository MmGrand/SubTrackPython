"""Audit every locked dependency and scan Git history plus the current checkout."""

import json
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path


def audit(directory: Path) -> None:
    packages = tomllib.loads(Path("uv.lock").read_text(encoding="utf-8"))["package"]
    pins = []
    for package in packages:
        if package["source"] == {"virtual": "."}:
            continue
        if "registry" not in package["source"]:
            raise SystemExit(f"Review non-registry package: {package['name']}")
        pins.append(f"{package['name']}=={package['version']}")
    requirements = directory / "requirements.txt"
    requirements.write_text("\n".join(pins) + "\n", encoding="utf-8")
    report = directory / "audit.json"
    subprocess.run(
        [
            "uv",
            "tool",
            "run",
            "--python",
            "3.14",
            "pip-audit@2.10.0",
            "--disable-pip",
            "--no-deps",
            "--strict",
            "--progress-spinner",
            "off",
            "-r",
            str(requirements),
            "-f",
            "json",
            "-o",
            str(report),
        ],
        check=True,
    )
    results = json.loads(report.read_text(encoding="utf-8"))["dependencies"]
    if (
        not pins
        or len(results) != len(pins)
        or any(row.get("skip_reason") or row["vulns"] for row in results)
    ):
        raise SystemExit("Incomplete or unsafe pip-audit report")
    print(f"pip-audit: {len(results)} pinned packages checked")


def scan(directory: Path) -> None:
    version = subprocess.check_output(["gitleaks", "version"], text=True).strip()
    if version != "8.24.3":
        raise SystemExit("Install Gitleaks 8.24.3")
    if subprocess.check_output(["git", "rev-parse", "--is-shallow-repository"]).strip() != b"false":
        raise SystemExit("Fetch full history before scanning")
    subprocess.run(["gitleaks", "git", "--redact=100", "--log-opts=--all", "."], check=True)
    # Include pending changes without copying ignored files such as .env or virtual environments.
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    )
    checkout = directory / "checkout"
    for name in files.decode("utf-8").split("\0"):
        if not name:
            continue
        source = Path(name)
        if source.is_file() and not source.is_symlink():
            target = checkout / source
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    subprocess.run(["gitleaks", "dir", "--redact=100", str(checkout)], check=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        scan(Path(work))
        audit(Path(work))
