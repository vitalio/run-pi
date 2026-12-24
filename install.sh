#!/bin/sh
# Install, or uninstall, the run-pi executable.
set -eu

usage() {
    cat <<'USAGE'
Usage:
  install.sh [--name CMD] [--dir DIR] [-y|--yes]
  install.sh --uninstall [--purge] [--name CMD] [--dir DIR]

Options:
  --name CMD     Installed command name (default run-pi).
  --dir DIR      Target directory (default ~/.local/bin).
  -y, --yes      Do not ask before replacing a command found elsewhere in PATH.
  --uninstall    Remove the installed command (repository marker is verified).
  --purge        With --uninstall: also delete state and config.
  -h, --help     Print this help and exit.

Environment:
  RUN_PI_UPDATE_URL   Download the executable from this URL instead of using
                      the run-pi file next to this script (when run from a
                      pipe, the latest run-pi from the main branch).
USAGE
}

die() {
    printf 'install.sh: error: %s\n' "$*" >&2
    exit 1
}

name=run-pi
dir=${XDG_BIN_HOME:-$HOME/.local/bin}
yes=0
uninstall=0
purge=0
while [ $# -gt 0 ]; do
    case $1 in
        -h | --help) usage; exit 0 ;;
        --name) [ $# -ge 2 ] || die "--name needs a value"; name=$2; shift ;;
        --dir) [ $# -ge 2 ] || die "--dir needs a value"; dir=$2; shift ;;
        -y | --yes) yes=1 ;;
        --uninstall) uninstall=1 ;;
        --purge) purge=1 ;;
        *) die "unknown option: $1" ;;
    esac
    shift
done
[ "$purge" -eq 0 ] || [ "$uninstall" -eq 1 ] || die "--purge requires --uninstall"
case $name in
    '' | */* | .*) die "invalid command name: $name" ;;
esac

target=$dir/$name
has_marker() {
    head -n 5 "$1" | grep -Eq '^# run-pi-repo: [^ /]+/[^ /]+$'
}

if [ "$uninstall" -eq 1 ]; then
    [ -f "$target" ] || die "$target not found"
    has_marker "$target" || die "$target is not a run-pi executable (marker missing)"
    if [ "$purge" -eq 1 ]; then
        exec "$target" --uninstall --purge
    fi
    exec "$target" --uninstall
fi

default_url=https://raw.githubusercontent.com/vitalio/run-pi/main/run-pi
tmp=$(mktemp "${TMPDIR:-/tmp}/run-pi-install.XXXXXX")
trap 'rm -f "$tmp"' EXIT HUP INT TERM
if [ -n "${RUN_PI_UPDATE_URL:-}" ]; then
    command -v curl >/dev/null 2>&1 || die "curl is required for RUN_PI_UPDATE_URL"
    curl -fsSL "$RUN_PI_UPDATE_URL" -o "$tmp" || die "download failed: $RUN_PI_UPDATE_URL"
elif [ -f "$0" ] && [ -f "$(dirname "$0")/run-pi" ]; then
    cp "$(dirname "$0")/run-pi" "$tmp"
else
    command -v curl >/dev/null 2>&1 || die "curl is required to download run-pi"
    curl -fsSL "$default_url" -o "$tmp" || die "download failed: $default_url"
fi
has_marker "$tmp" || die "source is not a run-pi executable (marker missing)"
python3 -c 'import ast, sys; ast.parse(open(sys.argv[1], encoding="utf-8").read())' "$tmp" ||
    die "source is not valid Python"

found=$(command -v "$name" 2>/dev/null || true)
if [ -n "$found" ] && [ "$found" != "$target" ] && [ "$yes" -eq 0 ]; then
    printf '%s already exists in PATH at %s; install to %s anyway? [y/N] ' \
        "$name" "$found" "$target" >&2
    read -r answer || answer=n
    case $answer in y | Y | yes) ;; *) die "aborted" ;; esac
fi

mkdir -p "$dir"
chmod 755 "$tmp"
mv -f "$tmp" "$dir/.$name.new"
mv -f "$dir/.$name.new" "$target"
printf 'installed %s\n' "$target"
case ":$PATH:" in
    *":$dir:"*) ;;
    *) printf 'note: %s is not in PATH\n' "$dir" >&2 ;;
esac
