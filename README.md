# TagFiles for macOS — 打包说明（给 Mac 用户）

这个文件夹是给 **macOS** 用的，用来把文件批量打上 `contains-synthetic-performer` 标签。
里面已经准备好了所有文件，你只需要在 Mac 上跑一个脚本，就能生成一个 `.dmg` 安装包。

---

## 一、这个文件夹里有什么

| 文件 | 作用 |
|------|------|
| `build_dmg.sh` | 打包脚本（一键生成 .dmg） |
| `server.py` | 后端程序（干实活的） |
| `core_mac.py` | macOS 标签引擎（写文件标签） |
| `TagFiles.html` | 操作界面（浏览器打开） |

> ⚠️ 这四个文件要放在**同一个文件夹**里，不要拆开。

---

## 二、你的朋友怎么打包（3 步）

### 第 1 步：拿到这个文件夹
把整个 `TagFiles-macOS` 文件夹拷到 Mac 上任意位置（桌面、下载都行）。

### 第 2 步：打开终端，运行脚本
在 Mac 上打开「终端」（Terminal，在启动台里搜 "终端"），然后：

```bash
# 进到文件夹（把文件夹拖进终端会自动填路径，很方便）
cd 把TagFiles-macOS文件夹拖到这里

# 给脚本加执行权限（第一次需要）
chmod +x build_dmg.sh

# 开始打包
./build_dmg.sh
```

脚本会自动：
1. 检查有没有装 Python 3（没装会弹窗告诉你怎么装）
2. 生成 `TagFiles.app`（真正能双击打开的应用）
3. 打包成 `TagFiles.dmg`

跑完终端会显示：`📦 交付文件: TagFiles.dmg`

### 第 3 步：把 .dmg 发给同事
生成的 `TagFiles.dmg` 就在文件夹里，发给同事即可。

---

## 三、拿到 .dmg 的人怎么用

1. 双击 `TagFiles.dmg` 挂载
2. 把 `TagFiles.app` **拖到「应用程序」文件夹**
3. 双击 `TagFiles.app` 打开
4. 浏览器自动弹出 → 把文件拖进去就能批量打标签

> 首次打开若弹出"无法验证开发者"的警告：
> 右键点击 `TagFiles.app` → 选择「打开」→ 再点「打开」即可。
> （这是 Mac 对未签名应用的保护，不是病毒。）

---

## 四、验证标签是否打上

**方法 A（图形界面）：**
在 Finder 里选中文件 → 按 `Cmd + I` → 看「标签」那一行

**方法 B（终端命令）：**
```bash
mdls 文件名 | grep kMDItemKeywords
```
如果看到 `contains-synthetic-performer` 就是成功了。

---

## 五、常见问题

**Q：提示 "command not found: python3"？**
A：没装 Python。终端跑 `brew install python3`（需要先装 Homebrew），或去 https://www.python.org/downloads/ 下载安装。

**Q：双击 .app 没反应？**
A：看下终端有没有报错，或看日志 `~/Library/Logs/TagFiles.log`。

**Q：能改标签名字吗？**
A：能。让开发同学改 `core_mac.py` 里的 `DEFAULT_TAG` 那一行的字符串即可。

**Q：标签存在文件哪里？**
A：存在 macOS 的扩展属性 `com.apple.metadata:kMDItemKeywords`（Spotlight 元数据），跟着文件走，拷到别处也在。

---

*本工具由 Senior Developer（高级开发工程师）制作。*
