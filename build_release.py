"""Create an offline, reproducible source ZIP from the reviewed file list."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from pr_checks import VERSION


ROOT = Path(__file__).resolve().parent
NAME = f"oss-triage-{VERSION}"
EXECUTABLES = {"oss-triage", "oss-triage-checks"}
FILES = (
    ".gitattributes",
    ".github/ISSUE_TEMPLATE/incorrect-result.md",
    ".github/pull_request_template.md",
    ".github/workflows/tests.yml",
    ".gitignore",
    "CASES.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "Makefile",
    "README.md",
    "USAGE.md",
    "build_release.py",
    "install.py",
    "integrations/oss-triage-checks/SKILL.md",
    "oss-triage",
    "oss-triage-checks",
    "pr_checks.py",
    "test_brief.py",
    "test_checks.py",
    "test_diff.py",
    "test_install.py",
    "test_queue.py",
    "test_release.py",
    "test_workflows.py",
    "triage-queue.png",
)


def archive_bytes():
    """Exclude untracked local files, host timestamps and compressor differences."""
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for name in FILES:
            src = ROOT / name
            if src.resolve() != src or not src.is_file():
                raise ValueError(f"Expected a regular source file at {name}")
            info = ZipInfo(f"{NAME}/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100755 if name in EXECUTABLES else 0o100644) << 16
            archive.writestr(info, src.read_bytes())
    return output.getvalue()


def write_once(path, data):
    try:
        with path.open("xb") as output:
            output.write(data)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise SystemExit(f"Refusing to overwrite {path}. Move the old file first.")


def main():
    data = archive_bytes()
    dest = ROOT / "dist"
    if dest.is_symlink():
        raise SystemExit("Refusing to write through a dist symlink.")
    dest.mkdir(exist_ok=True)
    path = dest / f"{NAME}.zip"
    checksum = f"{sha256(data).hexdigest()}  {path.name}\n"
    write_once(path, data)
    write_once(dest / f"{path.name}.sha256", checksum.encode("ascii"))
    print(checksum, end="")


if __name__ == "__main__":
    main()
