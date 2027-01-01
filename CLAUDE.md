# Rules for this repo

## Red-green TDD for all features

We are following red-green TDD for all features.

1. **Red:** write the test first. Run it and see it fail for the expected reason.
2. **Green:** write the least code that makes it pass.
3. **Refactor:** clean up with the tests still passing.

- No feature code without a failing test that asks for it.
- A bug fix starts with a test that reproduces the bug.
- Never delete, skip or weaken a test to get green.

## Design rules

New and changed code follows these. Existing code that doesn't yet, including PRs 1 to 5, is fixed as it is
touched, test first.

### Object-oriented design

- Model each thing in the domain (part, joint, check, report) as a class that owns its data and behaviour.
- One class, one job. Depend on a small interface (`Protocol` or abstract class), not a concrete class.
- Every check implements the same `Check` interface. Adding a check adds a class; it doesn't edit a chain of `if`s.
- Prefer composition to inheritance.
- Keep state private. Value objects are frozen dataclasses.
- Module-level functions are for pure maths, private helpers and thin public entry points.

### Patterns

1. **Three verdicts.** A check returns `pass`, `fail` or `unknown`. A report is ok only if every requested
   check ran and passed. A warning is a `pass` with severity `warning`. A check skipped on request (fast
   mode, slicing off, touching or sliding pairs) is listed as skipped and doesn't affect ok. A non-finite
   computed value, a timeout or an unsupported case is `unknown`. Reports name each check that ran and its
   method (`proven`, `conservative`, `sampled`, `static`, `measured`).
2. **Reject bad input early.** Constructors and loaders refuse impossible values (unordered limits, duplicate
   names, non-finite numbers, inside-out meshes). A refused command writes no files. A result depends only
   on its inputs: earlier state, such as a sketch's last good shape, is passed in explicitly.
3. **Planted-fault tests.** Each check has a clean case and a deliberately broken case it must catch, over a
   range of sizes. Compare against a slow exact method where one exists.
4. **One report shape.** All packages return the same diagnostic: code, verdict, severity, message, value, limit, unit,
   location, method, source, fix. Exit codes: 0 pass, 1 fail, 2 unknown or couldn't run; `fail` beats `unknown`. No raw tracebacks;
   every error says how to fix it.
5. **Thin adapters.** Logic lives in the Python API. The command line and MCP tool only parse, call and print,
   and one test checks all three give the same verdict.
6. **One definition of shared things.** Joint, units, report and profiles are each defined once, in a small
   core package that depends on no other package here. Enforce the direction with import-linter in CI.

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
