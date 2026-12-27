# Optional dotfiles machine-profile integration

Sakura is independent of the private `~/dotfiles` repository and never imports its code
or requires it at runtime. Dotfiles may optionally produce a versioned local JSON
machine profile (contract coordinated with `dotfiles/contracts/sakura/machine-profile.v1.schema.json`).

## Contract

- **Schema name:** `sakura.machine-profile`
- **Schema version:** integer `1`
- **Default path:** `$XDG_CONFIG_HOME/sakura/machine-profile.json`
  (defaults to `~/.config/sakura/machine-profile.json`)
- **Sakura override:** `SAKURA_MACHINE_PROFILE` (alias `SAKURA_MACHINE_MANIFEST`)
- **Sakura schema copy:** `schemas/machine-profile.v1.schema.json` (independent copy of
  the contract shape)
- **Producer:** optional dotfiles export command (for example
  `dotfiles-sakura export`); Sakura does not invoke the producer automatically.

The profile declares hardware, runtimes, tooling, deterministic dotfiles commands,
gateway namespaces, inference endpoints/models/roles/resource budget, and safety policy
flags. It **must contain no secrets, keys, credentials or age-encrypted material**.
Contract policy requires `secrets_omitted: true` and `encrypted_files_indexed: false`;
Sakura additionally rejects secret-like keys and `.age` paths.

Example minimal structure (see schema for full fields):

```json
{
  "schema": "sakura.machine-profile",
  "schema_version": 1,
  "producer": {"tool": "dotfiles-sakura", "version": "1.0.0"},
  "machine": {
    "hostname": "example",
    "os": {"name": "Linux", "version": "24.04", "kernel": "7.0.0", "arch": "x86_64"}
  },
  "hardware": {
    "cpu": {"model": "AMD Ryzen 7", "arch": "x86_64", "logical_cpus": 16, "physical_cores": 8},
    "memory": {"total_mib": 30720, "available_mib": 20000, "swap_mib": 0},
    "gpus": [{"vendor": "nvidia", "name": "RTX 4060 Laptop GPU", "vram_mib": 8188}],
    "storage": [{"name": "root", "path": "/", "total_gib": 938, "available_gib": 200}],
    "container_runtimes": []
  },
  "runtimes": {"llama_cpp": {"available": true, "version": "1.2.0"}},
  "tooling": {"language_servers": [], "formatters": [], "linters": [], "tests": [], "project_tools": []},
  "commands": [],
  "gateway_namespaces": [],
  "inference": {
    "endpoints": [{"runtime": "llama_cpp", "url": "http://127.0.0.1:8080/v1", "loopback_only": true}],
    "models": [],
    "roles": {},
    "resource_budget": {"vram_total_mib": 8188, "vram_free_mib": 7000, "ram_total_mib": 30720, "ram_available_mib": 20000},
    "cloud_fallback": false,
    "auto_download_on_shell_start": false
  },
  "policy": {"secrets_omitted": true, "encrypted_files_indexed": false, "no_shell_sourcing": true}
}
```

## Consumption rules

1. **Untrusted JSON only:** Sakura reads the file as bounded JSON (`MAX_MANIFEST_BYTES`),
   never sources, evaluates or executes it, and never reads `.age` files or secret
   material.
2. **Graceful degradation:** `load_manifest` returns `ok`, `absent`, `invalid`,
   `outdated` (file mtime older than 30 days by default; legacy timestamp manifests also
   supported) or `incompatible` (unsupported schema version). Absent/malformed/outdated/
   incompatible manifests never block startup, gateway, capabilities, memory or jobs;
   `sakura manifest show` and `sakura health` report warnings.
3. **Optional deterministic commands:** `commands` entries declared by the versioned
   contract are exposed read-only via `sakura manifest commands` (`name`, `namespace`,
   `path`, `available`, `operations`, `dependencies`, `invocation`) and the typed
   read-only bridge (`sakura manifest bridge|namespaces|resolve`, gateway
   `manifest ...`, `?<namespace>` preview routes). Sakura never executes manifest paths
   or `invocation` strings automatically (no subprocess); `resolve`/`?` only print the
   exact shell-quoted command line for explicit user action. There is no hard dependency
   on the dotfiles repository.
4. **No model-authority conflict:** model roles and providers remain solely in Sakura's
   `config.toml`. Machine-profile `inference` data is informational and must declare
   `cloud_fallback: false`; Sakura never imports role assignments or enables cloud fallback
   from it.

## Verification

```bash
sakura manifest show
sakura manifest validate
sakura manifest commands --json
sakura manifest bridge --json
sakura manifest namespaces
sakura manifest resolve dotfiles doctor
sakura health --json
```

## Commands and namespaces from the profile (read-only)

The optional versioned machine manifest (`sakura.machine-profile` v1) declares
`commands` and `gateway_namespaces`. `sakura manifest bridge`, `manifest namespaces`,
`manifest resolve`, gateway `manifest ...`, `?<namespace>` routes and completion read
those declarations through a typed, strictly read-only bridge:

```bash
sakura manifest bridge --json          # sakura.manifest-bridge/v1: typed namespaces/commands + warnings
sakura manifest namespaces             # declared + command-derived namespaces
sakura manifest resolve dotfiles doctor  # prints exact argv/command line only
sakura manifest resolve dotfiles-build test --arg=--json
sakura dispatch -- ?build test          # typed preview route via ? namespace
sakura dispatch -- ?core                # namespace/command/operation discovery
```

- **Typed declarations:** command names/namespaces/operations must be safe identifiers
  (`[a-z0-9][a-z0-9_-]{0,63}`); operations form the allowed enum; dependencies/deprecated/
  invocation are typed fields; paths must be absolute and are checked against the
  executable file (sensitive paths rejected) for `runnable`. Gateway namespaces validate
  `?name` aliases, skill ids and descriptions; descriptions/invocation are cleaned of
  control characters. Invalid/duplicate entries are ignored with bridge warnings, never
  crashed on.
- **Typed routes:** declared gateway namespaces and command namespaces are merged; command
  namespaces become `?<namespace>` routes. `?<namespace>` shows metadata/commands;
  unique-command namespaces accept `?<namespace> <operation> [tokens...]`; multi-command
  namespaces accept `?<namespace> <command> <operation> [tokens...]`. Extra tokens are
  bounded (max 32, <=512 chars, no control chars), never shell-evaluated, and no model/
  planner tool exposes this bridge.
- **Built-ins always win:** `?sakura`, `?sysadmin`, `?music`, `?files`, `?git` keep their
  deterministic typed routing even when a manifest declares the same name/alias; manifest
  metadata for shadowed namespaces remains discoverable and is marked
  `shadowed_by_builtin`/`(built-in wins)`.
- **No auto-execution ever:** `manifest bridge|commands|namespaces|resolve`, gateway
  help/`manifest ...`, `?<namespace>` routes and completion only read/validate/resolve
  declarations. They never call `subprocess`, execute manifest `path`/`invocation` text,
  or run commands on manifest load/refresh/gateway start. `resolve` prints the exact
  shell-quoted command line for explicit user action only (`execution: "disabled"`).
- **Graceful degradation:** absent/malformed/outdated/incompatible manifests yield an
  empty bridge (`usable=false`, warnings) and never block built-ins, gateway, CLI, jobs,
  memory or docs; `manifest resolve`/invalid routes return clear errors (exit 1);
  gateway `manifest`/`manifest commands`/`manifest namespaces` report warnings.
- **Schema:** bridge JSON/output uses `schema_version: "sakura.manifest-bridge/v1"`,
  `execution: "disabled"`, `manifest` source status/schema version/warnings, typed
  `namespaces` and (for `bridge`) `commands`; completion candidates include manifest
  namespace aliases and manifest subcommands.
