# labels

Print label templates on Nelko P21 Bluetooth label printers, without the phone app.

- The `label` command prints from a terminal.
- The print service takes requests over HTTP from a phone, Home Assistant or a script.
  A label waits for a printer to come on, then prints.

`label` fills a template and hands it to `p21`
([my fork of p21studio](https://github.com/zachbanks/p21studio)), which renders and prints it.

## Print

| Label | Command | Prints |
|---|---|---|
| Text | `label text garage bin 4` | `Garage Bin 4`, sized to fit and centered |
| Text with date | `label dated garage bin 4` | `Garage Bin 4` on line 1, `2027-01-01` small on line 2 |
| Homebox | `label hb 000-0123 drill bits` | `Drill Bits` on line 1, `HB ID: #000-0123` on line 2 |
| PIS time stamp | `label pis` | `PIS: 2027-01-01 10:34:23` |
| Time stamp | `label time` | `2027-01-01 10:34:23` |
| Date stamp | `label date` | `2027-01-01` |

- Text goes to Title Case. Words that already have a capital letter stay as typed (`eBay`, `USB-C`).
  `--raw` keeps all the text as typed: `label text --raw see notes`.
- `--caps` prints the text in capital letters: `label text --caps garage bin`.
- `--border` draws a line around the label: `label text --border garage bin`. It works with every template.
- `--copies 3` prints three labels: `label pis --copies 3`.
- `\n` starts a new line: `label text 'line one\nline two'`.
- Long text wraps and shrinks to fit.
- The exit code is 0 when the printer accepted the label. Other codes come from `p21` (3: not ready, 4: no connection).

Try a label without a printer. This saves a PNG and uses no label:

    P21_DEVICE=mock: label text garage bin 4

## Print service

The service has two parts. They can run on one machine.

- `labels-api`: the REST API. It checks the token, cleans the values and holds the queue.
- `labels-agent`: the print agent. It runs in Bluetooth range of the printers. It takes jobs from the API,
  waits for a printer to come on, and prints with `p21`.

### Requests

Every request except `/health` needs the header `Authorization: Bearer <client token>`.

| Request | Does |
|---|---|
| `GET /health` | Answers `{"status": "ok"}`. No token |
| `GET /templates` | Lists the templates, their fields and the default template |
| `GET /printers` | Lists the printer aliases and the time since the agent last asked for work |
| `POST /print` | Queues one label and answers with the job |
| `POST /reprint` | Queues a copy of the last label, with the time stamp of the first print. The optional body `{"copies": 3}` prints more than one. The service forgets the last label when it restarts |
| `GET /jobs/<id>` | Gives the job status: `queued`, `printing`, `printed`, `failed` or `expired` |

    curl -X POST https://<host>/print \
      -H "Authorization: Bearer $LABELS_CLIENT_TOKEN" -H "Content-Type: application/json" \
      -d '{"template": "hb", "values": {"text": "drill bits", "id": "000-0123"}}'

`POST /print` takes these keys. All are optional.

| Key | Meaning |
|---|---|
| `template` | The template name. Without it, the default template prints |
| `values` | The template fields, for example `{"text": "garage bin 4"}` |
| `printer` | A printer alias. Without it, the first printer that is on prints |
| `raw` | `true` keeps the text as typed (no Title Case) |
| `caps` | `true` prints the text in capital letters |
| `border` | `true` draws a line around the label. Without it, the `border` setting decides (default: no line) |
| `copies` | How many labels to print, 1 to 10 (default: 1). The time stamp is the same on each |

Rules that save labels:

- A job waits 2 minutes for a printer. Then it expires and never prints.
- An identical request in 5 seconds is refused (409).
- At most 5 jobs wait at one time (429).
- A print is sent one time. A failed or unclear print is reported in the job and is not sent again.
- The date and time on a label is the time of the request, not the time the printer came on.
- `printed` means the printer accepted the label. The printer does not report that paper came out.
- The agent keeps the Bluetooth connection to each printer open, so a label prints in a few seconds.
  While the agent runs, the Nelko phone app cannot connect to those printers. Stop the agent to use the app.

### Set up

1. Copy [deploy/config.example.toml](deploy/config.example.toml) to `~/.config/labels/config.toml`.
   Run `p21 scan` with each printer on, and give each one an alias under `[printers]`.
2. Copy [deploy/env.example](deploy/env.example) to `~/.config/labels/env`, run `chmod 600` on it, and fill it in.
   The tokens are secrets. Make each one with `openssl rand -hex 32`.
3. Start both parts: `labels-api` and `labels-agent`. Each reads the config file and the environment.
   On macOS, [deploy/launchd](deploy/launchd) has a service file for each part:

       cp deploy/launchd/*.plist ~/Library/LaunchAgents/
       launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.zachbanks.labels-api.plist
       launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.zachbanks.labels-agent.plist

   The logs are in `~/.local/state/labels/`. macOS can ask to allow Bluetooth the first time.
4. Do not open the API port to the network. Put it behind HTTPS that only your devices can reach, for example
   `tailscale serve --bg http://127.0.0.1:8721`.
5. Optional: put an Uptime Kuma push URL for each part in the `env` file. Each part pushes one time per minute.
   The agent pushes only while it can reach the API. A printer that is off does not stop the pushes.

### iOS Shortcut

1. Add the action **Get Contents of URL**. URL: `https://<host>/print`. Method: POST.
2. Headers: `Authorization` = `Bearer <client token>`.
3. Request Body: JSON. Add `template` (Text). For `text` or `hb`, add `values` (Dictionary) with `text` and `id`.
   Use **Ask for Input** for a value that changes.
4. Add **Show Result** to see the answer.

## Install

1. Install `p21` from [the fork](https://github.com/zachbanks/p21studio).
2. Turn the printer on, close the Nelko phone app, then run `p21 scan` and `p21 use <device>`.
3. Install `label`:

       git clone https://github.com/zachbanks/labels
       uv tool install -e labels

   This installs `label`, `labels-api` and `labels-agent`.

## Templates

`src/labels/templates/` holds one `<name>.p21.json` file per template.
The format is in the p21studio `AGENTS.md`. The canvas is 284 x 96 dots for a 14 x 40 mm label.
The text that you type prints in Inter. Dates, times and IDs print in Roboto, which gives every digit the same width.
Install both (`brew install --cask font-inter font-roboto`); without a font, `p21` warns and uses its default font.

Add a template:

1. Write `src/labels/templates/<name>.p21.json`. Use `{{name}}` for each value.
2. Add a `Template` line to `TEMPLATES` in `src/labels/cli.py`. A test fails if a file has no command.
3. Render it on the mock printer and look at the PNG before you print a real label.

## Develop

    uv sync
    uv run pytest
    uv run ruff check . && uv run ruff format --check .
    uv run basedpyright src tests

The tests use a fake runner, so they print nothing. Four tests run the real `p21` on the mock printer.
They skip when `p21` is not installed.

Try the service without a printer: set `test = "mock:"` under `[printers]`. Each print saves a PNG.

Each change gets a branch, a worktree in `.worktrees/<branch>` and a PR. Commit messages are in English.

The plan for new front ends (form, REST API, Home Assistant, phone) is in [docs/architecture.md](docs/architecture.md).

## Credits

This project prints nothing by itself. It stands on this work:

- [p21studio](https://github.com/mocchan0221/p21studio) by mocchan0221 (MIT). It renders every label and talks
  to the printer. `label` calls its `p21` command, and the template format is its format.
- [nelko-p21-print](https://github.com/merlinschumacher/nelko-p21-print) by Merlin Schumacher. It is the original
  reverse engineering of the P21 protocol, which p21studio builds on.

This project is not affiliated with Nelko.

## License

MIT. See [LICENSE](LICENSE).
