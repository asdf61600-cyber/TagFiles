#!/bin/bash
# =============================================================================
# build_dmg.sh — TagFiles macOS .app + .dmg 构建器
# 
# 用法：在 macOS 终端运行
#   chmod +x build_dmg.sh
#   ./build_dmg.sh
#
# 前提：Mac 需安装 Python 3（macOS 自带或 brew install python3）
#       无需其他依赖（hdiutil 是 macOS 自带的）
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="TagFiles"
DMG_NAME="TagFiles"
ICON_NAME="tagfiles"

# ── 颜色输出 ─────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

ok()   { echo -e "${GREEN}✅${NC} $1"; }
info() { echo -e "${CYAN}🔹${NC} $1"; }
warn() { echo -e "${YELLOW}⚠️${NC}  $1"; }
err()  { echo -e "${RED}❌${NC} $1"; }

# ── 检查必要文件 ─────────────────────────────────────
check_files() {
    local missing=0
    for f in TagFiles.html server.py core_mac.py; do
        if [ ! -f "$SCRIPT_DIR/$f" ]; then
            err "缺少文件: $f"
            missing=1
        fi
    done
    if [ $missing -eq 1 ]; then
        echo ""
        echo "请确保以下文件与本脚本在同一目录:"
        echo "  - TagFiles.html"
        echo "  - server.py"
        echo "  - core_mac.py"
        exit 1
    fi
    ok "所有源文件就绪"
}

# ── 检查环境 ─────────────────────────────────────────
check_env() {
    # 确保在 macOS 上
    if [ "$(uname)" != "Darwin" ]; then
        err "此脚本只能在 macOS 上运行"
        exit 1
    fi

    # 检查 Python
    PYTHON=""
    for py in python3 python; do
        if command -v "$py" &>/dev/null; then
            PYTHON="$py"
            break
        fi
    done

    if [ -z "$PYTHON" ]; then
        err "未找到 Python 3，请先安装: brew install python3"
        exit 1
    fi

    PY_VER=$($PYTHON --version 2>&1)
    ok "Python: $PY_VER"

    # 检查 hdiutil
    if ! command -v hdiutil &>/dev/null; then
        err "未找到 hdiutil（macOS 系统自带，不应缺失）"
        exit 1
    fi
    ok "hdiutil: 可用"
}

# ── 构建 .app bundle ─────────────────────────────────
build_app() {
    BUILD_DIR="$SCRIPT_DIR/build_mac"
    APP_DIR="$BUILD_DIR/$APP_NAME.app"

    info "清理旧的构建产物..."
    rm -rf "$BUILD_DIR"

    info "创建 .app bundle 结构..."
    mkdir -p "$APP_DIR/Contents/MacOS"
    mkdir -p "$APP_DIR/Contents/Resources"

    # ── 启动器脚本（.app 的真正入口） ─────────────────
    info "写入启动器..."
    cat > "$APP_DIR/Contents/MacOS/$APP_NAME" << 'LAUNCHER'
#!/bin/bash
# TagFiles .app 启动器 —— 启动 Python 服务器 + 打开浏览器

APP_RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
LOG_FILE="$HOME/Library/Logs/TagFiles.log"

# 系统要求检查
if ! command -v python3 &>/dev/null; then
    osascript -e 'display dialog "TagFiles 需要 Python 3，但系统中未找到。\n\n请在终端运行:\nbrew install python3\n\n或从 https://www.python.org 下载安装" buttons {"确定"} default button "确定" with icon stop with title "TagFiles"'
    exit 1
fi

# 杀掉旧进程
PORT=8765
if lsof -ti ":$PORT" &>/dev/null; then
    lsof -ti ":$PORT" | xargs kill -9 2>/dev/null || true
    sleep 1
fi

# 启动后台服务器
cd "$APP_RES"
nohup python3 server.py > "$LOG_FILE" 2>&1 &
SERVER_PID=$!

# 等待服务器就绪
for i in $(seq 1 20); do
    if lsof -i ":$PORT" &>/dev/null; then
        break
    fi
    sleep 0.3
done

if ! lsof -i ":$PORT" &>/dev/null; then
    osascript -e 'display dialog "TagFiles 服务器启动失败。\n\n日志: ~/Library/Logs/TagFiles.log\n\n请确认端口 8765 未被占用。" buttons {"确定"} default button "确定" with icon stop with title "TagFiles"'
    exit 1
fi

# 打开浏览器
open "$APP_RES/TagFiles.html" 2>/dev/null || open "http://127.0.0.1:$PORT"

# 通知
osascript -e 'display notification "TagFiles 已启动，请在浏览器中操作" with title "TagFiles" subtitle "文件标签批量工具"'

# 保持进程存活（服务器在后台运行）
# 如果关闭此终端窗口，服务器继续在后台运行
wait $SERVER_PID 2>/dev/null
LAUNCHER

    chmod +x "$APP_DIR/Contents/MacOS/$APP_NAME"

    # ── 复制资源文件 ─────────────────────────────────
    info "复制资源文件..."
    cp "$SCRIPT_DIR/TagFiles.html"  "$APP_DIR/Contents/Resources/"
    cp "$SCRIPT_DIR/server.py"      "$APP_DIR/Contents/Resources/"
    cp "$SCRIPT_DIR/core_mac.py"    "$APP_DIR/Contents/Resources/"

    # ── Info.plist ────────────────────────────────────
    info "生成 Info.plist..."
    cat > "$APP_DIR/Contents/Info.plist" << 'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>zh_CN</string>
    <key>CFBundleExecutable</key>
    <string>TagFiles</string>
    <key>CFBundleIconFile</key>
    <string>tagfiles</string>
    <key>CFBundleIdentifier</key>
    <string>com.tagfiles.app</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>TagFiles</string>
    <key>CFBundleDisplayName</key>
    <string>TagFiles</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSMinimumSystemVersion</key>
    <string>10.13</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>LSApplicationCategoryType</key>
    <string>public.app-category.utilities</string>
    <key>NSSupportsAutomaticGraphicsSwitching</key>
    <true/>
</dict>
</plist>
PLIST

    ok ".app bundle 构建完成: $APP_DIR"
}

# ── 生成图标（纯色方块 + 文字，如无外部图标）───────
generate_icon() {
    ICON_PATH="$APP_DIR/Contents/Resources/${ICON_NAME}.icns"

    # 如果有自定义图标文件就用它
    if [ -f "$SCRIPT_DIR/${ICON_NAME}.icns" ]; then
        cp "$SCRIPT_DIR/${ICON_NAME}.icns" "$ICON_PATH"
        ok "使用自定义图标"
        return
    fi
    if [ -f "$SCRIPT_DIR/${ICON_NAME}.png" ]; then
        info "从 PNG 生成 .icns..."
        mkdir -p "$BUILD_DIR/icons"
        # 使用 sips 生成各种尺寸
        for size in 16 32 64 128 256 512; do
            sips -z $size $size "$SCRIPT_DIR/${ICON_NAME}.png" \
                --out "$BUILD_DIR/icons/icon_${size}x${size}.png" &>/dev/null || true
        done
        iconutil -c icns "$BUILD_DIR/icons" -o "$ICON_PATH" 2>/dev/null || \
            warn "图标生成失败，使用无图标模式"
        return
    fi

    # 没有外部图标——用 Python 生成一个简单的纯色图标
    info "生成内置图标..."
    $PYTHON -c "
import struct, os

def make_icns(path, size=256):
    '''生成纯色蓝色圆角方块图标'''
    from subprocess import check_call
    import tempfile

    # 用 Python 生成一个简单的 BMP → 转 PNG → 转 ICNS
    w, h = size, size
    pixels = []
    r_corner = size // 5

    for y in range(h):
        for x in range(w):
            # 圆角检测
            cx, cy = x, y
            in_rounded = True
            # 四个角
            corners = [(r_corner, r_corner), (w - r_corner, r_corner),
                       (r_corner, h - r_corner), (w - r_corner, h - r_corner)]
            for cor_x, cor_y in corners:
                dx, dy = cx - cor_x, cy - cor_y
                if (dx * (1 if dx < 0 else 1) > 0 and dy * (1 if dy < 0 else 1) > 0):
                    if (abs(dx)**2 + abs(dy)**2) < r_corner**2:
                        continue
                if (cx < r_corner or cx >= w - r_corner or
                    cy < r_corner or cy >= h - r_corner):
                    # 更精确的圆角
                    dist = min(
                        ((cx - r_corner)**2 + (cy - r_corner)**2)**0.5 if cx < r_corner*2 and cy < r_corner*2 else 999,
                        ((cx - (w - r_corner))**2 + (cy - r_corner)**2)**0.5 if cx >= w - r_corner*2 and cy < r_corner*2 else 999,
                        ((cx - r_corner)**2 + (cy - (h - r_corner))**2)**0.5 if cx < r_corner*2 and cy >= h - r_corner*2 else 999,
                        ((cx - (w - r_corner))**2 + (cy - (h - r_corner))**2)**0.5 if cx >= w - r_corner*2 and cy >= h - r_corner*2 else 999,
                    )
                    if dist > r_corner:
                        in_rounded = False
                        break

            if in_rounded:
                # 蓝色渐变 #3B82F6 -> #2563EB
                t = y / max(h - 1, 1)
                r_val = int(59 + (37 - 59) * t)
                g_val = int(130 + (99 - 130) * t)
                b_val = int(246 + (235 - 246) * t)
                pixels.extend([b_val, g_val, r_val, 255])
            else:
                pixels.extend([0, 0, 0, 0])

    # 写入临时 PNG
    tmpdir = tempfile.mkdtemp()
    raw_path = os.path.join(tmpdir, 'icon.rgba')

    with open(raw_path, 'wb') as f:
        f.write(bytearray(pixels))

    # 用 sips 转 PNG
    png16 = os.path.join(tmpdir, 'icon_16x16.png')
    png32 = os.path.join(tmpdir, 'icon_32x32.png')
    # ... 太复杂，直接跳过图标生成
    print('SKIP')
    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)

make_icns('$ICON_PATH')
" 2>/dev/null || true

    # Python 生成图标太复杂，跳过——macOS 会用默认图标
    warn "未提供图标文件（可选：放 tagfiles.png 或 tagfiles.icns 到同目录）"
    warn ".app 将使用默认 Terminal 图标，双击仍可正常运行"
}

# ── 打包 DMG ─────────────────────────────────────────
package_dmg() {
    DMG_PATH="$SCRIPT_DIR/$DMG_NAME.dmg"
    DMG_TEMP="$BUILD_DIR/${DMG_NAME}_temp.dmg"

    info "打包 .dmg（这需要几秒钟）..."
    rm -f "$DMG_PATH" "$DMG_TEMP"

    # 创建 DMG
    hdiutil create \
        -volname "$DMG_NAME" \
        -srcfolder "$BUILD_DIR" \
        -ov \
        -format UDRW \
        "$DMG_TEMP" \
        &>/dev/null

    # 挂载
    MOUNT_POINT="$BUILD_DIR/mnt"
    mkdir -p "$MOUNT_POINT"
    DEVICE=$(hdiutil attach -readwrite -noverify -noautoopen "$DMG_TEMP" -mountpoint "$MOUNT_POINT" 2>&1 | grep '/dev/' | head -1 | awk '{print $1}')

    if [ -z "$DEVICE" ]; then
        warn "无法挂载 DMG 进行美化，使用基本格式"
        rm -rf "$MOUNT_POINT"
        hdiutil create \
            -volname "$DMG_NAME" \
            -srcfolder "$BUILD_DIR" \
            -ov \
            -format UDZO \
            "$DMG_PATH" \
            &>/dev/null
    else
        # 创建 Applications 快捷方式
        ln -sf /Applications "$MOUNT_POINT/Applications" 2>/dev/null || true

        # 设置窗口布局（可选）
        osascript -e "
tell application \"Finder\"
    tell disk \"$DMG_NAME\"
        open
        set current view of container window to icon view
        set toolbar visible of container window to false
        set statusbar visible of container window to false
        set the bounds of container window to {200, 200, 600, 440}
        set theViewOptions to the icon view options of container window
        set arrangement of theViewOptions to not arranged
        set icon size of theViewOptions to 80
        set position of item \"$APP_NAME.app\" of container window to {110, 110}
        set position of item \"Applications\" of container window to {290, 110}
        update without registering applications
        delay 0.5
        close
        open
    end tell
end tell
" 2>/dev/null || true

        # 卸载
        hdiutil detach "$DEVICE" -force &>/dev/null || true

        # 转换为压缩格式
        hdiutil convert "$DMG_TEMP" \
            -format UDZO \
            -imagekey zlib-level=9 \
            -o "$DMG_PATH" \
            &>/dev/null

        rm -f "$DMG_TEMP"
        rm -rf "$MOUNT_POINT"
    fi

    # 验证
    if [ -f "$DMG_PATH" ]; then
        local size=$(du -sh "$DMG_PATH" | awk '{print $1}')
        ok "DMG 已生成: $DMG_PATH ($size)"
    else
        err "DMG 生成失败"
        exit 1
    fi
}

# ── 清理 ─────────────────────────────────────────────
cleanup() {
    info "清理构建中间文件..."
    rm -rf "$BUILD_DIR"
    ok "清理完成"
}

# ── 主流程 ───────────────────────────────────────────
main() {
    echo ""
    echo "╔════════════════════════════════════════════════╗"
    echo "║     TagFiles .dmg 构建器（仅限 macOS）          ║"
    echo "╚════════════════════════════════════════════════╝"
    echo ""

    check_files
    check_env
    echo ""

    info "开始构建..."
    build_app
    generate_icon
    package_dmg
    cleanup

    echo ""
    echo "══════════════════════════════════════════════════"
    echo ""
    ok "全部完成！"
    echo ""
    echo "📦 交付文件: $DMG_NAME.dmg"
    echo ""
    echo "📋 发给同事后的使用步骤:"
    echo "   1. 双击 $DMG_NAME.dmg 挂载"
    echo "   2. 拖 TagFiles.app 到 Applications 文件夹"
    echo "   3. 双击 TagFiles.app 即可使用"
    echo "   4. 首次打开如提示安全警告，右键 → 打开"
    echo ""
    echo "══════════════════════════════════════════════════"
    echo ""
}

main
