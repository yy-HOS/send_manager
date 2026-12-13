#!/usr/bin/env bash
set -euo pipefail

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd -- "$project_dir"

npm_prefix=$(cygpath -aw "$APPDATA/npm")
export npm_config_prefix="$npm_prefix"
export PATH="$(cygpath -au "$npm_prefix"):$PATH"

if ! command -v codex.exe >/dev/null 2>&1; then
    extensions_dir="$(cygpath -au "$USERPROFILE")/.vscode/extensions"
    shopt -s nullglob
    candidates=("$extensions_dir"/openai.chatgpt-*/bin/windows-x86_64/codex.exe)
    newest=""
    for candidate in "${candidates[@]}"; do
        if [[ -x "$candidate" && ( -z "$newest" || "$candidate" -nt "$newest" ) ]]; then
            newest="$candidate"
        fi
    done
    if [[ -n "$newest" ]]; then
        export PATH="${newest%/*}:$PATH"
    fi
fi

for command_name in node npm omx; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        printf 'Missing on PATH: %s\n' "$command_name" >&2
        exit 1
    fi
done
if ! command -v codex.exe >/dev/null 2>&1; then
    printf 'Codex CLI missing. Install it or install the OpenAI Codex VS Code extension.\n' >&2
    exit 1
fi

export CODEX_HOME="${CODEX_HOME:-$(cygpath -aw "$USERPROFILE/.codex")}"
if [[ -z "${TERM:-}" || "$TERM" == dumb ]]; then
    export TERM=xterm-256color
fi

if [[ "${1:-}" == --check ]]; then
    git --version
    bash --version | sed -n '1p'
    node --version
    npm --version
    npm ls -g --depth=0
    omx --version
    codex.exe --version
    omx doctor
    exit
fi

mkdir -p .omx/instances
instance_dir=$(mktemp -d .omx/instances/git-bash-XXXXXXXX)
export OMX_ROOT="$(cygpath -aw "$instance_dir")"
exec omx --direct "$@"
