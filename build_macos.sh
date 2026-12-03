#!/bin/bash
# =============================================================================
# build_macos.sh — TagFiles 原生一键版 macOS 打包脚本
#
# 作用：把一个原生窗口小工具（tagfiles_gui.py + 复用 core_mac.py 打标签逻辑）
#       打包成 TagFiles.app（自带 Python，目标机零安装）并生成 TagFiles.dmg。
#
# 运行环境：macOS（需要带 tkinter 的 Python3，脚本会自动寻找并给出安装提示）
# 用法：
#   bash build_macos.sh
# 或在 Finder 里双击同目录的 build.command。
# =============================================================================

set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="TagFiles"
BUNDLE_ID="com.tagfiles.app"

echo "==> 寻找带 tkinter 的 Python3"
PY=""
for c in python3 python3.12 python3.11 python3.10 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c "import tkinter" >/dev/null 2>&1; then
        PY="$(command -v "$c")"
        break
    fi
done
if [ -z "$PY" ]; then
    echo "❌ 没有找到带 tkinter 的 Python3。"
    echo "   macOS 解决办法（任选其一）："
    echo "   1) 安装官网 Python（自带 tkinter）：https://www.python.org/downloads/macos/"
    echo "   2) 用 Homebrew： brew install python@3.12 python-tk@3.12"
    exit 1
fi
echo "    使用: $PY ($("$PY" --version 2>&1))"

echo "==> 创建构建用虚拟环境（避免污染系统 Python）"
rm -rf .venv-build
"$PY" -m venv .venv-build
# shellcheck disable=SC1091
source .venv-build/bin/activate
python -c "import tkinter" || { echo "❌ 虚拟环境内 tkinter 不可用"; exit 1; }
python -m pip install --upgrade --quiet pip
python -m pip install --quiet pyinstaller

echo "==> 清理旧产物"
rm -rf build dist "$APP_NAME.dmg"

echo "==> 打包 .app（PyInstaller，含内置 Python）"
python -m PyInstaller --noconfirm --clean --windowed \
    --name "$APP_NAME" \
    --osx-bundle-identifier "$BUNDLE_ID" \
    tagfiles_gui.py

APP_PATH="dist/$APP_NAME.app"
[ -d "$APP_PATH" ] || { echo "❌ 未生成 $APP_PATH"; exit 1; }

echo "==> ad-hoc 签名（降低 Gatekeeper 阻力；正式对外分发建议用 Apple 开发者证书公证）"
if codesign --force --deep --sign - "$APP_PATH" 2>/dev/null; then
    echo "    已 ad-hoc 签名"
else
    echo "    ⚠️ 签名失败，不影响内部使用（首次右键 → 打开）"
fi

echo "==> 打包 DMG"
STAGE="dist/dmg_stage"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "$APP_PATH" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDZO "$APP_NAME.dmg" >/dev/null
rm -rf "$STAGE"

echo ""
echo "✅ 完成：$(pwd)/$APP_NAME.dmg"
ls -lh "$APP_NAME.dmg"
