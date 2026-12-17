.PHONY: lint check image test k8s

lint:
	ruff check .
	ruff format --check .
	@if command -v hadolint >/dev/null 2>&1; then hadolint image/Dockerfile; else echo "hadolint not found, skipped"; fi
	@if command -v shellcheck >/dev/null 2>&1; then shellcheck tools/*.sh deploy/*.sh deploy/k8s/base/scripts/*.sh; else echo "shellcheck not found, skipped"; fi

check:
	python3 tools/check_layers.py
	python3 tools/check_manifests.py
	python3 tools/check_forbidden.py
	python3 -m pytest tools/tests

image:
	docker build -f image/Dockerfile -t ohb:dev .

test:
	tools/run_tests.sh ohb:dev

k8s:
	tools/validate_k8s.sh
