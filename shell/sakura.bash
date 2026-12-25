# shellcheck shell=bash
# Sakura Bash integration: the single `?` assistant namespace plus completion.
#
# Usage in ~/.bashrc (or any sourced shell config):
#   source ~/.local/share/sakura/sakura.bash   # path printed by scripts/install.sh
#
# `?` forms:
#   ?                       open the discoverable gateway
#   ?sakura                 open the discoverable gateway
#   ?why                    explain the latest recorded error
#   ?recap                  what Sakura did today
#   ?status                 one-line host, model role and web-mode summary
#   ?sysadmin restart nginx deterministic typed capability (service.restart)
#   ?sysadmin status        deterministic read-only status
#   ?music convert a.mp3 to opus
#   ?files find large PDFs
#   ?git status
#   ? <natural language>    optional model planner (local, no cloud fallback)
#
# `?namespace` tokens are not ordinary executables; command_not_found_handle routes
# only `?*` tokens to Sakura and delegates all other unknown commands to the previous
# handler (or standard shell 127 behavior). Arguments are passed quoted, never eval'd.
#
# History/keybinding neutrality (R8):
#   Sakura never writes history or sets HISTFILE/HIST*, preexec_functions/precmd_functions,
#   or line-editor key bindings. Bash history and Atuin remain the user's source of truth.
#   In an interactive shell it prepends one PROMPT_COMMAND hook that exports only the last
#   command line and exit status for Sakura (never its output); opt out with
#   SAKURA_SHELL_CONTEXT=0. Non-interactive shells and `bash -c` are left untouched.
#   `?` command lines are recorded like any other command unless the user opts out
#   (leading space or Atuin history_filter).
#   Atuin is optional and must be initialized by the user's config; ble.sh is optional,
#   never bundled/downloaded/sourced here, and keeps ownership of its keys and widget
#   integration. Recommended order: source ble.sh --attach=none early, initialize
#   Atuin after ble.sh is loaded, then ble-attach; Sakura may be sourced around them.
#   Completion works with bash-completion, Atuin and optional ble.sh.
#   Export read-only diagnostics consumed by `sakura shell status`.

_sakura_dispatch_cmd() {
    local sakura_bin="${SAKURA_BIN:-sakura}"
    if command -v "$sakura_bin" >/dev/null 2>&1; then
        "$sakura_bin" dispatch -- "$@"
        return $?
    fi
    printf 'sakura: command not found (install with scripts/install.sh or set SAKURA_BIN)\n' >&2
    return 127
}

# The last command line and its exit status, never its output. Chained in front of any
# existing PROMPT_COMMAND in an interactive shell, preserving its exit status for what follows.
__sakura_remember_last_command() {
    local __sakura_status=$?
    if [[ ${SAKURA_SHELL_CONTEXT:-1} =~ ^(0|off|false|no)$ ]]; then
        unset SAKURA_LAST_COMMAND SAKURA_LAST_STATUS
        return "$__sakura_status"
    fi
    local __sakura_entry __sakura_command
    local HISTTIMEFORMAT=""
    __sakura_entry="$(builtin history 1 2>/dev/null)"
    if [[ $__sakura_entry =~ ^[[:space:]]*[0-9]+[[:space:]]+(.*)$ ]]; then
        __sakura_command="${BASH_REMATCH[1]}"
    else
        __sakura_command="${__sakura_entry#"${__sakura_entry%%[![:space:]]*}"}"
    fi
    if [[ -n $__sakura_command ]]; then
        __sakura_command="${__sakura_command:0:2000}"
        export SAKURA_LAST_COMMAND="$__sakura_command"
        export SAKURA_LAST_STATUS="$__sakura_status"
    fi
    return "$__sakura_status"
}

if [[ $- == *i* && -z ${__sakura_shell_context_installed-} ]]; then
    __sakura_shell_context_installed=1
    if [[ $(declare -p PROMPT_COMMAND 2>/dev/null) == "declare -a"* ]]; then
        PROMPT_COMMAND=(__sakura_remember_last_command "${PROMPT_COMMAND[@]}")
    elif [[ -n ${PROMPT_COMMAND-} ]]; then
        PROMPT_COMMAND="__sakura_remember_last_command; ${PROMPT_COMMAND}"
    else
        PROMPT_COMMAND="__sakura_remember_last_command"
    fi
fi

# Preserve any existing command-not-found handler (for example Ubuntu's
# /usr/lib/command-not-found wrapper) without touching non-? commands.
if declare -F command_not_found_handle >/dev/null 2>&1; then
    __sakura_prev_cnf_def="$(declare -f command_not_found_handle)"
    eval "${__sakura_prev_cnf_def/command_not_found_handle/__sakura_prev_command_not_found_handle}"
    unset __sakura_prev_cnf_def
fi

command_not_found_handle() {
    local sakura_cmd="${1:-}"
    case "$sakura_cmd" in
        \?*)
            _sakura_dispatch_cmd "$@"
            return $?
            ;;
    esac
    if declare -F __sakura_prev_command_not_found_handle >/dev/null 2>&1; then
        __sakura_prev_command_not_found_handle "$@"
        return $?
    fi
    printf 'bash: %s: command not found\n' "$sakura_cmd" >&2
    return 127
}

# Bare `?` (with optional words) as a shell function. `?namespace` tokens are handled
# by command_not_found_handle above because Bash tokenizes them as separate commands.
function ? {
    _sakura_dispatch_cmd '?' "$@"
}

_sakura_completion() {
    local -a words candidates
    words=("${COMP_WORDS[@]:0:COMP_CWORD+1}")
    if command -v "${SAKURA_BIN:-sakura}" >/dev/null 2>&1; then
        mapfile -t candidates < <("${SAKURA_BIN:-sakura}" complete -- "${words[@]}" 2>/dev/null)
    else
        candidates=()
    fi
    COMPREPLY=()
    if [ "${#candidates[@]}" -gt 0 ]; then
        mapfile -t COMPREPLY < <(compgen -W "${candidates[*]}" -- "${COMP_WORDS[COMP_CWORD]}")
    fi
}

if type complete >/dev/null 2>&1; then
    complete -F _sakura_completion sakura 2>/dev/null || true
    complete -F _sakura_completion '?' 2>/dev/null || true
    for __sakura_ns in '?sakura' '?sysadmin' '?music' '?files' '?git' '?why' '?recap' '?status'; do
        complete -F _sakura_completion "$__sakura_ns" 2>/dev/null || true
    done
    unset __sakura_ns
fi

# Read-only session diagnostics: detect Atuin/ble.sh that the user's config loaded
# without modifying either tool. Values are exported so child `sakura` processes can
# report them via `sakura shell status`.
_sakura_diag_atuin_active=0
if [[ ${__atuin_initialized-} == true || -n ${ATUIN_SESSION-} || -n ${ATUIN_SHELL-} ]] \
    || declare -F __atuin_preexec >/dev/null 2>&1 \
    || declare -F __atuin_precmd >/dev/null 2>&1 \
    || declare -F __atuin_history >/dev/null 2>&1; then
    _sakura_diag_atuin_active=1
fi
_sakura_diag_ble_active=0
if [[ -n ${BLE_VERSION-} ]]; then
    _sakura_diag_ble_active=1
fi
_sakura_diag_order="not_applicable"
if [[ $_sakura_diag_atuin_active = 1 && $_sakura_diag_ble_active = 1 ]]; then
    # Atuin loads ble.sh integration when ble.sh is already present; with the reverse
    # order it falls back to bash-preexec, which defines __bp_preexec_invoke_exec.
    if declare -F __bp_preexec_invoke_exec >/dev/null 2>&1; then
        _sakura_diag_order="conflict"
    else
        _sakura_diag_order="ok"
    fi
fi

if [[ $_sakura_diag_atuin_active = 1 ]] || command -v atuin >/dev/null 2>&1; then
    export SAKURA_HISTORY_BACKEND=atuin
else
    export SAKURA_HISTORY_BACKEND=shell
fi
export SAKURA_SHELL_LOADED=bash
export SAKURA_SHELL_ATUIN_ACTIVE=$_sakura_diag_atuin_active
export SAKURA_SHELL_BLE_ACTIVE=$_sakura_diag_ble_active
export SAKURA_SHELL_ATUIN_BLE_ORDER=$_sakura_diag_order
if [[ $_sakura_diag_ble_active = 1 ]]; then
    export SAKURA_SHELL_LINE_EDITOR=ble.sh
    export SAKURA_SHELL_BLE_VERSION="${BLE_VERSION-}"
else
    export SAKURA_SHELL_LINE_EDITOR=readline
    unset SAKURA_SHELL_BLE_VERSION
fi
unset _sakura_diag_atuin_active _sakura_diag_ble_active _sakura_diag_order
