"""
tagfiles_gui.py - TagFiles 原生一键版（macOS 双击即用）

设计目标：给非技术同事用的、零安装、双击就开的小工具。
- 原生窗口（tkinter，Python 自带）
- 文件/文件夹用系统原生对话框选择，拿到的都是真实绝对路径（彻底避开
  浏览器沙箱拿不到路径的老问题）
- 打标签逻辑完全复用已测试过的 core_mac.py（xattr + Spotlight）
- 打包成 .app 后由 PyInstaller 内置 Python，目标机无需安装任何东西

注意：只有真正的 macOS 才能写标签；在其它系统上打开只会提示"仅支持 macOS"，
方便开发者在 Windows 上做界面冒烟测试。
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# 复用已验证的核心引擎
try:
    import core_mac
    DEFAULT_TAG = getattr(core_mac, "DEFAULT_TAG", "contains-synthetic-performer")
except Exception:  # pragma: no cover - 极端情况下核心模块缺失
    core_mac = None
    DEFAULT_TAG = "contains-synthetic-performer"


APP_TITLE = "TagFiles 一键打标签"
IS_MAC = sys.platform == "darwin"

# 中文动作名 -> 核心引擎的 action 值
ACTION_MAP = {
    "添加标签": "add",
    "移除标签": "remove",
    "替换全部标签": "replace",
}


class TagFilesApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.paths: list[str] = []          # 用户选中的原始路径（文件或文件夹）
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.worker: threading.Thread | None = None

        self._build_ui()
        self._poll_events()

    # ── 界面 ──────────────────────────────────────────
    def _build_ui(self):
        self.root.title(APP_TITLE)
        self.root.geometry("640x520")
        self.root.minsize(560, 440)

        pad = {"padx": 12}

        # 标题
        header = ttk.Frame(self.root)
        header.pack(fill="x", pady=(14, 6), **pad)
        ttk.Label(header, text="文件批量属性标记", font=("Helvetica", 16, "bold")).pack(anchor="w")
        ttk.Label(
            header,
            text="把文件/文件夹加进列表，选好标签和动作，点「开始」即可。",
            foreground="#666",
        ).pack(anchor="w", pady=(2, 0))

        # 选择区
        pick = ttk.LabelFrame(self.root, text="1. 选择文件或文件夹")
        pick.pack(fill="x", pady=8, **pad)
        row = ttk.Frame(pick)
        row.pack(fill="x", padx=10, pady=8)
        ttk.Button(row, text="选择文件夹…", command=self.choose_folder).pack(side="left")
        ttk.Button(row, text="选择文件…", command=self.choose_files).pack(side="left", padx=(8, 0))
        ttk.Button(row, text="清空列表", command=self.clear_paths).pack(side="left", padx=(8, 0))
        self.count_label = ttk.Label(row, text="已选 0 项", foreground="#666")
        self.count_label.pack(side="right")

        # 已选路径预览
        self.paths_box = tk.Listbox(pick, height=4)
        self.paths_box.pack(fill="x", padx=10, pady=(0, 10))

        # 设置区
        cfg = ttk.LabelFrame(self.root, text="2. 标签与动作")
        cfg.pack(fill="x", pady=8, **pad)
        cfg_row = ttk.Frame(cfg)
        cfg_row.pack(fill="x", padx=10, pady=10)

        ttk.Label(cfg_row, text="标签名：").pack(side="left")
        self.tag_var = tk.StringVar(value=DEFAULT_TAG)
        ttk.Entry(cfg_row, textvariable=self.tag_var, width=34).pack(side="left")

        action_row = ttk.Frame(cfg)
        action_row.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Label(action_row, text="动作：").pack(side="left")
        self.action_var = tk.StringVar(value="添加标签")
        for name in ACTION_MAP:
            ttk.Radiobutton(action_row, text=name, value=name, variable=self.action_var).pack(
                side="left", padx=(0, 12)
            )
        self.dry_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(action_row, text="仅预览（不改动）", variable=self.dry_var).pack(side="left")

        # 开始按钮
        self.start_btn = ttk.Button(self.root, text="开始处理", command=self.start)
        self.start_btn.pack(fill="x", padx=12, pady=(4, 4))
        self.progress = ttk.Progressbar(self.root, mode="determinate")
        self.progress.pack(fill="x", padx=12)

        # 结果区
        logf = ttk.LabelFrame(self.root, text="3. 处理结果")
        logf.pack(fill="both", expand=True, pady=8, **pad)
        self.log = tk.Text(logf, height=10, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True, padx=10, pady=8, side="left")
        sb = ttk.Scrollbar(logf, command=self.log.yview)
        sb.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=sb.set)

        if not IS_MAC or core_mac is None:
            self._append("⚠️ 当前不是 macOS，打标签不可用；此界面仅用于预览/开发。\n")
        else:
            self._append("就绪。\n")

    # ── 选择路径 ──────────────────────────────────────
    def choose_folder(self):
        d = filedialog.askdirectory(title="选择要打标签的文件夹")
        if d:
            self._add_paths([d])

    def choose_files(self):
        files = filedialog.askopenfilenames(title="选择要打标签的文件")
        if files:
            self._add_paths(list(files))

    def _add_paths(self, paths):
        for p in paths:
            if p not in self.paths:
                self.paths.append(p)
                self.paths_box.insert("end", p)
                self.paths_box.see("end")
        self._refresh_count()

    def clear_paths(self):
        self.paths.clear()
        self.paths_box.delete(0, "end")
        self._refresh_count()

    def _refresh_count(self):
        self.count_label.configure(text=f"已选 {len(self.paths)} 项")

    # ── 工具 ──────────────────────────────────────────
    def _append(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_busy(self, busy: bool):
        state = "disabled" if busy else "normal"
        self.start_btn.configure(state=state)
        self.progress.configure(value=0, maximum=100)

    # ── 开始处理 ──────────────────────────────────────
    def start(self):
        if self.worker and self.worker.is_alive():
            return
        if not self.paths:
            messagebox.showwarning(APP_TITLE, "请先选择文件或文件夹。")
            return
        tag = self.tag_var.get().strip()
        if not tag:
            messagebox.showwarning(APP_TITLE, "标签名不能为空。")
            return
        if not IS_MAC or core_mac is None:
            messagebox.showerror(APP_TITLE, "当前系统不是 macOS，无法写文件标签。")
            return

        action = ACTION_MAP[self.action_var.get()]
        dry_run = self.dry_var.get()

        # 展开文件（文件夹递归）
        try:
            real = core_mac.collect_files_from_paths(self.paths, recursive=True)
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"收集文件失败：{e}")
            return
        if not real:
            messagebox.showinfo(APP_TITLE, "没有找到可处理的文件。")
            return

        self._append(f"\n开始处理 {len(real)} 个文件（动作：{self.action_var.get()}"
                     f"{'，仅预览' if dry_run else ''}）…\n")
        self._set_busy(True)
        self.progress.configure(maximum=len(real), value=0)

        self.worker = threading.Thread(
            target=self._run,
            args=(real, tag, action, dry_run),
            daemon=True,
        )
        self.worker.start()

    def _run(self, real, tag, action, dry_run):
        def cb(filepath, status, info):
            self.events.put(("file", filepath, status, info))

        try:
            results = core_mac.process_files_threaded(
                real, tag=tag, action=action, dry_run=dry_run, callback=cb
            )
            self.events.put(("done", results))
        except Exception as e:  # 兜底，绝不静默
            self.events.put(("error", str(e)))

    # ── 事件轮询（线程安全地刷新界面）──────────────────
    def _poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "file":
                    _, filepath, status, info = ev
                    name = os.path.basename(filepath)
                    mark = "✓" if status == "done" else "✗"
                    msg = info.get("message", "") if isinstance(info, dict) else ""
                    self._append(f"  {mark} {name} — {msg}\n")
                    self.progress.step(1)
                elif kind == "done":
                    results = ev[1]
                    ok = sum(1 for r in results if r.get("success"))
                    already = sum(1 for r in results if r.get("already_had"))
                    fail = len(results) - ok
                    self._append(
                        f"\n完成：成功 {ok}，失败 {fail}，其中已存在跳过 {already}。\n"
                    )
                    self._set_busy(False)
                elif kind == "error":
                    self._append(f"\n错误：{ev[1]}\n")
                    self._set_busy(False)
                    messagebox.showerror(APP_TITLE, f"处理出错：{ev[1]}")
        except queue.Empty:
            pass
        self.root.after(80, self._poll_events)


def main():
    root = tk.Tk()
    try:
        # macOS 上把窗口提到前台
        root.lift()
        root.attributes("-topmost", True)
        root.after(300, lambda: root.attributes("-topmost", False))
    except Exception:
        pass
    TagFilesApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
