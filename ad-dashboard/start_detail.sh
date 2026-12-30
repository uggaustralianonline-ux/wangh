#!/usr/bin/env bash
# 广告优化中心（ad_detail.html）一键启动脚本
# 作用：1) 运行 build_detail_data.py 生成 data/ad_detail_data.json（多窗口 v2 契约）
#       2) 在 8123 端口（可用 PORT 覆盖）启动静态文件服务
# 用法：bash start_detail.sh           # 默认 PORT=8123
#       PORT=8124 bash start_detail.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PORT="${PORT:-8123}"
JSON_PATH="data/ad_detail_data.json"

echo "==================================================================="
echo " 广告优化中心 · 一键启动"
echo " 工作目录 : $SCRIPT_DIR"
echo " 端口     : $PORT"
echo "==================================================================="

echo "[1/2] 生成明细数据 ${JSON_PATH} ..."
python3 build_detail_data.py

if [ ! -s "$JSON_PATH" ]; then
  echo "[ERROR] 生成失败：${JSON_PATH} 不存在或为空，请查看上方构建日志。" >&2
  exit 1
fi
SIZE_KB="$(du -k "$JSON_PATH" | cut -f1)"
echo "[OK] 数据就绪：${JSON_PATH}（${SIZE_KB} KB，该文件按 .gitignore 规则不入库）"

if command -v ss >/dev/null 2>&1 && ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE "[:.]${PORT}$"; then
  echo "[WARN] 端口 ${PORT} 已在监听。若为本目录旧服务可直接访问；否则请换端口：PORT=8124 bash start_detail.sh" >&2
fi

echo "[2/2] 启动静态服务（前台运行，Ctrl+C 停止）..."
echo "  有数据页面 : http://localhost:${PORT}/ad_detail.html"
echo "  数据 JSON  : http://localhost:${PORT}/data/ad_detail_data.json"
echo "==================================================================="

exec python3 -m http.server "$PORT" --bind 0.0.0.0
