"""Install one standalone POSIX command from the local source directory."""
import argparse
import os
from pathlib import Path
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local" / "bin",
                        help="destination directory (default ~/.local/bin)")
    parser.add_argument("--legacy-name", action="store_true",
                        help="install as oss-triage-checks for the Makefile target")
    args = parser.parse_args()
    if os.name != "posix":
        raise SystemExit("Use python3 -IB pr_checks.py directly on this platform.")
    dest = args.bin_dir / ("oss-triage-checks" if args.legacy_name else "oss-triage")
    try:
        source = Path(__file__).resolve().with_name("pr_checks.py").read_bytes()
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Publish only a complete file. link() never replaces an existing entry.
        with tempfile.NamedTemporaryFile(dir=dest.parent) as staged:
            staged.write(b"#!/usr/bin/env python3\n" + source)
            staged.flush()
            os.fchmod(staged.fileno(), 0o755)
            try:
                os.link(staged.name, dest)
            except FileExistsError:
                raise SystemExit(f"{dest} already exists. Choose another --bin-dir.") from None
    except OSError as exc:
        raise SystemExit(f"Could not install {dest}: {exc.strerror}") from None
    print(f"Installed {dest}")


if __name__ == "__main__":
    main()
