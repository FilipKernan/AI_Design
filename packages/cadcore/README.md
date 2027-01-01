# cadcore

What the packages share. It imports none of them, and CI checks that with import-linter.

| Module | Holds |
| --- | --- |
| `report` | verdicts, diagnostics, the report, the `Check` interface |
| `joint` | `RotatingJoint` |
| `mesh` | `sealed`, which closes tessellated curved parts |
| `units` | the unit table |
| `profiles` | printer and filament profiles |

## Reports

Every tool returns `subject`, `verdict`, `ok`, `checks`, `diagnostics` and `skipped`.

| Verdict | Means | Exit code |
| --- | --- | --- |
| `pass` | checked and fine, warnings allowed | 0 |
| `fail` | checked and wrong | 1 |
| `unknown` | couldn't be decided, or the command couldn't run | 2 |

`fail` beats `unknown`. A diagnostic has `code`, `verdict`, `severity`, `message`, `value`, `limit`, `unit`,
`location`, `method`, `source` and `fix`. Methods are `proven`, `conservative`, `sampled`, `static` or `measured`.
