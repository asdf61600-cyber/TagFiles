# TagFiles 一键版（macOS·双击即用）

给**非技术同事**用的文件批量打标签小工具：双击打开，选文件夹 → 点「开始」，就批量写入
`contains-synthetic-performer` 标签。**目标电脑不需要装 Python 或任何东西。**

---

## 一、这一版解决了老版本的三个坑

| 老版本的问题 | 这一版怎么解决 |
|---|---|
| 浏览器拿不到真实文件路径，拖进去其实一个都打不上 | 改成**原生窗口 + 系统文件选择框**，拿到的都是真实路径 |
| 目标 Mac 要自己装 Python3 | 用 PyInstaller 把 Python **打包进 App 里**，目标机零安装 |
| 界面是网页，还得开本地服务器 | 直接是桌面窗口，双击就开，无浏览器、无端口 |

打标签的核心逻辑**完全复用原来已测试的 `core_mac.py`**（xattr + Spotlight），不重写。

---

## 二、怎么生成 .dmg（你不用有 Mac，二选一）

### 方式 A：GitHub Actions 云端 Mac（推荐，你只有 Windows 也能出包）

1. 把整个 `TagFiles-macOS` 文件夹作为一个仓库推到 GitHub（私有仓库即可）。
2. 打开仓库的 **Actions** 页 → 选「构建 macOS 安装包」→ 点 **Run workflow**。
3. 等 3~5 分钟跑完 → 在该次运行页面底部 **Artifacts** 下载 `TagFiles-mac-dmg`，里面就是 `TagFiles.dmg`。

> 说明：GitHub 现在只有 Apple 芯片(arm64)的 macOS 构建机，产出的包适用于 Apple Silicon Mac；
> 老 Intel Mac 需要另出，告诉我即可。

### 方式 B：借任意一台 Mac，双击构建一次

把整个文件夹拷到 Mac 上（AirDrop / 网盘 / git clone 都行，注意保持文件一起），然后：

- **双击 `build.command`**；
- 若双击没反应：右键 → 打开；或终端里 `cd` 到该文件夹后运行 `bash build.command`。

脚本会自动找带 tkinter 的 Python，没有会提示怎么装（装官网 Python 即可）。
跑完文件夹里会出现 **`TagFiles.dmg`**。

---

## 三、拿到 .dmg 的同事怎么用

1. 双击 `.dmg` 打开 → 把 `TagFiles` 拖进「应用程序」。
2. 双击 `TagFiles` 打开。
3. **首次打开若提示「无法验证开发者」**：右键点 `TagFiles` → 选「打开」→ 再点「打开」。
   （这是 Mac 对未签名软件的保护，不是病毒；App 内部用一次即可，之后正常双击。）
4. 窗口里：选文件夹/文件 → 确认标签名 → 选动作（添加/移除/替换）→ 点「开始处理」。

---

## 四、验证标签是否打上

- **图形界面**：Finder 里选中文件 → `Cmd + I` → 看「标签」。
- **终端**：`mdls 文件名 | grep kMDItemKeywords`，看到 `contains-synthetic-performer` 即成功。

---

## 五、文件说明

| 文件 | 作用 |
|---|---|
| `tagfiles_gui.py` | 原生窗口程序（复用 core_mac.py 的逻辑） |
| `core_mac.py` | macOS 打标签引擎（xattr + Spotlight），沿用原版 |
| `build_macos.sh` | 在 Mac 上打包成 .app + .dmg |
| `build.command` | 双击运行上面的打包脚本 |
| `.github/workflows/build-macos.yml` | GitHub Actions 云端自动出包 |
| `requirements-build.txt` | 构建期依赖（PyInstaller） |
| `server.py` / `TagFiles.html` / `build_dmg.sh` | **老版本留档**，一键版不再需要它们 |

---

## 六、常见问题

**Q：双击 .app 提示损坏/无法打开？**
A：右键 → 打开。若仍不行，是未签名 + 下载隔离属性所致，让 IT 用
`xattr -dr com.apple.quarantine /Applications/TagFiles.app` 去掉隔离属性即可。

**Q：构建脚本说找不到带 tkinter 的 Python3？**
A：装官网 Python（自带 tkinter）：https://www.python.org/downloads/macos/ ，或
`brew install python@3.12 python-tk@3.12`。

**Q：能改标签名 / 支持别的标签吗？**
A：窗口里「标签名」可以直接改；不填则默认 `contains-synthetic-performer`。
