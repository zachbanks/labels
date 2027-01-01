# Architecture and plan

## Goal

Fast label printing: one action, and a label comes out. The action can be a command,
a Home Assistant button or a phone shortcut.

## Shape

    clients:  iOS Shortcut | Home Assistant | scripts        label CLI
                    |  HTTPS + client token                      |
    API:      labels-api   (templates, checks, job queue)        |
                    ^  HTTP + agent token                        |
    agent:    labels-agent (holds the connections, prints)       |
                    |  one `p21 hold` process per printer        |
    printer:  p21 (p21studio)  -- Bluetooth -->  Nelko P21  <----+

| Module | Owns |
|---|---|
| `core.py` | The `TEMPLATES` table and the cleanup of values. Every front end uses it |
| `titlecase.py` | Title Case for the text |
| `templates/*.p21.json` | The label designs. The format belongs to p21studio |
| `jobs.py` | The queue: wait, expiry, the duplicate guard and the size limit |
| `api.py` | The REST API |
| `agent.py` | The loop: keep a link to each printer, ask the API for work, print |
| `holder.py` | One `p21 hold` process: the open connection to one printer. The only code that starts `p21` for the service |
| `config.py` | The TOML config and the secrets from the environment |
| `heartbeat.py` | The push to the uptime monitor |
| `cli.py` | The `label` command. It prints directly, without the service |

## Decisions

- **The API and the agent are two processes.** The agent calls the API over HTTP. So the API can run in a
  container, and the agent stays on a machine with Bluetooth. A Docker container on macOS cannot use Bluetooth.
- **The agent asks for work (poll).** The API never calls the agent, so the agent needs no open port.
- **The queue is in memory.** A job lives 2 minutes at most, so a restart loses little. There is no database.
- **The agent keeps a connection open to each printer that is on.** A new Bluetooth connection takes about
  5 seconds, and a scan before it takes 3 more. With the connection open, a label starts in about a second.
  The costs: the Nelko phone app cannot connect to a printer while the agent runs, and the agent tries to
  connect to each printer that is off, all the time.
- **One `p21 hold` process per printer.** A printer that is off or slow does not delay another printer, and
  the agent needs no threads for Bluetooth.
- **A print is never sent again.** The printer gives no confirmation, and a second send can waste a label.
- **The API fills the date and time** (the `datetime` value). The label shows the time of the request.
- **Printers belong to the agent config.** An address means something only on that machine: a MAC address on
  Linux, a per-machine UUID on macOS. The agent reports its aliases to the API.
- **All printer knowledge stays in p21studio** (protocol, Bluetooth, rendering). This repo does not copy it.

## Rules for growth

1. Front ends hold no label logic. They send a template name and values.
2. A new label is a template file plus one `Template` line in `core.py`. It needs no other change.
3. Printer code changes go to the p21studio fork, not here.
4. Do not add a layer before a second user of it exists.

## Roadmap

Each item is one branch and one PR.

1. **Move the API to a container** on the home server. The agent stays native; change `api_url` in its config.
2. **Home Assistant button** that calls `POST /print`.
3. **Form.** Pick a template, type the values, see the printers.
4. **`label` through the API**, so a terminal print also waits for a printer.
5. **Homebox.** Print the `hb` label from Homebox Go with the item name and ID.
6. **Linux.** Test the agent on Omarchy (Bluetooth Classic or BLE).
