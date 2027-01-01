# Rules for this repo

## Red-green TDD for all features

We are following red-green TDD for all features.

1. **Red:** write the test first. Run it and see it fail for the expected reason.
2. **Green:** write the least code that makes it pass.
3. **Refactor:** clean up with the tests still passing.

- No feature code without a failing test that asks for it.
- A bug fix starts with a test that reproduces the bug.
- Never delete, skip or weaken a test to get green.

## Commands

    uv sync          # install
    uv run pytest    # all packages

## Layout

- `packages/<name>/src` and `packages/<name>/tests`: one folder per package
- `parts/`: parametric parts; `tests/`: their tests and the fit tests
- `config/`: sizes

## Conventions

- Lengths are mm, masses g. Metres and kg only in exported robot files.
- GPL and AGPL tools (PrusaSlicer, Gmsh, CalculiX) run as separate programs and are never imported.
- build123d stays at 0.13; 0.15 breaks the fastener library.
