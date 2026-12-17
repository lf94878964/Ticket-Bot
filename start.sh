#!/usr/bin/env bash
# 開機啟動腳本：從 GitHub Release 下載最新編譯包 → 替換執行檔 → 啟動機器人
# 不需要 Rust / cargo，只需要 bash、curl、tar、python3、sha256sum。
#
# 可用環境變數（也可寫在 .env）：
#   GITHUB_TOKEN    私有 repo 才需要（需有 repo 讀取權限）
#   UPDATE_REPO     預設 lf94878964/Ticket-Bot
#   UPDATE_ASSETS   預設 1：同時用包裡的 texts/ 與 python/ 覆蓋本機；設 0 則只換執行檔
#   SKIP_UPDATE     設 1 時略過更新，直接啟動現有版本
set -uo pipefail
cd "$(dirname "$0")"

# 只從 .env 取需要的幾個值（不直接 source，避免特殊字元出問題）
env_get() {
  local v="${!1:-}"
  if [ -z "$v" ] && [ -f .env ]; then
    v=$(grep -E "^$1=" .env | head -n1 | cut -d= -f2- | tr -d '\r"' | tr -d "'" | tr -d ' ')
  fi
  printf '%s' "$v"
}

REPO="$(env_get UPDATE_REPO)"; REPO="${REPO:-lf94878964/Ticket-Bot}"
TOKEN="$(env_get GITHUB_TOKEN)"
PYTHON="$(env_get PYTHON_BIN)"; PYTHON="${PYTHON:-python3}"
UPDATE_ASSETS="$(env_get UPDATE_ASSETS)"; UPDATE_ASSETS="${UPDATE_ASSETS:-1}"
SKIP_UPDATE="$(env_get SKIP_UPDATE)"
BIN="./ticket-bot"

case "$(uname -m)" in
  x86_64|amd64)  ARCH="linux-x86_64" ;;
  aarch64|arm64) ARCH="linux-aarch64" ;;
  *)             ARCH="" ;;
esac

update() {
  [ -n "$ARCH" ] || { echo "✗ 不支援的 CPU 架構：$(uname -m)"; return 1; }
  for c in curl tar sha256sum "$PYTHON"; do
    command -v "$c" >/dev/null 2>&1 || { echo "✗ 找不到指令：$c"; return 1; }
  done

  local auth=()
  [ -n "$TOKEN" ] && auth=(-H "Authorization: Bearer $TOKEN")

  local tmp
  tmp=$(mktemp -d ./.update.XXXXXX) || return 1
  trap 'rm -rf "$tmp"' RETURN

  echo "→ 檢查 $REPO 的最新版本..."
  curl -fsSL --retry 3 --max-time 30 ${auth[@]+"${auth[@]}"} \
    -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/$REPO/releases/latest" -o "$tmp/release.json" \
    || { echo "✗ 無法取得 Release 資訊（網路、repo 名稱或 token 有問題，或還沒有 Release）"; return 1; }

  local info
  info=$("$PYTHON" - "$tmp/release.json" "$ARCH" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
name = "ticket-bot-%s.tar.gz" % sys.argv[2]
assets = {a["name"]: a["url"] for a in d.get("assets", [])}
if name not in assets:
    sys.exit(1)
print(d["tag_name"])
print(assets[name])
print(assets.get(name + ".sha256", ""))
PY
  ) || { echo "✗ 最新 Release 裡沒有 ticket-bot-$ARCH.tar.gz"; return 1; }

  local tag url shaurl
  tag=$(sed -n 1p <<<"$info")
  url=$(sed -n 2p <<<"$info")
  shaurl=$(sed -n 3p <<<"$info")

  if [ -x "$BIN" ] && [ "$(cat .version 2>/dev/null)" = "$tag" ]; then
    echo "✓ 已是最新版本 ($tag)"
    return 0
  fi

  echo "→ 下載 $tag ..."
  curl -fsSL --retry 3 --max-time 300 ${auth[@]+"${auth[@]}"} \
    -H "Accept: application/octet-stream" "$url" -o "$tmp/pkg.tar.gz" \
    || { echo "✗ 下載失敗"; return 1; }

  if [ -n "$shaurl" ]; then
    curl -fsSL --retry 3 --max-time 30 ${auth[@]+"${auth[@]}"} \
      -H "Accept: application/octet-stream" "$shaurl" -o "$tmp/pkg.sha256" \
      || { echo "✗ 下載校驗檔失敗"; return 1; }
    local expected actual
    expected=$(cut -d' ' -f1 "$tmp/pkg.sha256")
    actual=$(sha256sum "$tmp/pkg.tar.gz" | cut -d' ' -f1)
    [ "$expected" = "$actual" ] || { echo "✗ SHA256 校驗不符，放棄更新"; return 1; }
  fi

  tar -xzf "$tmp/pkg.tar.gz" -C "$tmp" || { echo "✗ 解壓縮失敗"; return 1; }
  local dir="$tmp/ticket-bot-$ARCH"
  [ -f "$dir/ticket-bot" ] || { echo "✗ 套件內沒有 ticket-bot"; return 1; }

  # 先複製到同一個檔案系統再 rename，避免寫到一半被中斷留下壞掉的執行檔
  cp "$dir/ticket-bot" "$BIN.new" && chmod +x "$BIN.new" && mv -f "$BIN.new" "$BIN" \
    || { echo "✗ 替換執行檔失敗"; return 1; }

  if [ "$UPDATE_ASSETS" = "1" ]; then
    for d in texts python; do
      if [ -d "$dir/$d" ]; then
        mkdir -p "$d" && cp -r "$dir/$d/." "./$d/"
      fi
    done
    echo "✓ 已同步 texts/ 與 python/"
  fi

  echo "$tag" > .version
  echo "✓ 已更新到 $tag"
}

if [ "$SKIP_UPDATE" = "1" ]; then
  echo "→ SKIP_UPDATE=1，略過更新"
elif ! update; then
  if [ -x "$BIN" ]; then
    echo "! 更新失敗，改用現有版本啟動"
  else
    echo "✗ 更新失敗且沒有可用的執行檔，無法啟動"
    exit 1
  fi
fi

exec "$BIN"
