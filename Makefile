PYTHON ?= python3

.PHONY: test test-import resvg package test-package
test: test-import

test-import:
	$(PYTHON) tests/test_import.py

resvg:
	$(PYTHON) scripts/resvg/build.py

package: resvg
	$(PYTHON) scripts/package.py

test-package: package
	$(PYTHON) tests/test_package.py
