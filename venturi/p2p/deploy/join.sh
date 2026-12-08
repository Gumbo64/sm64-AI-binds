#!/usr/bin/env bash
# join.sh: download venturi-p2p, check that a ROM is present, join a swarm.
#
#   ./join.sh [ROM_FILE] [TICKET_OR_URL] [venturi-p2p options...]
#   curl -fsSL https://github.com/Gumbo64/sm64-AI-binds/releases/latest/download/join.sh | bash -s -- <ticket>
#
# Linux, macOS (Apple silicon), WSL. Needs curl or wget, tar and a sha256 tool.
# No ROM is downloaded or shipped: put your own SM64 ROM (.z64/.v64/.n64) in
# the current directory, its parent, or $HOME, or pass it as the first argument.
#
# Environment:
#   VENTURI_RELEASE_URL  base URL that holds the release files (default below)
#   VENTURI_HOME         cache directory (default ~/.cache/venturi-p2p)
#   VENTURI_UPDATE=1     download again even if a cached copy exists
#   VENTURI_BIN          run this binary and skip downloading
#   VENTURI_TICKET       ticket to join (same as the TICKET argument)
#   VENTURI_JOIN_URL     URL of a plain-text ticket (same as an https:// argument)
#   OSS_ROM           ROM path (read by venturi-p2p itself)

set -eu

# All in one function, called on the last line: if the download is cut off half
# way through `curl | bash`, nothing runs.
main() {

RELEASE_URL="${VENTURI_RELEASE_URL:-https://github.com/Gumbo64/sm64-AI-binds/releases/latest/download}"
CACHE="${VENTURI_HOME:-${XDG_CACHE_HOME:-$HOME/.cache}/venturi-p2p}"
DEFAULT_ATLAS="star120_jp"

say() { printf '%s\n' "$*" >&2; }
die() { code=$1; shift; say "join.sh: $*"; exit "$code"; }

usage() {
    cat >&2 <<'USAGE'
usage: join.sh [ROM_FILE] [TICKET_OR_URL] [venturi-p2p options...]

  ROM_FILE        your own SM64 ROM (.z64, .v64 or .n64). Optional if one is in
                  the current directory, its parent, or $HOME.
  TICKET_OR_URL   a ticket printed by another peer, or an https:// URL that
                  serves one as plain text. Without it you start a new swarm.

Anything else goes to venturi-p2p, e.g. --threads 2 --priority normal --local.
With no atlas option the JP 120-star atlas is used (needs a JP ROM).
See p2p/README.md ("Run on Any Device").
USAGE
}

# --- platform -----------------------------------------------------------
os=$(uname -s 2>/dev/null || echo unknown)
arch=$(uname -m 2>/dev/null || echo unknown)
is_android=0
if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux ] || [ "$(uname -o 2>/dev/null || true)" = "Android" ]; then
    is_android=1
fi

target=""
case "$os/$arch" in
    Linux/x86_64|Linux/amd64)    target="x86_64-unknown-linux-gnu" ;;
    Linux/aarch64|Linux/arm64)   target="aarch64-unknown-linux-gnu" ;;
    Darwin/arm64)                target="aarch64-apple-darwin" ;;
esac

# --- arguments ----------------------------------------------------------
rom=""
ticket="${VENTURI_TICKET:-}"
join_url="${VENTURI_JOIN_URL:-}"
have_atlas=0
have_join=0
have_rom_opt=0
pass=()
first=1
take=0   # 1: this argument is the value of the option before it
for a in "$@"; do
    if [ "$take" = 1 ]; then
        take=0; pass+=("$a"); continue
    fi
    if [ "$first" = 1 ]; then
        first=0
        case "$a" in
            -h|--help) usage; exit 0 ;;
        esac
    fi
    case "$a" in
        --atlas|--builtin-atlas|--atlas-url|--schema) have_atlas=1; pass+=("$a") ;;
        --join|--join-url) have_join=1; pass+=("$a") ;;
        --rom) have_rom_opt=1; pass+=("$a") ;;
        *.json) have_atlas=1; pass+=("$a") ;;
        *)
            lower=$(printf '%s' "$a" | tr 'A-Z' 'a-z')
            case "$lower" in
                *.z64|*.v64|*.n64)
                    if [ -z "$rom" ] && [ -f "$a" ]; then rom=$a; else pass+=("$a"); fi ;;
                http://*|https://*)
                    if [ -z "$join_url" ] && [ "$have_join" = 0 ]; then join_url=$a; else pass+=("$a"); fi ;;
                -*|*/*|*.*) pass+=("$a") ;;
                *)  # a long bare word is a ticket, wherever it stands
                    if [ "${#a}" -ge 32 ] && [ -z "$ticket" ] && [ "$have_join" = 0 ]; then ticket=$a; else pass+=("$a"); fi ;;
            esac ;;
    esac
    # Every option takes a value except these.
    case "$a" in
        --local|--quiet|--seed-only|--no-slices|--validate-atlas|--json|-h|--help) ;;
        --*) take=1 ;;
    esac
done

# A bare first word that is not an option and not a file is the ticket.
if [ "${#pass[@]}" -gt 0 ]; then
    w=${pass[0]}
    case "$w" in
        -*|*/*|*.*) ;;
        *)
            if [ -z "$ticket" ] && [ "$have_join" = 0 ]; then
                ticket=$w
                pass=("${pass[@]:1}")
            fi ;;
    esac
fi

# --- find or fetch the binary ------------------------------------------
script_dir=$(cd "$(dirname "$0")" 2>/dev/null && pwd || echo .)
bin=""

fetch() { # fetch URL OUTFILE
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --proto-redir =https --retry 2 -o "$2" "$1"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O "$2" "$1"
    else
        say "join.sh: need curl or wget"; return 2
    fi
}

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
    elif command -v openssl >/dev/null 2>&1; then openssl dgst -sha256 "$1" | sed 's/^.*= *//'
    else return 2; fi
}

local_binary() {
    for c in "./target/release/venturi-p2p" "$script_dir/../../target/release/venturi-p2p" "./venturi/target/release/venturi-p2p"; do
        if [ -x "$c" ]; then printf '%s' "$c"; return 0; fi
    done
    return 1
}

download() { # download TARGET -> sets bin, returns non-zero on a missing release
    t=$1
    name="venturi-p2p-$t.tar.gz"
    tmp=$(mktemp -d "${TMPDIR:-/tmp}/venturi-join.XXXXXX")
    trap 'rm -rf "$tmp"' EXIT
    say "join.sh: downloading $RELEASE_URL/$name"
    if ! fetch "$RELEASE_URL/$name" "$tmp/$name" || ! fetch "$RELEASE_URL/$name.sha256" "$tmp/$name.sha256"; then
        say "join.sh: could not download the release from $RELEASE_URL"
        say "  No release may be published yet, or you are offline."
        say "  Set VENTURI_RELEASE_URL to another location, or build locally:"
        say "    cargo build --release -p venturi-p2p   (inside venturi/)"
        rm -rf "$tmp"; trap - EXIT
        return 1
    fi
    want=$(tr 'A-F' 'a-f' < "$tmp/$name.sha256" | awk 'NR==1{print $1}')
    got=$(sha256_of "$tmp/$name") || die 2 "no sha256 tool found (sha256sum, shasum or openssl)"
    if [ -z "$want" ] || [ "$want" != "$got" ]; then
        die 3 "checksum mismatch for $name (expected ${want:-nothing}, got $got). Nothing was installed."
    fi
    say "join.sh: sha256 ok"
    if tar -tzf "$tmp/$name" | grep -E '(^/|(^|/)\.\.(/|$))' >/dev/null; then
        die 3 "archive has unsafe paths; refusing to extract"
    fi
    mkdir -p "$tmp/x"
    tar -xzf "$tmp/$name" -C "$tmp/x"
    [ -f "$tmp/x/venturi-p2p/venturi-p2p" ] || die 3 "archive does not contain venturi-p2p/venturi-p2p"
    rm -rf "$CACHE/$t"
    mkdir -p "$CACHE"
    mv "$tmp/x/venturi-p2p" "$CACHE/$t"
    chmod +x "$CACHE/$t/venturi-p2p"
    bin="$CACHE/$t/venturi-p2p"
    rm -rf "$tmp"; trap - EXIT
    return 0
}

if [ -n "${VENTURI_BIN:-}" ]; then
    [ -x "$VENTURI_BIN" ] || die 2 "VENTURI_BIN=$VENTURI_BIN is not an executable file"
    bin=$VENTURI_BIN
elif [ "$os" = "Darwin" ] && [ -z "$target" ]; then
    bin=$(local_binary) || die 2 "no prebuilt binary for Intel Macs. Build it: cargo build --release -p venturi-p2p"
elif [ "$is_android" = 1 ]; then
    bin=$(local_binary) || {
        say "join.sh: this looks like Android (Termux). The release binary is built for glibc"
        say "  Linux and will not run on Termux directly. Two options:"
        say "  1) Debian inside Termux, then run this script there:"
        say "       pkg install proot-distro && proot-distro install debian"
        say "       proot-distro login debian"
        say "     (Untested here; phones are slow and hot, so use --threads 2.)"
        say "  2) Build in Termux: pkg install rust git, then"
        say "       cargo build --release -p venturi-p2p   (inside venturi/)"
        say "     and rerun this script from that checkout, or set VENTURI_BIN."
        exit 2
    }
elif [ -z "$target" ]; then
    case "$os" in
        MINGW*|MSYS*|CYGWIN*) die 2 "on Windows unzip the release and run: venturi-p2p.exe --join <ticket> --builtin-atlas star120_jp" ;;
    esac
    bin=$(local_binary) || die 2 "no prebuilt binary for $os/$arch. Build it: cargo build --release -p venturi-p2p"
else
    if [ -f /etc/alpine-release ] || ls /lib/ld-musl-* >/dev/null 2>&1; then
        say "join.sh: this system uses musl (Alpine). The release binary needs glibc."
        say "  Use a Debian/Ubuntu container, or build locally."
    fi
    cached="$CACHE/$target/venturi-p2p"
    if [ -x "$cached" ] && [ "${VENTURI_UPDATE:-0}" != 1 ]; then
        bin=$cached
    elif download "$target"; then
        :
    else
        bin=$(local_binary) || die 2 "no release download and no local build (target/release/venturi-p2p). See above."
        say "join.sh: using the local build $bin"
    fi
fi

# --- ROM check ----------------------------------------------------------
have_rom=0
if [ -n "$rom" ] || [ "$have_rom_opt" = 1 ]; then
    have_rom=1
elif [ -n "${OSS_ROM:-}" ] && [ -f "$OSS_ROM" ]; then
    have_rom=1
else
    for d in . .. "$HOME"; do
        for f in "$d"/*.z64 "$d"/*.Z64 "$d"/*.v64 "$d"/*.V64 "$d"/*.n64 "$d"/*.N64; do
            if [ -f "$f" ]; then have_rom=1; break 2; fi
        done
    done
fi
if [ "$have_rom" = 0 ]; then
    say "join.sh: no ROM found."
    say "FIX: venturi-p2p needs your own Super Mario 64 ROM (JP for the default atlas, US for US atlases)."
    say "FIX: copy it next to where you run this (.z64, .v64 or .n64 all work),"
    say "FIX: or run ./join.sh /path/to/rom.z64 ..., or set OSS_ROM=/path/to/rom.z64."
    exit 4
fi

# --- run ----------------------------------------------------------------
args=()
[ -n "$rom" ] && args+=(--rom "$rom")
if [ "$have_join" = 0 ]; then
    if [ -n "$ticket" ]; then
        args+=(--join "$ticket")
    elif [ -n "$join_url" ]; then
        args+=(--join-url "$join_url")
    else
        say "join.sh: no ticket given: starting a new swarm. Share the ticket it prints."
    fi
fi
[ "$have_atlas" = 0 ] && args+=(--builtin-atlas "$DEFAULT_ATLAS")
args+=(${pass[@]+"${pass[@]}"})

say "join.sh: running $bin"
exec "$bin" ${args[@]+"${args[@]}"}
}

main "$@"
