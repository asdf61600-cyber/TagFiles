"""
core_mac.py - macOS 文件标签引擎
通过 xattr 操作 com.apple.metadata:kMDItemKeywords 实现 Spotlight 标签读写

API 与 Windows core.py 完全一致，server.py 会自动按��台选择：
- macOS  → core_mac.py（xattr + binary plist）
- Windows → core.py（IPropertyStore COM）

macOS 上用到的系统调用：
  os.getxattr()  / os.setxattr()  / os.removexattr()
  配合 plistlib 读写 binary plist

若 Python < 3.3（极老版本），回退到 subprocess 调 /usr/bin/xattr。
"""

from __future__ import annotations

import os
import plistlib
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# ── 配置 ──────────────────────────────────────────────

DEFAULT_TAG = "contains-synthetic-performer"
XATTR_KEY = "com.apple.metadata:kMDItemKeywords"

# ── 平台检查 ──────────────────────────────────────────

IS_MAC = sys.platform == "darwin"

# ── xattr 读写（自动选择 os 模块或 subprocess 回退）───

_HAS_OS_XATTR = hasattr(os, "getxattr") and IS_MAC


def _read_keywords(filepath: str) -> list[str]:
    """读取文件的 kMDItemKeywords，返回标签列表"""
    if _HAS_OS_XATTR:
        try:
            data = os.getxattr(filepath, XATTR_KEY, options=os.XATTR_NOFOLLOW)
            obj = plistlib.loads(data)
            return [str(k) for k in obj] if isinstance(obj, list) else []
        except OSError:
            return []
    else:
        # subprocess 回退（极老 macOS / 应急）
        import subprocess
        try:
            out = subprocess.check_output(
                ["xattr", "-p", XATTR_KEY, filepath],
                stderr=subprocess.DEVNULL,
            )
            obj = plistlib.loads(out)
            return [str(k) for k in obj] if isinstance(obj, list) else []
        except (subprocess.CalledProcessError, FileNotFoundError):
            return []


def _write_keywords(filepath: str, keywords: list[str]) -> bool:
    """写入 kMDItemKeywords（binary plist 格式）"""
    data = plistlib.dumps(keywords, fmt=plistlib.FMT_BINARY)
    if _HAS_OS_XATTR:
        try:
            os.setxattr(filepath, XATTR_KEY, data, options=os.XATTR_NOFOLLOW)
            return True
        except OSError:
            return False
    else:
        import subprocess
        import tempfile
        try:
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp.write(data)
                tmp.flush()
                subprocess.check_call(
                    ["xattr", "-w", "-x", XATTR_KEY, tmp.name, filepath],
                    stderr=subprocess.DEVNULL,
                )
            os.unlink(tmp.name)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False


def _remove_xattr(filepath: str):
    """完全移除 kMDItemKeywords 属性"""
    if _HAS_OS_XATTR:
        try:
            os.removexattr(filepath, XATTR_KEY, options=os.XATTR_NOFOLLOW)
        except OSError:
            pass
    else:
        import subprocess
        try:
            subprocess.check_call(
                ["xattr", "-d", XATTR_KEY, filepath],
                stderr=subprocess.DEVNULL,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass


# ── 标签操作 ──────────────────────────────────────────

def _add_tag(filepath: str, tag: str) -> dict:
    try:
        keywords = _read_keywords(filepath)
        if tag in keywords:
            return _result(filepath, True, f"'{tag}' 已存在，跳过", ",".join(keywords), True, "add")
        keywords.append(tag)
        if _write_keywords(filepath, keywords):
            return _result(filepath, True, f"已添加 '{tag}'", ",".join(keywords), False, "add")
        return _result(filepath, False, "写入失败", "", False, "add")
    except Exception as e:
        return _result(filepath, False, str(e), "", False, "add")


def _remove_tag(filepath: str, tag: str) -> dict:
    try:
        keywords = _read_keywords(filepath)
        if tag not in keywords:
            return _result(filepath, True, f"'{tag}' 不存在，跳过", ",".join(keywords), False, "remove")
        keywords.remove(tag)
        if keywords:
            ok = _write_keywords(filepath, keywords)
        else:
            _remove_xattr(filepath)
            ok = True
        if ok:
            return _result(filepath, True, f"已移除 '{tag}'", ",".join(keywords), False, "remove")
        return _result(filepath, False, "写入失败", "", False, "remove")
    except Exception as e:
        return _result(filepath, False, str(e), "", False, "remove")


def _replace_tag(filepath: str, tag: str) -> dict:
    try:
        _remove_xattr(filepath)
        if _write_keywords(filepath, [tag]):
            return _result(filepath, True, f"已替换为 '{tag}'", tag, False, "replace")
        return _result(filepath, False, "写入失败", "", False, "replace")
    except Exception as e:
        return _result(filepath, False, str(e), "", False, "replace")


def _result(filepath, success, message, keywords, already_had, action):
    return {
        "file": filepath,
        "success": success,
        "message": message,
        "keywords": keywords,
        "already_had": already_had,
        "action": action,
    }


# ── 公开 API（与 Windows core.py 一致）────────────────

def process_files(paths: list[str], tag: str = DEFAULT_TAG,
                  action: str = "add", dry_run: bool = False) -> list[dict]:
    """批量处理文件（同步）"""
    if not IS_MAC:
        return [
            _result(p, False, "core_mac.py 仅支持 macOS，请在 Mac 上使用", "", False, action)
            for p in paths
        ]

    results = []
    for filepath in paths:
        if not os.path.exists(filepath):
            results.append(_result(filepath, False, "文件不存在", "", False, action))
            continue
        if dry_run:
            current = _read_keywords(filepath)
            has_tag = tag in current
            note = f"试运行: {'已有' if has_tag else '没有'} '{tag}'" + (
                f" → {'跳过' if not (action == 'add' and not has_tag or action == 'remove' and has_tag or action == 'replace') else '会变动'}"
            )
            results.append(_result(filepath, True, note, ",".join(current), has_tag, action))
            continue

        if action == "add":
            results.append(_add_tag(filepath, tag))
        elif action == "remove":
            results.append(_remove_tag(filepath, tag))
        elif action == "replace":
            results.append(_replace_tag(filepath, tag))
        else:
            results.append(_result(filepath, False, f"未知操作: {action}", "", False, action))

    return results


def process_files_threaded(paths: list[str], tag: str = DEFAULT_TAG,
                           action: str = "add", dry_run: bool = False,
                           callback=None) -> list[dict]:
    """批量处理（多线程，callback(filepath, status, info) 用于进度通知）"""
    if not IS_MAC:
        return process_files(paths, tag, action, dry_run)

    results = []

    def _worker(filepath):
        r = _process_one_internal(filepath, tag, action, dry_run)
        if callback:
            callback(
                filepath,
                "done" if r["success"] else "error",
                {"message": r["message"], "keywords": r["keywords"], "already_had": r["already_had"]},
            )
        return r

    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = {pool.submit(_worker, p): p for p in paths}
        for future in as_completed(tasks):
            results.append(future.result())

    return results


def _process_one_internal(filepath, tag, action, dry_run):
    if not os.path.exists(filepath):
        return _result(filepath, False, "文件不存在", "", False, action)
    if dry_run:
        current = _read_keywords(filepath)
        has_tag = tag in current
        return _result(filepath, True, f"试运行: {'已有' if has_tag else '没有'}", ",".join(current), has_tag, action)

    fn = {"add": _add_tag, "remove": _remove_tag, "replace": _replace_tag}.get(action)
    if fn:
        return fn(filepath, tag)
    return _result(filepath, False, f"未知操作: {action}", "", False, action)


def collect_files_from_paths(paths: list[str], recursive: bool = True) -> list[str]:
    """从路径列表收集所有文件（支持文件夹递归）"""
    if not IS_MAC:
        return [p for p in paths if os.path.isfile(p)]

    files = []
    for p in paths:
        path = Path(p)
        if path.is_file():
            if str(path) not in files:
                files.append(str(path))
        elif path.is_dir() and recursive:
            for f in path.rglob("*"):
                if f.is_file() and str(f) not in files:
                    files.append(str(f))
    return files


# ── 命令行自测 ────────────────────────────────────────

if __name__ == "__main__":
    if not IS_MAC:
        print("[core_mac] 错误: 此模块仅支持 macOS")
        sys.exit(1)

    print(f"[core_mac] macOS 标签引擎")
    print(f"[core_mac] xattr key: {XATTR_KEY}")
    print()

    if len(sys.argv) < 2:
        print("用法: python core_mac.py <文件路径...>  [--remove] [--dry]")
        sys.exit(1)

    action = "add"
    dry = False
    files = []

    for a in sys.argv[1:]:
        if a == "--remove":
            action = "remove"
        elif a == "--replace":
            action = "replace"
        elif a == "--dry":
            dry = True
        else:
            files.append(a)

    for fp in files:
        current = _read_keywords(fp)
        print(f"  文件: {fp}")
        print(f"  当前标签: {current}")

    results = process_files(files, action=action, dry_run=dry)
    for r in results:
        status = "✓" if r["success"] else "✗"
        print(f"  {status} {r['message']}  |  标签: {r['keywords']}  |  已有: {r['already_had']}")

    if not dry:
        for fp in files:
            print(f"  验证 {fp}: {_read_keywords(fp)}")
