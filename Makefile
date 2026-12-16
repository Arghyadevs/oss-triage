PYTHON ?= python3
BINDIR ?= $(HOME)/.local/bin

.PHONY: test dist install-local
test:
	$(PYTHON) -B -m unittest discover -v

dist:
	$(PYTHON) -B build_release.py

# Optional standalone copy. Refuse to replace an existing file or symlink.
install-local:
	@$(PYTHON) -IB install.py --legacy-name --bin-dir "$(BINDIR)"
