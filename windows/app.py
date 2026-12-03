"""
app.py - 文件批量打标签 GUI

现代化 CustomTkinter 界面：
- 大尺寸拖拽区（支持文件 / 文件夹）
- 实时文件列表 + 状态徽章
- 后台 PowerShell 处理不阻塞 UI
- 暗色 / 亮色 / 跟随系统 三种主题
- 支持命令行参数（拖文件到 EXE 上直接处理）
"""

from __future__ import annotations

import os
import sys
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Callable

# tkinterdnd2 必须先于 tkinter 创建 root
from tkinterdnd2 import TkinterDnD, DND_FILES

import customtkinter as ctk

from core import process_files, process_files_threaded, collect_files_from_paths, is_image


APP_NAME = "TagFiles Pro"
APP_VERSION = "1.0.0"
DEFAULT_TAG = "contains-synthetic-performer"

# 配色（深色 / 亮色 / 强调）
COLOR_BG_DARK = "#0f1115"
COLOR_BG_DARK_2 = "#1a1d24"
COLOR_BG_LIGHT = "#f6f7fb"
COLOR_BG_LIGHT_2 = "#ffffff"
ACCENT = "#6366f1"        # indigo-500
ACCENT_HOVER = "#4f46e5"
SUCCESS = "#10b981"
WARNING = "#f59e0b"
DANGER = "#ef4444"
MUTED = "#6b7280"


# ============================================================================
# Worker thread: 在后台跑 PowerShell 处理，通过队列把进度/结果回传主线程
# ============================================================================
class Worker:
    def __init__(self):
        self.thread: threading.Thread | None = None
        self.cancel = threading.Event()
        self.queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()

    def is_busy(self) -> bool:
        with self._lock:
            return self.thread is not None and self.thread.is_alive()

    def start(
        self,
        files: list[str],
        tag: str,
        action: str,
        dry_run: bool,
    ):
        if self.is_busy():
            return False
        self.cancel.clear()

        def _on_progress(done: int, total: int):
            self.queue.put(("progress", done, total))

        def _run():
            try:
                results = process_files_threaded(
                    files, tag=tag, action=action, dry_run=dry_run,
                    on_progress=_on_progress,
                )
                if self.cancel.is_set():
                    self.queue.put(("cancelled", results))
                else:
                    self.queue.put(("done", results))
            except Exception as e:
                self.queue.put(("error", str(e)))

        self.thread = threading.Thread(target=_run, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.cancel.set()

    def poll(self) -> tuple | None:
        try:
            return self.queue.get_nowait()
        except queue.Empty:
            return None


# ============================================================================
# 可拖拽列表项
# ============================================================================
class FileRow(ctk.CTkFrame):
    """单行文件项：图标 + 文件名 + 路径 + 状态徽章"""

    def __init__(self, master, filepath: str, **kwargs):
        super().__init__(master, fg_color="transparent", corner_radius=8, **kwargs)
        self.filepath = filepath
        self.status = "pending"
        self.status_text = "等待处理"

        self.grid_columnconfigure(1, weight=1)

        # 类型徽标
        self.icon_lbl = ctk.CTkLabel(
            self, text=self._icon_for(filepath), width=24,
            font=ctk.CTkFont(size=14), text_color=MUTED,
        )
        self.icon_lbl.grid(row=0, column=0, padx=(10, 6), pady=8, sticky="w")

        # 文件名
        name = os.path.basename(filepath)
        parent = os.path.dirname(filepath)
        display = name
        if len(display) > 50:
            display = display[:22] + "…" + display[-25:]

        self.name_lbl = ctk.CTkLabel(
            self, text=display, font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        )
        self.name_lbl.grid(row=0, column=1, padx=2, pady=(8, 0), sticky="ew")

        self.path_lbl = ctk.CTkLabel(
            self, text=parent, font=ctk.CTkFont(size=11),
            text_color=MUTED, anchor="w",
        )
        self.path_lbl.grid(row=1, column=1, padx=2, pady=(0, 8), sticky="ew")

        # 状态徽章
        self.badge = ctk.CTkLabel(
            self, text=self.status_text, width=88, height=24,
            corner_radius=12, fg_color=("#e5e7eb", "#272a32"),
            text_color=("#374151", "#9ca3af"),
            font=ctk.CTkFont(size=11, weight="bold"),
        )
        self.badge.grid(row=0, column=2, rowspan=2, padx=10, pady=8, sticky="e")

        # 删除按钮（小）
        self.remove_btn = ctk.CTkButton(
            self, text="×", width=28, height=28, corner_radius=14,
            fg_color="transparent", hover_color=("#e5e7eb", "#272a32"),
            text_color=MUTED, font=ctk.CTkFont(size=16, weight="bold"),
            command=self._on_remove,
        )
        self.remove_btn.grid(row=0, column=3, rowspan=2, padx=(0, 8), pady=8, sticky="e")

    def _icon_for(self, p: str) -> str:
        ext = os.path.splitext(p)[1].lower()
        if ext in (".psd", ".ai", ".eps", ".svg", ".indd", ".xd"):
            return "🎨"
        if ext in (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tiff", ".tif", ".jfif"):
            return "🖼"
        if ext in (".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv"):
            return "🎬"
        if ext in (".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"):
            return "🎵"
        if ext in (".pdf",):
            return "📕"
        if ext in (".doc", ".docx"):
            return "📘"
        if ext in (".xls", ".xlsx"):
            return "📗"
        if ext in (".ppt", ".pptx"):
            return "📙"
        if ext in (".zip", ".rar", ".7z", ".tar", ".gz"):
            return "🗜"
        return "📄"

    def _on_remove(self):
        if hasattr(self.master, "remove_row"):
            self.master.remove_row(self)

    def set_status(self, kind: str, text: str):
        self.status = kind
        self.status_text = text
        color_map = {
            "pending": (("#e5e7eb", "#272a32"), ("#374151", "#9ca3af")),
            "processing": ((ACCENT, ACCENT), ("white", "white")),
            "success": ((SUCCESS, SUCCESS), ("white", "white")),
            "already": ((WARNING, WARNING), ("white", "white")),
            "ads": ((WARNING, WARNING), ("white", "white")),
            "fail": ((DANGER, DANGER), ("white", "white")),
        }
        fg, text_color = color_map.get(kind, color_map["pending"])
        self.badge.configure(text=text, fg_color=fg, text_color=text_color)


# ============================================================================
# 可滚动文件列表
# ============================================================================
class FileList(ctk.CTkScrollableFrame):
    def __init__(self, master, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.rows: dict[str, FileRow] = {}
        self.grid_columnconfigure(0, weight=1)
        self._empty_label: ctk.CTkLabel | None = None
        self._show_empty()

    def _show_empty(self):
        if self._empty_label is None:
            self._empty_label = ctk.CTkLabel(
                self,
                text="📥  拖拽文件或文件夹到这里\n或者点击下方「添加文件 / 添加文件夹」",
                font=ctk.CTkFont(size=14),
                text_color=MUTED,
                justify="center",
            )
            self._empty_label.grid(row=0, column=0, padx=20, pady=80, sticky="nsew")

    def _hide_empty(self):
        if self._empty_label is not None:
            self._empty_label.destroy()
            self._empty_label = None

    def add_files(self, paths: list[str]) -> int:
        added = 0
        # 展开文件夹
        expanded = collect_files_from_paths(paths, recursive=True)
        for p in expanded:
            if p in self.rows:
                continue
            self._hide_empty()
            row = FileRow(self, p)
            # row index = current count
            idx = len(self.rows)
            row.grid(row=idx, column=0, sticky="ew", padx=4, pady=2)
            self.rows[p] = row
            added += 1
        return added

    def clear(self):
        for r in list(self.rows.values()):
            r.destroy()
        self.rows.clear()
        self._show_empty()

    def remove_row(self, row: FileRow):
        if row.filepath in self.rows:
            del self.rows[row.filepath]
            row.destroy()
            self._repack()
        if not self.rows:
            self._show_empty()

    def _repack(self):
        for i, r in enumerate(self.rows.values()):
            r.grid_configure(row=i)

    def all_files(self) -> list[str]:
        return list(self.rows.keys())

    def reset_status(self):
        for r in self.rows.values():
            r.set_status("pending", "等待处理")


# ============================================================================
# 拖拽区
# ============================================================================
class DropZone(ctk.CTkFrame):
    def __init__(self, master, on_drop: Callable[[list[str]], None], **kwargs):
        super().__init__(
            master,
            fg_color=("#eef0ff", "#1c1f29"),
            corner_radius=16,
            border_width=2,
            border_color=("#c7d2fe", "#3a3f55"),
            **kwargs,
        )
        self.on_drop = on_drop
        self._is_dragging = False

        self.icon = ctk.CTkLabel(
            self, text="⤓",
            font=ctk.CTkFont(size=44, weight="bold"),
            text_color=ACCENT,
        )
        self.icon.pack(pady=(28, 6))

        self.title = ctk.CTkLabel(
            self, text="把文件 / 文件夹拖到这里",
            font=ctk.CTkFont(size=18, weight="bold"),
        )
        self.title.pack(pady=(0, 4))

        self.sub = ctk.CTkLabel(
            self, text="支持 图片 / 视频 / PDF / Office / PSD 设计稿 等等 · 可一次拖多个",
            font=ctk.CTkFont(size=12),
            text_color=MUTED,
        )
        self.sub.pack(pady=(0, 18))

        # 注册拖拽
        self.drop_target_register(DND_FILES)
        self.dnd_bind("<<Drop>>", self._on_drop)
        self.dnd_bind("<<DropEnter>>", self._on_enter)
        self.dnd_bind("<<DropLeave>>", self._on_leave)
        # 整个 frame 都接收
        for child in (self.icon, self.title, self.sub):
            child.drop_target_register(DND_FILES)
            child.dnd_bind("<<Drop>>", self._on_drop)
            child.dnd_bind("<<DropEnter>>", self._on_enter)
            child.dnd_bind("<<DropLeave>>", self._on_leave)

    def _parse_drop(self, data: str) -> list[str]:
        # tkinterdnd2 把多文件包成 "{path1} {path2}"，含空格的路径会加 {}
        result: list[str] = []
        if not data:
            return result
        s = data.strip()
        i = 0
        cur = []
        in_brace = False
        while i < len(s):
            ch = s[i]
            if ch == "{":
                in_brace = True
            elif ch == "}":
                in_brace = False
                token = "".join(cur).strip()
                if token:
                    result.append(token)
                cur = []
            elif ch == " " and not in_brace:
                token = "".join(cur).strip()
                if token:
                    result.append(token)
                cur = []
            else:
                cur.append(ch)
            i += 1
        token = "".join(cur).strip()
        if token:
            result.append(token)
        return [p for p in result if os.path.exists(p)]

    def _on_enter(self, event):
        self._is_dragging = True
        self.configure(
            fg_color=("#e0e7ff", "#252a3a"),
            border_color=(ACCENT, ACCENT),
        )

    def _on_leave(self, event):
        self._is_dragging = False
        self.configure(
            fg_color=("#eef0ff", "#1c1f29"),
            border_color=("#c7d2fe", "#3a3f55"),
        )

    def _on_drop(self, event):
        self._is_dragging = False
        self.configure(
            fg_color=("#eef0ff", "#1c1f29"),
            border_color=("#c7d2fe", "#3a3f55"),
        )
        paths = self._parse_drop(event.data)
        if paths:
            self.on_drop(paths)


# ============================================================================
# 主应用
# ============================================================================
class App(ctk.CTk):
    def __init__(self, initial_files: list[str] | None = None):
        super().__init__()

        # CustomTkinter 自己管理 Tk root，必须手动初始化 tkdnd 扩展
        try:
            TkinterDnD.require(self)
        except Exception as e:
            messagebox.showerror(
                "初始化失败",
                f"无法加载拖拽扩展 tkdnd，请确认系统支持。\n错误：{e}",
            )
            sys.exit(1)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(f"{APP_NAME} · 文件批量属性标记工具")
        self.geometry("1180x760")
        self.minsize(960, 600)

        # 设置任务栏图标（开发态用默认）
        try:
            self.iconbitmap(default="")  # 使用默认
        except Exception:
            pass

        self.worker = Worker()
        self._build_ui()
        self._poll_queue()

        if initial_files:
            self.after(150, lambda: self._add_paths(initial_files))

    # ---------------- UI 构建 ----------------
    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # 顶栏
        self._build_header(row=0)

        # 左侧：拖拽区 + 文件列表
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=1, column=0, padx=(16, 8), pady=(0, 8), sticky="nsew")
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)

        self.drop_zone = DropZone(left, on_drop=self._add_paths, height=150)
        self.drop_zone.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        # 列表容器
        list_container = ctk.CTkFrame(left, corner_radius=12, fg_color=("#ffffff", "#1a1d24"))
        list_container.grid(row=1, column=0, sticky="nsew")
        list_container.grid_rowconfigure(1, weight=1)
        list_container.grid_columnconfigure(0, weight=1)

        # 列表头
        list_head = ctk.CTkFrame(list_container, fg_color="transparent", height=40)
        list_head.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 0))
        list_head.grid_columnconfigure(0, weight=1)

        self.list_count_lbl = ctk.CTkLabel(
            list_head, text="文件列表",
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.list_count_lbl.grid(row=0, column=0, sticky="w")

        self.clear_btn = ctk.CTkButton(
            list_head, text="清空", width=64, height=28,
            fg_color="transparent", hover_color=("#e5e7eb", "#272a32"),
            text_color=MUTED, font=ctk.CTkFont(size=12),
            command=self._on_clear,
        )
        self.clear_btn.grid(row=0, column=1, sticky="e")

        self.file_list = FileList(list_container)
        self.file_list.grid(row=1, column=0, sticky="nsew", padx=8, pady=8)

        # 右侧：控制面板
        right = ctk.CTkFrame(self, corner_radius=12, fg_color=("#ffffff", "#1a1d24"))
        right.grid(row=1, column=1, padx=(8, 16), pady=(0, 8), sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(4, weight=1)

        # 模式选择
        mode_frame = ctk.CTkFrame(right, fg_color="transparent")
        mode_frame.grid(row=0, column=0, padx=20, pady=(20, 8), sticky="ew")
        mode_frame.grid_columnconfigure((0, 1, 2), weight=1)

        ctk.CTkLabel(
            mode_frame, text="操作模式",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))

        self.mode_var = tk.StringVar(value="add")
        for i, (val, label) in enumerate([
            ("add", "➕  添加"),
            ("remove", "➖  移除"),
            ("replace", "🔄  替换"),
        ]):
            rb = ctk.CTkRadioButton(
                mode_frame, text=label, variable=self.mode_var, value=val,
                font=ctk.CTkFont(size=13), command=self._on_mode_change,
            )
            rb.grid(row=1, column=i, padx=4, sticky="w")

        # 标签输入
        tag_frame = ctk.CTkFrame(right, fg_color="transparent")
        tag_frame.grid(row=1, column=0, padx=20, pady=(12, 8), sticky="ew")
        tag_frame.grid_columnconfigure(0, weight=1)

        self.tag_label = ctk.CTkLabel(
            tag_frame, text="要添加的标记",
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.tag_label.grid(row=0, column=0, sticky="w", pady=(0, 4))

        self.tag_entry = ctk.CTkEntry(
            tag_frame, height=38, corner_radius=8,
            font=ctk.CTkFont(size=14),
            placeholder_text="例如 contains-synthetic-performer",
        )
        self.tag_entry.insert(0, DEFAULT_TAG)
        self.tag_entry.grid(row=1, column=0, sticky="ew")

        # 选项
        opts_frame = ctk.CTkFrame(right, fg_color="transparent")
        opts_frame.grid(row=2, column=0, padx=20, pady=(8, 8), sticky="ew")
        opts_frame.grid_columnconfigure(0, weight=1)

        self.dry_run_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            opts_frame, text="试运行（不真正写入）",
            variable=self.dry_run_var, font=ctk.CTkFont(size=12),
        ).grid(row=0, column=0, sticky="w")

        # 主操作按钮
        action_frame = ctk.CTkFrame(right, fg_color="transparent")
        action_frame.grid(row=3, column=0, padx=20, pady=(8, 8), sticky="ew")
        action_frame.grid_columnconfigure((0, 1), weight=1)

        self.add_files_btn = ctk.CTkButton(
            action_frame, text="📄  添加文件", height=36, corner_radius=8,
            fg_color=("#f3f4f6", "#272a32"),
            text_color=("#111827", "#e5e7eb"),
            hover_color=("#e5e7eb", "#323844"),
            font=ctk.CTkFont(size=13),
            command=self._on_add_files,
        )
        self.add_files_btn.grid(row=0, column=0, padx=(0, 4), sticky="ew")

        self.add_folder_btn = ctk.CTkButton(
            action_frame, text="📁  添加文件夹", height=36, corner_radius=8,
            fg_color=("#f3f4f6", "#272a32"),
            text_color=("#111827", "#e5e7eb"),
            hover_color=("#e5e7eb", "#323844"),
            font=ctk.CTkFont(size=13),
            command=self._on_add_folder,
        )
        self.add_folder_btn.grid(row=0, column=1, padx=(4, 0), sticky="ew")

        self.run_btn = ctk.CTkButton(
            action_frame, text="开始处理", height=44, corner_radius=10,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            font=ctk.CTkFont(size=15, weight="bold"),
            command=self._on_run,
        )
        self.run_btn.grid(row=1, column=0, columnspan=2, pady=(10, 0), sticky="ew")

        self.cancel_btn = ctk.CTkButton(
            action_frame, text="停止", height=36, corner_radius=10,
            fg_color="transparent", border_width=1,
            border_color=("#d1d5db", "#3a3f55"),
            text_color=("#6b7280", "#9ca3af"),
            font=ctk.CTkFont(size=13),
            command=self._on_cancel,
            state="disabled",
        )
        self.cancel_btn.grid(row=2, column=0, columnspan=2, pady=(8, 0), sticky="ew")

        # 进度 + 日志
        log_frame = ctk.CTkFrame(right, fg_color="transparent")
        log_frame.grid(row=4, column=0, padx=20, pady=(8, 8), sticky="nsew")
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_rowconfigure(1, weight=1)

        progress_row = ctk.CTkFrame(log_frame, fg_color="transparent")
        progress_row.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        progress_row.grid_columnconfigure(0, weight=1)

        self.progress = ctk.CTkProgressBar(progress_row, height=6, corner_radius=3)
        self.progress.set(0)
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.progress_lbl = ctk.CTkLabel(
            progress_row, text="", width=80,
            font=ctk.CTkFont(size=11), text_color=MUTED,
        )
        self.progress_lbl.grid(row=0, column=1, sticky="e")

        self.log_box = ctk.CTkTextbox(
            log_frame, corner_radius=8, wrap="word",
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=("#f9fafb", "#0f1115"),
        )
        self.log_box.grid(row=1, column=0, sticky="nsew")
        self.log_box.configure(state="disabled")
        self._log(f"{APP_NAME} v{APP_VERSION} 已就绪", level="info")

        # 底栏
        self._build_footer(row=2)

    def _build_header(self, row: int):
        header = ctk.CTkFrame(self, fg_color="transparent", height=58)
        header.grid(row=row, column=0, columnspan=2, padx=16, pady=(12, 4), sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        title_frame = ctk.CTkFrame(header, fg_color="transparent")
        title_frame.grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            title_frame, text="⚡",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=ACCENT,
        ).grid(row=0, column=0, padx=(0, 6))

        ctk.CTkLabel(
            title_frame, text=APP_NAME,
            font=ctk.CTkFont(size=20, weight="bold"),
        ).grid(row=0, column=1)

        ctk.CTkLabel(
            title_frame, text=f"v{APP_VERSION}",
            font=ctk.CTkFont(size=11), text_color=MUTED,
        ).grid(row=0, column=2, padx=(6, 0))

        # 主题切换
        self.appearance = ctk.StringVar(value="dark")
        ctk.CTkSegmentedButton(
            header, values=["浅色", "深色", "跟随系统"],
            variable=self.appearance, width=240, height=32,
            font=ctk.CTkFont(size=12),
            command=self._on_appearance_change,
        ).grid(row=0, column=1, sticky="e")

    def _build_footer(self, row: int):
        footer = ctk.CTkFrame(self, fg_color="transparent", height=24)
        footer.grid(row=row, column=0, columnspan=2, padx=16, pady=(0, 8), sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            footer,
            text="提示：把 EXE 拖到任意文件上也能直接处理（命令行模式） · 重复添加会自动跳过",
            font=ctk.CTkFont(size=11), text_color=MUTED,
        ).grid(row=0, column=0, sticky="w")

    # ---------------- 事件 ----------------
    def _on_appearance_change(self, value: str):
        mapping = {"浅色": "light", "深色": "dark", "跟随系统": "system"}
        ctk.set_appearance_mode(mapping[value])

    def _on_mode_change(self):
        mode = self.mode_var.get()
        if mode == "add":
            self.tag_label.configure(text="要添加的标记")
            self.run_btn.configure(text="开始添加标记")
        elif mode == "remove":
            self.tag_label.configure(text="要移除的标记")
            self.run_btn.configure(text="开始移除标记")
        else:
            self.tag_label.configure(text="替换为该标记")
            self.run_btn.configure(text="开始替换标记")

    def _on_add_files(self):
        paths = filedialog.askopenfilenames(title="选择要打标签的文件")
        if paths:
            self._add_paths(list(paths))

    def _on_add_folder(self):
        folder = filedialog.askdirectory(title="选择文件夹（递归处理所有文件）")
        if folder:
            self._add_paths([folder])

    def _on_clear(self):
        self.file_list.clear()
        self._update_count()

    def _on_run(self):
        files = self.file_list.all_files()
        if not files:
            messagebox.showinfo(APP_NAME, "请先添加文件。")
            return
        tag = self.tag_entry.get().strip()
        if not tag:
            messagebox.showerror(APP_NAME, "标签文本不能为空。")
            return
        action = self.mode_var.get()
        dry_run = self.dry_run_var.get()

        # 重置状态
        self.file_list.reset_status()
        self.progress.set(0)
        self.progress_lbl.configure(text="0 / %d" % len(files))
        self._log(f"\n— 开始处理 {len(files)} 个文件 — 模式: {action}  标签: {tag}  试运行: {dry_run}", level="info")

        self.run_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.worker.start(files, tag, action, dry_run)

    def _on_cancel(self):
        if self.worker.is_busy():
            self.worker.stop()
            self._log("⏹ 用户请求停止，等待当前块结束…", level="warn")

    def _add_paths(self, paths: list[str]):
        added = self.file_list.add_files(paths)
        self._update_count()
        if added:
            self._log(f"已添加 {added} 个文件", level="info")
        if self.file_list.all_files():
            self.file_list._hide_empty() if False else None  # noop

    def _update_count(self):
        n = len(self.file_list.all_files())
        self.list_count_lbl.configure(text=f"文件列表  ·  {n} 项")

    # ---------------- Worker 轮询 ----------------
    def _poll_queue(self):
        msg = self.worker.poll()
        if msg is not None:
            kind = msg[0]
            if kind == "progress":
                _, done, total = msg
                self.progress.set(done / max(total, 1))
                self.progress_lbl.configure(text=f"{done} / {total}")
                # 标记正在处理中的文件
                # 由于无法拿到具体哪个在 PS 内部，简单轮流标 processing
                files = self.file_list.all_files()
                in_progress = done
                for i, p in enumerate(files):
                    row = self.file_list.rows.get(p)
                    if row is None: continue
                    if i < in_progress:
                        if row.status in ("pending", "processing"):
                            # 由结果回调来标 final state
                            pass
                    elif i == in_progress and in_progress < total:
                        row.set_status("processing", "处理中…")
            elif kind == "done":
                _, results = msg
                self._apply_results(results)
                self._on_finish(cancelled=False)
            elif kind == "cancelled":
                _, results = msg
                self._apply_results(results)
                self._on_finish(cancelled=True)
            elif kind == "error":
                _, err = msg
                self._log(f"❌ 处理失败: {err}", level="error")
                self._on_finish(cancelled=False, error=True)
        self.after(120, self._poll_queue)

    def _apply_results(self, results: list[dict]):
        for r in results:
            row = self.file_list.rows.get(r["file"])
            if not row:
                continue
            storage = r.get("storage", "native")
            if r["success"] and r["already_had"]:
                row.set_status("already", "已有该标签")
                self._log(f"⚠  {os.path.basename(r['file'])} — 已有该标签", level="warn")
            elif r["success"] and storage == "ads":
                # 已写入备用数据流，但资源管理器不可见 —— 用警示色明确提示
                row.set_status("ads", "备用数据流")
                self._log(
                    f"⚠  {os.path.basename(r['file'])} — {r['message']}"
                    f"（注意：仅本工具可识别，资源管理器「标记」列看不到）",
                    level="warn",
                )
            elif r["success"]:
                short = {"add": "已添加", "remove": "已移除", "replace": "已替换"}.get(r["action"], "完成")
                row.set_status("success", short)
                self._log(f"✅ {os.path.basename(r['file'])} — {r['message']}", level="info")
            else:
                row.set_status("fail", "失败")
                self._log(f"❌ {os.path.basename(r['file'])} — {r['message']}", level="error")

    def _on_finish(self, cancelled: bool, error: bool = False):
        self.run_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.progress.set(1.0)
        if cancelled:
            self._log("⏹ 已停止", level="warn")
        elif error:
            self._log("— 处理异常结束 —", level="error")
        else:
            self._log("— 处理完成 —", level="info")

        # 弹出统计
        rows = list(self.file_list.rows.values())
        ok = sum(1 for r in rows if r.status == "success")
        already = sum(1 for r in rows if r.status == "already")
        fail = sum(1 for r in rows if r.status == "fail")
        pending = sum(1 for r in rows if r.status in ("pending", "processing"))
        msg = f"成功: {ok}  已有: {already}  失败: {fail}  未处理: {pending}"
        self.progress_lbl.configure(text=msg)
        if not error and not cancelled:
            messagebox.showinfo(APP_NAME, f"处理完成\n\n{msg}")

    def _log(self, text: str, level: str = "info"):
        self.log_box.configure(state="normal")
        prefix = {
            "info": "·", "warn": "!", "error": "✗",
        }.get(level, "·")
        self.log_box.insert("end", f"{prefix} {text}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")


# ============================================================================
# CLI mode: 拖到 EXE 上时静默处理
# ============================================================================
def run_cli(files: list[str]):
    """命令行模式：弹一个极简进度窗，处理完自动关。"""
    tag = DEFAULT_TAG
    # 用户可通过第一个 --tag xxx 参数覆盖
    if "--tag" in files:
        idx = files.index("--tag")
        if idx + 1 < len(files):
            tag = files[idx + 1]
            del files[idx:idx + 2]

    real = collect_files_from_paths(files, recursive=True)
    if not real:
        # 简单消息弹窗
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, "没有找到可处理的文件。", APP_NAME, 0x40)
        except Exception:
            print("No files found.")
        return

    # 极简进度窗
    progress_win = tk.Tk()
    progress_win.title(APP_NAME)
    progress_win.geometry("520x180+100+100")
    progress_win.attributes("-topmost", True)

    frm = tk.Frame(progress_win, padx=24, pady=20)
    frm.pack(fill="both", expand=True)
    title_lbl = tk.Label(frm, text=f"⚡ {APP_NAME}", font=("Segoe UI", 14, "bold"))
    title_lbl.pack(anchor="w")
    sub_lbl = tk.Label(frm, text=f"正在处理 {len(real)} 个文件…", font=("Segoe UI", 10))
    sub_lbl.pack(anchor="w", pady=(4, 12))
    pbar = tk.ttk.Progressbar(frm, length=460, mode="determinate", maximum=len(real))
    pbar.pack(fill="x")
    state_lbl = tk.Label(frm, text="", font=("Segoe UI", 9), fg="#6b7280", anchor="w", justify="left")
    state_lbl.pack(fill="x", pady=(8, 0))

    progress_win.update()

    results = []
    chunk = 50
    for i in range(0, len(real), chunk):
        part = real[i:i + chunk]
        try:
            r = process_files(part, tag=tag, action="add", dry_run=False)
        except Exception as e:
            r = [{"file": p, "success": False, "message": str(e),
                  "keywords": "", "already_had": False, "action": "add"} for p in part]
        results.extend(r)
        pbar["value"] = min(i + chunk, len(real))
        state_lbl["text"] = f"进度 {min(i + chunk, len(real))} / {len(real)}"
        progress_win.update()

    ok = sum(1 for r in results if r["success"] and not r.get("already_had"))
    already = sum(1 for r in results if r.get("already_had"))
    fail = len(results) - ok - already
    state_lbl["text"] = f"完成: 成功 {ok} · 已有 {already} · 失败 {fail}"
    progress_win.update()
    time.sleep(1.2)
    progress_win.destroy()


def main():
    # 如果是命令行模式（无 GUI 拖拽，由系统拖到 EXE 唤起），且至少传了一个文件
    if len(sys.argv) > 1:
        # 启发式：如果是带 .exe 的，sys.argv[0] 自身，剩下的为拖入路径
        # 但有些 EXE 模式会传额外的开关。默认全部视为路径
        files = [a for a in sys.argv[1:] if not a.startswith("--")]
        if files:
            try:
                run_cli(files)
            except Exception as e:
                try:
                    import ctypes
                    ctypes.windll.user32.MessageBoxW(0, f"处理失败: {e}", APP_NAME, 0x10)
                except Exception:
                    print(f"Error: {e}")
            return

    # GUI 模式
    initial = sys.argv[1:] if len(sys.argv) > 1 else None
    app = App(initial_files=initial)
    app.mainloop()


if __name__ == "__main__":
    main()
