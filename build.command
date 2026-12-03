#!/bin/bash
# 双击即可构建（macOS）。若双击没反应，右键 → 打开，或在终端运行：bash build.command
cd "$(dirname "$0")" || exit 1
bash build_macos.sh
status=$?
echo ""
echo "构建结束（状态码 $status）。按回车关闭窗口…"
read -r _
