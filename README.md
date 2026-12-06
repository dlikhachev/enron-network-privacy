# enron-network-privacy

## Description

Turns the public Enron email headers into a pseudonymized communication network, finds how Enron's internal communication changed in 2001, and tests whether people can still be recognised. Headers only: no email text or subject is ever read. Results and the 15-minute presentation: [deliverables/PRESENTATION.md](deliverables/PRESENTATION.md).

## Project structure

```
deliverables/  PRESENTATION.md and APPENDIX.md (results and technical appendix, written by the code), DECISIONS.md, AI_WORKFLOW.md, a PDF of each of the four (made by `make pdf`), figures/
src/enron_net/ the code: ingest, clean, identity, analyze, risk, report
tests/         tests on small fake mailboxes
scripts/       download and checksum script
Makefile       all commands
data/          created by `make all`, never committed (private)
```

## Setup and run

Needs [uv](https://docs.astral.sh/uv/), make, Python 3.12, about 4 GB RAM and 1 GB disk.

```
make all    # one command: install, create key, download, run, leak scan
make test   # all tests, no download needed
```

The secret key is created outside the repo (`~/.config/enron_net/hmac.key`); back it up.
Already have the archive? `RAW=/path/enron_mail_20150507.tar.gz make all`.
