# labels

The `label` command prints my label templates on the Nelko P21 printers.

`label` fills a template and hands it to `p21`
([my fork of p21studio](https://github.com/zachbanks/p21studio)), which renders and prints it.
`tt titlecase` ([texttool](https://github.com/zachbanks/texttool)) puts the text in Title Case.

## Print

| Label | Command | Prints |
|---|---|---|
| Text | `label text garage bin 4` | `Garage Bin 4`, sized to fit and centered |
| Homebox | `label hb 000-0123 drill bits` | `Drill Bits` on line 1, `HB ID: #000-0123` on line 2 |
| PIS time stamp | `label pis` | `PIS: 2027-01-01 10:34:23` |
| Time stamp | `label time` | `2027-01-01 10:34:23` |

- Text goes to Title Case. `--raw` keeps it as typed: `label text --raw eBay returns`.
- `\n` starts a new line: `label text 'line one\nline two'`.
- Long text wraps and shrinks to fit.
- The exit code is 0 when the printer accepted the label. Other codes come from `p21` (3: not ready, 4: no connection).

Try a label without a printer. This saves a PNG and uses no label:

    P21_DEVICE=mock: label text garage bin 4

## Install

1. Install `p21` and `tt`, and set the printer with `p21 scan` and `p21 use <device>`.
2. Install `label`:

       uv tool install -e ~/Code/labels

## Templates

`src/labels/templates/` holds one `<name>.p21.json` file per template.
The format is in the p21studio `AGENTS.md`. The canvas is 284 x 96 dots for a 14 x 40 mm label.

Add a template:

1. Write `src/labels/templates/<name>.p21.json`. Use `{{name}}` for each value.
2. Add a `Template` line to `TEMPLATES` in `src/labels/cli.py`. A test fails if a file has no command.
3. Render it on the mock printer and look at the PNG before you print a real label.

## Develop

    uv sync
    uv run pytest
    uv run ruff check . && uv run ruff format --check .
    uv run basedpyright src tests

The tests use a fake runner, so they print nothing. Four tests run the real `tt` and `p21` on the mock printer.
They skip when those commands are not installed.

Each change gets a branch, a worktree in `.worktrees/<branch>` and a PR. Commit messages are in English.
