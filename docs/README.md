# Sakura documentation

New here? Read [Getting started](getting-started.md), then [Asking](guide/asking.md) and
[Privacy and safety](privacy-and-safety.md). The rest is there for when you need it.

## Basics

| | |
| --- | --- |
| [Getting started](getting-started.md) | requirements, install, reminders, update, remove, coming from 1.x |
| [Asking](guide/asking.md) | `?`, the gateway, questions without a model, pipes, conversations, personas |
| [Privacy and safety](privacy-and-safety.md) | approvals, undo, what leaves the computer, limits, secrets, your data |

## Guides

| | |
| --- | --- |
| [Talking](guide/talking.md) | speaking to Sakura, "Hey Sakura", its voice, what a spoken yes can do |
| [Your day](guide/your-day.md) | tasks, calendar, reminders, focus, briefs, goals, wellbeing |
| [Records and money](guide/records-and-money.md) | bills, habits, medicine, warranties, renewals, budgets, invoices, trips |
| [People and mail](guide/people-and-mail.md) | contacts, mail, drafts, waiting for answers, promises, meetings |
| [Notes and documents](guide/notes-and-documents.md) | notes, capture inbox, document search, voice, saved pages, looking back |
| [Files and media](guide/files-and-media.md) | tidying, PDFs, filing papers, receipts, photos, faces |
| [This computer](guide/this-computer.md) | check-ups, updates, settings, backups, phone, desktop |
| [Other computers](guide/other-computers.md) | declared commands over `ssh`, plans, reports |
| [Automation](guide/automation.md) | jobs, rules, routines, tasks, commands of your own |
| [Web and other programs](guide/web-and-programs.md) | web search, feeds, watched pages, the browser window, MCP servers |
| [Code](guide/code.md) | repositories, GitHub, incidents, the coding agent |
| [Nepal](guide/nepal.md) | Bikram Sambat, festivals, tax dates, lakh and crore, Nepali text |

## Reference

| | |
| --- | --- |
| [Configuration](configuration.md) | `config.toml`, the other files, environment variables |
| [Models](models.md) | connecting a model, verifying it, running it as a service |
| [Commands](reference/commands.md) | every command with its options, generated from the program |
| [Capabilities](reference/capabilities.md) | every capability with its arguments and risk, generated from the program |
| [Troubleshooting](troubleshooting.md) | what to do when something does not work, exit codes, diagnostics |

## For developers

| | |
| --- | --- |
| [Contributing](../CONTRIBUTING.md) | tests, style, adding a capability, documentation |
| [Repository guide](../AGENTS.md) | what is in which file, and the rules of the code |
| [Architecture](rebuild/ARCHITECTURE.md) | module map, execution flow, database |
| [Writing capabilities](../examples/capabilities/README.md) | the kit, with worked examples |
| [Machine profile](integration/dotfiles-manifest.md) | telling Sakura about commands of your own dotfiles |
| [Atuin and ble.sh](integration/atuin-blesh.md) | using both together with `?` |

[`rebuild/`](rebuild/) holds the specifications, measurements and decisions from when Sakura was rebuilt. They say why
something is as it is, on the day it was written. Where they differ from the guides, the guides are right.
