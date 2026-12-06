# AI workflow

AI agents did the drafting, building and reviewing. The owner decided.

## Process

1. **Brief and goal.** An agent read the brief; the owner revised the goal until it was short and could be built as code.
2. **Plan.** The owner decided each to-do item. 5 agents reviewed the plan.
3. **Real-data scan.** A worker read the real headers once (aggregates only). It changed the plan, for example: compare each owner with themselves.
4. **Specs and code.** Agents wrote specs in parallel, reviewers checked them. Each item was built in its own working copy (a git worktree) and merged as one combined commit (squash merge).
5. **Owner approval** at each gate, then a pull request.

Criteria: simplicity, privacy, security, reproducibility, tests, plain language, honest limits.

## What agents could see

- **Default:** all public data.
- **Limited** when a check needs it: the privacy reviewer works blind (only `data/work/` and `deliverables/`, never `data/private/` or the key). Leak-test reviewers use synthetic test mailboxes only.
- **Customer data flips the default:** counts and synthetic test mailboxes only.
- **Known cost:** names from the public emails reached the model provider.

## How we kept output correct

- Tests on fake mailboxes run in CI.
- The leak scanner runs at the end of `make all`; a pre-commit hook scans every commit.
- An independent reviewer checked each spec and item; the owner approved each gate.
- Numbers in the presentation were checked against the report.
- Cleaning up code and tests, splitting the code into smaller files, and rerunning with a different secret key all gave a byte-identical report.

## What went wrong and was caught

1. **A row number that did not depend on the key** would have let an attacker re-identify 100% of people. A spec reviewer found it.
2. **`jane.a.doe` and `jane.b.doe`** would have been joined. A reviewer added a do-not-merge rule.
3. **The risk headline was wrong twice.** First it counted removed people as safe; the rewrite was wrong the other way. Final: no tested fix makes the coded network safe.
4. **The first finding was a retention artifact.** The owner found the result unclear. An agent's hypothesis (group conversations) was tested and rejected. The "circles grew" result came from which received emails people kept, so we rebuilt it on sent mail.
5. **Organization codes were dropped** when outsiders were removed. The owner caught it against the brief.
