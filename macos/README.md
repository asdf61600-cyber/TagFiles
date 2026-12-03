# TagFiles — macOS 版

把文件/文件夹批量打上 `contains-synthetic-performer` 标签（写入 Spotlight 关键词 `com.apple.metadata:kMDItemKeywords`，访达「关键词」可见）。

- `tagfiles_gui.py` — 原生窗口（系统文件选择框 → 批量写入，复用 core_mac）
- `core_mac.py` — 打标签引擎（xattr + plistlib，任意文件格式都支持，含 PSD）
- `build_macos.sh` / `build.command` — 打包成 `.app` + `.dmg`（PyInstaller，自带 Python，目标机零安装）

## 从源码运行

```bash
python3 tagfiles_gui.py   # 需要带 tkinter 的 Python3
```

## 打包成 .dmg

```bash
./build_macos.sh          # 需带 tkinter 的 Python3：brew install python@3.12 python-tk@3.12
# 产物: macos/TagFiles.dmg
```

或在 Finder 里双击 `build.command`。
