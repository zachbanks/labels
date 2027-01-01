# Architecture and plan

## Goal

Fast label printing: one action, and a label comes out. The action can be a command,
a form, a Home Assistant button or a phone shortcut.

## Today

    label (this repo)  ->  tt titlecase      Title Case for the text
                       ->  p21 print         render the template, send it over Bluetooth

- `src/labels/templates/*.p21.json`: the label designs. The format belongs to p21studio.
- `src/labels/cli.py`: the `TEMPLATES` table, input cleanup, and the calls to `tt` and `p21`.
- All printer knowledge (protocol, Bluetooth, rendering) stays in p21studio. This repo does not copy it.

## Planned shape

Each new front end must call the same print function, so a label looks the same from every entry point.

    front ends:  CLI  |  form (TUI)  |  REST API  ->  Home Assistant, iOS Shortcuts
                          |
    core:        print_label(template, values, printer)   one function, no user interface code
                          |
    printer:     p21 (p21studio)

Rules for growth:

1. Front ends hold no label logic. They collect values and call the core.
2. A new label is a template file plus one `Template` line. It needs no front-end change.
3. Printer code changes go to the p21studio fork, not here.
4. Do not add a layer before a second user of it exists. Split `cli.py` into a core module
   when the second front end arrives, not earlier.

## Roadmap

In order. Each item is one branch and one PR.

1. **Wait for the printer.** Today a print fails at once when the printer is off. Add an option
   that waits until the printer connects, then prints. The button and phone flows need this.
2. **Core module.** Move `print_label` out of `cli.py` when item 3 or 4 starts.
3. **Form.** Pick a template, type the values, see which printers are connected.
4. **REST API.** A small authenticated service on a machine in Bluetooth range of a printer.
   Home Assistant and iOS Shortcuts call it. p21studio already has a token-protected HTTP server;
   check if it is enough before writing a new one.
5. **More printers.** Name each printer and pick one per print.
6. **Homebox.** Print the `hb` label from Homebox Go with the item name and ID.
7. **Linux.** Test on Omarchy (Bluetooth Classic or BLE).

## Open decisions

- Which machine runs the REST API. It must stay on and sit within Bluetooth range of a printer.
- How the API authenticates callers. It must not be open on the network.
