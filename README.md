# TagFiles

> 给**亚马逊平台人物图片**做「属性标签」自动化的跨平台小工具：一键把文件/文件夹打上 `contains-synthetic-performer` 标签，满足「含 AI 生成人物形象的图片必须标注」的合规要求。

[![Release](https://img.shields.io/github/v/release/asdf61600-cyber/TagFiles)](https://github.com/asdf61600-cyber/TagFiles/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS-lightgrey)

![TagFiles 界面预览](docs/ui.png)

## 这是什么

亚马逊等平台要求：商品图里若包含 **AI 合成的真人形象（synthetic performer）**，必须在图片属性里打上 `contains-synthetic-performer` 标记。手工逐张去文件属性里敲这个标签，又慢又容易漏。TagFiles 把它自动化：把文件或整个文件夹拖进来，批量写入该标签——Windows 资源管理器的「标记」列、macOS 访达的「关键词」里立刻可见（见上图）。

## 功能

- 批量 **添加 / 移除 / 替换** 标签（默认 `contains-synthetic-performer`，可改）
- 拖拽文件或整个文件夹（递归处理子目录）
- 实时进度 + 逐文件结果 + 日志
- **Dry Run 试运行**：先预览，不写盘
- Windows 深色 / 浅色 / 跟随系统三种主题
- 幂等：重复添加不会产生重复条目

## 下载

去 [**Releases**](https://github.com/asdf61600-cyber/TagFiles/releases) 下载对应平台：

| 平台 | 文件 | 说明 |
|---|---|---|
| Windows | `TagFiles.exe` | 单文件，双击即用。首次可能被杀软误报（PyInstaller 特征），添加信任即可。 |
| macOS | `TagFiles.dmg` | Apple 芯片（arm64）。双击挂载 → 拖入「应用程序」→ 首次右键「打开」。 |

## 使用

**Windows**
- 双击 `TagFiles.exe` 打开界面，拖入文件/文件夹 → 选动作 → 开始处理。
- 或直接把文件/文件夹拖到 `TagFiles.exe` 图标上，批量处理。

**macOS**
- 双击 `.dmg` 挂载，把 `TagFiles` 拖进「应用程序」，双击打开。
- 选择文件夹/文件 → 确认标签名 → 开始处理。

## 验证标签是否打上

- **Windows**：右键文件 →「属性」→「详细信息」→「标记」列应为 `contains-synthetic-performer`（上图左）。
- **macOS**：选中文件按 `Cmd + I` 看「关键词」，或终端 `mdls 文件名 | grep kMDItemKeywords`。

![在 Windows「标记」/ macOS「关键词」中查看标签](docs/preview.png)

## 技术实现

- **Windows**（`windows/`）：`core.py` 通过 **IPropertyStore COM** 写 `System.Keywords`（标记）；写不进时依次退 `System.Comment`（备注）/ `System.Subject`（主题）；三者都不可写时再退 **NTFS 备用数据流（ADS）**。界面用 CustomTkinter + tkinterdnd2。
- **macOS**（`macos/`）：`core_mac.py` 通过 **xattr** 读写 `com.apple.metadata:kMDItemKeywords`（Spotlight 关键词）。界面用 tkinter。

## 从源码构建

**Windows**
```bat
cd windows
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm --clean TagFiles.spec
:: 产物: windows\dist\TagFiles.exe
```
或直接双击 `windows\build.bat`。

**macOS**
```bash
cd macos
./build_macos.sh   # 需要带 tkinter 的 Python3：brew install python@3.12 python-tk@3.12
# 产物: macos/TagFiles.dmg
```

**自动构建 / 发版**：推一个 `v*` 标签，GitHub Actions 会自动在云端 Windows 与 macOS 上分别构建，并把两个安装包一起发布到 Releases。

## 仓库结构

```
windows/   Windows 源码（app.py + core.py）+ 打包配置（TagFiles.spec / build.bat）
macos/     macOS 源码（tagfiles_gui.py + core_mac.py）+ 打包脚本（build_macos.sh）
.github/   CI：云端构建 + 自动发版
docs/      截图
```

## 已知限制

- **PSD / AI 等设计格式**：Windows 没有可写的属性处理器，`System.Keywords` 写不进，会退到 ADS（仅本工具可识别、资源管理器「标记」列看不到）——这是 Windows 平台限制，不是 bug。macOS 用 xattr，对任意格式（含 PSD）都原生支持。
- **未签名**：Windows 版可能被杀软误报；macOS 版首次需右键 →「打开」。
- 标签存在文件属性里，随文件移动保留；但 FAT / exFAT / 部分云同步目录不支持 ADS（Windows 备用方案）。

## License

[MIT](LICENSE)
