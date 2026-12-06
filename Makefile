SHELL := /bin/bash
RUN := uv run --frozen python -m enron_net
STAGE_TARGETS := ingest clean-step identity analyze risk report

.PHONY: setup key download all test clean hooks leakscan $(STAGE_TARGETS)

setup:
	uv sync --frozen

key:
	$(RUN) key

download:
	scripts/download.sh

$(filter-out clean-step,$(STAGE_TARGETS)):
	$(RUN) $@

clean-step:
	$(RUN) clean

leakscan:
	$(RUN) leakscan

all: setup
	$(RUN) key --if-missing
	scripts/download.sh
	$(MAKE) ingest clean-step identity analyze risk report
	$(MAKE) leakscan

test:
	uv run --frozen ruff check .
	uv run --frozen ruff format --check .
	uv run --frozen pyright
	uv run --frozen pytest

clean:
	@echo 'warning: removes deliverables/PRESENTATION.md and deliverables/figures/; make all recreates them'
	rm -rf data/private data/work deliverables/PRESENTATION.md deliverables/figures

hooks:
	git config core.hooksPath .githooks

