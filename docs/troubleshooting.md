# Troubleshooting

Start with these three:

```bash
sakura health             # installation, storage, models, tools
sakura self-health        # timer, worker, reminders
```

and `?why`, which explains the last error.

## Installing

**`sakura: command not found`.** `~/.local/bin` is not in your `PATH`, or the folder that you installed from was moved. Run `./scripts/install.sh`
again from where it is now.

**`?` says `command not found`.** The line `source ~/.config/sakura/sakura.bash` is missing in `~/.bashrc`, or the terminal was open
before you added it. `sakura shell status` says what is active. In another shell than Bash, use `sakura ask`.

**`?` opens something strange.** There is a file with a one-letter name in this folder, and Bash put its name there. Write `'?'`.

**Ctrl+O or other keys do nothing at the prompt.** Your Python may be built with libedit instead of GNU readline, as standalone builds often are. Check it, and use the Python
of your distribution if it says `libedit`:

```bash
python3 -c 'import readline; print("libedit" if "libedit" in (readline.__doc__ or "") else "GNU readline")'
```

## Models

**`model unavailable`.** No server answers at the address in your settings. `sakura models` shows which address that is. Start your server, or
[the service](models.md#run-it-as-a-service).

**`model_verification_failed`.** The file was never checked, or it changed. Run `sakura models verify`. See
[why](models.md#why-sakura-checks-the-file).

**`metadata_incomplete`.** The entry in your settings has a `model_path` and lacks `license` or `package_files`. Compare it with
`sakura config init --stdout`.

**The first answer is slow.** The model is being loaded. The service frees its memory after 20 idle minutes.

**It forgets what I said.** The context is small. Type `new` for a new subject, or start the server with a larger context and set `context_length` to
the same number.

**It answers and does nothing.** The model may not be able to call tools, or it is too small for the request. Use the exact command, which is
in the [guides](README.md).

**`provider ... must be loopback`.** A provider with `locality = "local"` has to be on this computer. For anything else, see
[a cloud model](models.md#a-cloud-model).

## Reminders and jobs

**A reminder did not come.** `sakura self-health` names the reason. Most often the timer is not there:

```bash
systemctl --user status sakura-jobs.timer
systemctl --user enable --now sakura-jobs.timer
sakura jobs worker --once         # do now what is due
sakura jobs notifications         # what was shown or held back
```

**It was held back.** `sakura quiet off`, `sakura mute` and the `[sleep]` hours in `rules.toml` are the places to look.

**Nothing happens after logging out.** User timers stop then. `loginctl enable-linger` keeps them going.

## Approvals

**Exit code 2.** Something needs your yes. `sakura approvals list` shows it.

**`approval_invalid`.** It ran out, was used already, or what it was about has changed. Ask again.

**`capability_not_allowed`.** A [session](guide/automation.md#sessions-a-smaller-sakura) limits what is allowed. `sakura session stop` ends it.

## Files

**A folder cannot be indexed.** It is one of the closed places, contains one, or is inside a folder that you already added. `sakura docs status` and
`sakura never` say more.

**PDF or DOCX files are skipped.** `pdftotext` or `pandoc` is missing.

**A declared file has no effect.** One mistake switches the whole file off. `sakura remote`, `sakura local`, `sakura rules` and `sakura mcp` each say what is
wrong in theirs.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | done; also for a preview and `--help` |
| 1 | failed, or a wrong argument |
| 2 | needs an approval, or was denied; also a mistake in the command line |
| 3 | no model |
| 124 | the time for the question ran out |
| 130 | stopped with Ctrl-C |

## Reporting a problem

```bash
sakura --version
sakura diagnostics --out ~/sakura-diagnostics.json
```

The file has versions, counts, which tools are installed, and the state of storage, models and capabilities. It has no notes, conversations, document texts,
questions, answers, job logs or keys. Paths, user and computer names, addresses and anything that looks like a key are replaced.

Look through the file before you send it to anybody. Problems go to
[the issue tracker](https://github.com/coderkoala/sakura/issues). For security problems, read [SECURITY.md](../SECURITY.md#reporting) first.

To find out whether your data or the program is the cause, try the same in an empty home:

```bash
SAKURA_HOME=$(mktemp -d) sakura
```
