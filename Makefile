PYTHON ?= python3
BINDIR ?= $(HOME)/.local/bin
TARGET = $(BINDIR)/oss-triage-checks

.PHONY: test dist install-local
test:
	$(PYTHON) -B -m unittest discover -v

dist:
	$(PYTHON) -B build_release.py

# Optional standalone copy. Refuse to replace an existing file or symlink.
install-local:
	@mkdir -p "$(BINDIR)"
	@$(PYTHON) -I -B -c 'from pathlib import Path; import sys; src = Path("pr_checks.py").read_bytes(); dest = Path(sys.argv[1]); out = dest.open("xb"); out.write(b"#!/usr/bin/env python3\n" + src); out.close(); dest.chmod(0o755)' "$(TARGET)"
