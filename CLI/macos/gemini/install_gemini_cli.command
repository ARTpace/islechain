#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../../.." && pwd)"

get_data_home() {
    local override="${ART_CANVAS_HOME-}"
    local user_name suffix expanded
    override="${override#"${override%%[![:space:]]*}"}"
    override="${override%"${override##*[![:space:]]}"}"
    if [ -n "$override" ]; then
        case "$override" in
            "~") override="$HOME" ;;
            "~/"*) override="$HOME/${override#\~/}" ;;
            "~"*)
                user_name="${override#\~}"
                suffix=""
                case "$user_name" in
                    */*) suffix="/${user_name#*/}"; user_name="${user_name%%/*}" ;;
                esac
                case "$user_name" in
                    ""|*[!A-Za-z0-9_.-]*) ;;
                    *)
                        # 用户名已限制为安全字符，由 Bash 查询对应主目录。
                        expanded="$(eval "printf '%s' ~$user_name")"
                        if [ "$expanded" != "~$user_name" ]; then
                            override="$expanded$suffix"
                        fi
                        ;;
                esac
                ;;
        esac
        case "$override" in
            /*) ;;
            *) override="$(pwd -P)/$override" ;;
        esac
        mkdir -p "$override"
        (cd "$override" && pwd)
    elif [ "$(uname -s)" = "Darwin" ]; then
        printf '%s\n' "$HOME/Library/Application Support/art-canvas"
    else
        printf '%s/art-canvas\n' "${XDG_DATA_HOME:-$HOME/.local/share}"
    fi
}

DATA_HOME="$(get_data_home)" || exit 1
LOG_DIR="$DATA_HOME/logs/cli"
mkdir -p "$LOG_DIR"
LOG_PATH="$LOG_DIR/antigravity-cli-install-$(date +%Y%m%d-%H%M%S).log"

find_agy() {
    if command -v agy >/dev/null 2>&1; then
        command -v agy
        return 0
    fi
    find /Applications "$HOME/Applications" -maxdepth 5 -type f -name agy 2>/dev/null | head -n 1
}

update_env_value() {
    local key="$1"
    local value="$2"
    local env_path="$DATA_HOME/api.env"
    local temp_path
    mkdir -p "$DATA_HOME"
    temp_path="$(mktemp "$DATA_HOME/.api.env.XXXXXX")" || return 1
    if [ -e "$env_path" ] && [ ! -f "$env_path" ]; then
        rm -f "$temp_path"
        return 1
    fi
    if [ -f "$env_path" ]; then
        ENV_KEY="$key" ENV_VALUE="$value" awk '
            BEGIN { key=ENVIRON["ENV_KEY"]; value=ENVIRON["ENV_VALUE"]; updated=0 }
            {
                line=$0
                sub(/^[[:space:]]*/, "", line)
                if (line ~ ("^" key "[[:space:]]*=")) {
                    if (!updated) print key "=" value
                    updated=1
                } else print
            }
            END { if (!updated) print key "=" value }
        ' "$env_path" > "$temp_path" || { rm -f "$temp_path"; return 1; }
    else
        printf '%s=%s\n' "$key" "$value" > "$temp_path" || { rm -f "$temp_path"; return 1; }
    fi
    mv "$temp_path" "$env_path"
}

{
    echo "=== Antigravity CLI install/update ==="
    echo "Workspace: $ROOT_DIR"
    echo ""

    AGY_BIN="$(find_agy || true)"
    if [ -z "$AGY_BIN" ] && command -v brew >/dev/null 2>&1; then
        echo "Trying Homebrew cask install..."
        brew install --cask google-antigravity || brew install --cask antigravity || true
        AGY_BIN="$(find_agy || true)"
    fi

    if [ -z "$AGY_BIN" ]; then
        echo "Antigravity CLI was not found."
        echo "Please install Google Antigravity from https://antigravity.google, then open a new Terminal and run:"
        echo "  agy --version"
        echo ""
        echo "After agy is available, rerun this script."
        echo ""
        echo "Log: $LOG_PATH"
        echo "Press Enter to close..."
        read -r
        exit 2
    fi

    echo "Antigravity CLI found: $AGY_BIN"
    "$AGY_BIN" --version || true
    update_env_value "AGY_BIN" "$AGY_BIN" || exit 1
    update_env_value "ANTIGRAVITY_BIN" "$AGY_BIN" || exit 1
    echo "Updated $DATA_HOME/api.env with AGY_BIN and ANTIGRAVITY_BIN."
    echo ""
    echo "Run 'agy' in Terminal to choose color scheme and sign in."
    echo "Then test:"
    echo "  agy -p \"只回复 OK\" --print-timeout 60s"
    echo ""
    echo "Log: $LOG_PATH"
    echo "Press Enter to close..."
    read -r
} 2>&1 | tee -a "$LOG_PATH"
