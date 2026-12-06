SHELL := /bin/bash
RUN := uv run --frozen python -m enron_net
STAGE_TARGETS := ingest clean-step identity analyze risk report pdf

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
	$(MAKE) ingest clean-step identity analyze risk report pdf
	$(MAKE) leakscan

test:
	uv run --frozen ruff check .
	uv run --frozen ruff format --check .
	uv run --frozen pyright
	uv run --frozen pytest

clean:
	@echo 'warning: removes deliverables/PRESENTATION.md, deliverables/APPENDIX.md, the four PDFs in deliverables/ and deliverables/figures/; make all recreates them'
	rm -rf data/private data/work deliverables/PRESENTATION.md deliverables/APPENDIX.md deliverables/PRESENTATION.pdf deliverables/APPENDIX.pdf deliverables/DECISIONS.pdf deliverables/AI_WORKFLOW.pdf deliverables/figures

hooks:
	git config core.hooksPath .githooks

