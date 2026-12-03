# TagFiles — Windows 版

把文件/文件夹批量打上 `contains-synthetic-performer` 标签（写入资源管理器「标记」列，即 `System.Keywords`）。

- `app.py` — CustomTkinter 图形界面（拖动文件/文件夹、实时进度、深/浅色主题）
- `core.py` — 打标签引擎（IPropertyStore COM；不可写时依次退 Comment/Subject，最后退 NTFS 备用数据流 ADS）
- `TagFiles.spec` / `build.bat` — PyInstaller 打包配置

## 运行（从源码）

```bat
pip install -r requirements.txt
python app.py
```

## 打包成 exe

```bat
pip install pyinstaller
pyinstaller --noconfirm --clean TagFiles.spec
```
产物在 `dist\TagFiles.exe`（单文件）。或直接双击 `build.bat`。
