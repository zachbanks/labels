# labels

My label templates for the Nelko P21 printers. The `p21` command
([my fork of p21studio](https://github.com/zachbanks/p21studio)) renders and prints them.

## Print

| Label | Command |
|---|---|
| Text, sized to fit and centered | `label Garage bin 4` |
| Two lines | `label 'Line one\nLine two'` |
| Date and time stamp | `p21 print -T pis` |

`label` is a shell function in my dotfiles. It runs `p21 print -t "<text>"`.

## Templates

`templates/` holds one `<name>.p21.json` file per template. `p21 print -T <name>` prints one.
`p21` reads its templates from this folder through a symlink.

Set up the symlink on a new machine:

    # macOS
    ln -s ~/Code/labels/templates ~/Library/Application\ Support/p21studio/templates

On Linux, run `p21 template list` to see the folder that `p21` uses, and link that folder.

## Add or change a template

1. Write `templates/<name>.p21.json`. The format is in the p21studio `AGENTS.md`.
2. Render it without a printer: `p21 print -T <name> -d mock: --json`. Open the PNG from `mock_png`.
3. Print one label, then commit.
