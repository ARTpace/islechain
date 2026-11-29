#!/bin/bash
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
cd "$ROOT_DIR"

LOG_DIR="$DATA_HOME/logs/cli"
mkdir -p "$LOG_DIR"
LOG_PATH="$LOG_DIR/jimeng-cli-install-$(date +%Y%m%d-%H%M%S).log"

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
    echo "=== 即梦CLI 安装/更新 ==="
    echo "工作目录: $PWD"
    echo ""

    if ! command -v curl >/dev/null 2>&1; then
        echo "错误: 未找到 curl。请先安装 curl。"
        echo ""
        echo "日志: $LOG_PATH"
        echo "按 Enter 键关闭..."
        read -r
        exit 1
    fi

    echo "正在安装/更新 dreamina CLI..."
    curl -fsSL https://jimeng.jianying.com/cli | bash
    echo ""

    # 确保 ~/.local/bin 在 PATH 中
    export PATH="$HOME/.local/bin:$PATH"
    # 重新加载 profile
    . ~/.profile 2>/dev/null || true
    . ~/.bashrc 2>/dev/null || true
    . ~/.zshrc 2>/dev/null || true

    DREAMINA_BIN=$(command -v dreamina || find "$HOME" -maxdepth 4 -type f -name dreamina 2>/dev/null | head -n 1)
    if [ -z "$DREAMINA_BIN" ]; then
        echo "安装后未找到 dreamina CLI。"
        echo ""
        echo "日志: $LOG_PATH"
        echo "按 Enter 键关闭..."
        read -r
        exit 3
    fi

    echo "dreamina 已安装: $DREAMINA_BIN"
    $DREAMINA_BIN -h >/dev/null 2>&1 || true
    echo ""

    update_env_value "JIMENG_USE_WSL" "0" || exit 1
    update_env_value "DREAMINA_BIN" "$DREAMINA_BIN" || exit 1
    echo "已更新 $DATA_HOME/api.env: JIMENG_USE_WSL=0, DREAMINA_BIN=$DREAMINA_BIN"
    echo ""

    echo "是否立即登录？(y/N): "
    read -r ANSWER
    if [ "$ANSWER" = "y" ] || [ "$ANSWER" = "Y" ]; then
        open "$SCRIPT_DIR/login_jimeng_cli.command"
    fi

    echo ""
    echo "完成。"
    echo ""
    echo "日志: $LOG_PATH"
    echo "按 Enter 键关闭..."
    read -r
} 2>&1 | tee -a "$LOG_PATH"
