"""
core.py - 通过 IPropertyStore 写入文件 System.Keywords（Windows「标记」列）。

完全用 ctypes 直接调 Win32 API：SHGetPropertyStoreFromParsingName + IPropertyStore。
所有 COM 操作 CoInitialize / Release 收尾。
"""

from __future__ import annotations

import ctypes
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, asdict
from typing import Iterable, Callable


# --------------------------------------------------------------------------
# 常量与结构
# --------------------------------------------------------------------------
VT_EMPTY = 0
VT_LPWSTR = 31
VT_BSTR = 8
VT_VECTOR = 0x1000
GPS_READWRITE = 0x2
GPS_READ = 0x1

shell32 = ctypes.windll.shell32
ole32 = ctypes.windll.ole32
oleaut32 = ctypes.windll.oleaut32


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [
        ("fmtid", _GUID),
        ("pid", ctypes.c_ulong),
    ]


class _PROPVARIANT(ctypes.Structure):
    """x64 PROPVARIANT: vt(2) + 3xWORD(6) + union(8) = 16 bytes
    For scalar types (VT_LPWSTR, VT_BSTR, etc.) the data fits in 16 bytes.
    For VT_VECTOR types, cElems(4)+padding(4)+pElems(8)=16 bytes in union,
    making the effective size 24 bytes. PropVariantClear handles all variants.
    """
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("_u", ctypes.c_byte * 16),  # 16-byte union (supports VT_VECTOR extension)
    ]


shell32.SHGetPropertyStoreFromParsingName.argtypes = [
    ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_int,
    ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
]
shell32.SHGetPropertyStoreFromParsingName.restype = ctypes.c_long

ole32.CoInitialize.argtypes = [ctypes.c_void_p]
ole32.CoInitialize.restype = ctypes.c_long
ole32.CoUninitialize.argtypes = []
ole32.CoUninitialize.restype = None

oleaut32.SysAllocString.argtypes = [ctypes.c_wchar_p]
oleaut32.SysAllocString.restype = ctypes.c_void_p
oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
oleaut32.SysFreeString.restype = None

ole32.PropVariantClear.argtypes = [ctypes.c_void_p]
ole32.PropVariantClear.restype = ctypes.c_long

ole32.CoTaskMemAlloc.argtypes = [ctypes.c_ulong]
ole32.CoTaskMemAlloc.restype = ctypes.c_void_p
ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
ole32.CoTaskMemFree.restype = None

IID_IPROPERTYSTORE = _GUID()
ctypes.windll.ole32.IIDFromString(
    ctypes.c_wchar_p("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"),
    ctypes.byref(IID_IPROPERTYSTORE),
)

# System.Keywords / System.Comment / System.Subject
# FMTID 均为 {F29F85E0-4FF9-1068-AB91-08002B27B3D9} (FMTID_System)
PK_KEYWORDS = _PROPERTYKEY()
PK_KEYWORDS.fmtid = _GUID()
ctypes.windll.ole32.IIDFromString(
    ctypes.c_wchar_p("{F29F85E0-4FF9-1068-AB91-08002B27B3D9}"),
    ctypes.byref(PK_KEYWORDS.fmtid),
)
PK_KEYWORDS.pid = 5  # Tags 标记

PK_COMMENT = _PROPERTYKEY()
PK_COMMENT.fmtid = _GUID()
ctypes.windll.ole32.IIDFromString(
    ctypes.c_wchar_p("{F29F85E0-4FF9-1068-AB91-08002B27B3D9}"),
    ctypes.byref(PK_COMMENT.fmtid),
)
PK_COMMENT.pid = 6  # Comment 备注（标量字符串）

PK_SUBJECT = _PROPERTYKEY()
PK_SUBJECT.fmtid = _GUID()
ctypes.windll.ole32.IIDFromString(
    ctypes.c_wchar_p("{F29F85E0-4FF9-1068-AB91-08002B27B3D9}"),
    ctypes.byref(PK_SUBJECT.fmtid),
)
PK_SUBJECT.pid = 3  # Subject 主题（标量字符串）


# --------------------------------------------------------------------------
# 跳过系统/受保护目录
# --------------------------------------------------------------------------
SKIP_DIRS = {
    "System Volume Information",
    "$RECYCLE.BIN",
    "$Recycle.Bin",
    "$SysReset",
    "Config.Msi",
    "Recovery",
}


@dataclass
class TagResult:
    file: str
    success: bool
    message: str
    keywords: str = ""
    already_had: bool = False
    action: str = "add"

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------
# COM 助手
# --------------------------------------------------------------------------
def _vmethod(obj_ptr: int, index: int) -> int:
    vtbl = ctypes.c_void_p.from_address(obj_ptr).value
    return ctypes.c_void_p.from_address(
        vtbl + index * ctypes.sizeof(ctypes.c_void_p)
    ).value


def _com_release(obj_ptr: int):
    if not obj_ptr:
        return
    try:
        fp = _vmethod(obj_ptr, 2)
        FUNC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        FUNC(fp)(obj_ptr)
    except Exception:
        pass


def _co_init() -> bool:
    """CoInitialize，返回 True 表示需要 uninit"""
    try:
        hr = ole32.CoInitialize(None)
        return hr in (0, 1)  # S_OK or S_FALSE
    except OSError:
        return False


def _co_uninit():
    try:
        ole32.CoUninitialize()
    except Exception:
        pass


# --------------------------------------------------------------------------
# IPropertyStore 操作
# --------------------------------------------------------------------------
def _read_pkey(store_ptr: int, pkey: _PROPERTYKEY) -> list[str]:
    """从 IPropertyStore 读取指定 PKey 的值，返回归一化后的标签列表。

    同时支持 VT_VECTOR|VT_LPWSTR（字符串数组，如 Keywords）和
    VT_LPWSTR/VT_BSTR（单字符串，如 Comment / Subject；按逗号切分）。
    """
    if not store_ptr:
        return []
    FUNC_GV = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p,
        ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT),
    )
    gv = FUNC_GV(_vmethod(store_ptr, 5))

    pv = (_PROPVARIANT * 1)()
    pk = (_PROPERTYKEY * 1)()
    pk[0] = pkey

    hr = gv(store_ptr, pk, pv)
    if hr != 0:
        return []

    parts: list[str] = []
    try:
        vt = pv[0].vt
        pv_addr = ctypes.addressof(pv)

        if vt == VT_EMPTY:
            parts = []
        elif vt & VT_VECTOR:
            # VT_VECTOR | VT_LPWSTR: cElems at offset 8 (ULONG), pElems at offset 16 (LPWSTR*)
            c_elems = ctypes.c_ulong.from_address(pv_addr + 8).value
            p_elems = ctypes.c_void_p.from_address(pv_addr + 16).value
            if p_elems and c_elems > 0:
                for i in range(c_elems):
                    str_ptr = ctypes.c_void_p.from_address(p_elems + i * 8).value
                    if str_ptr:
                        try:
                            parts.append(ctypes.wstring_at(str_ptr))
                        except Exception:
                            pass
        elif vt in (VT_LPWSTR, VT_BSTR):
            # 单字符串：指针在偏移 8 处；按逗号切分回标签列表
            p_ptr = ctypes.c_void_p.from_address(pv_addr + 8).value
            if p_ptr:
                s = ctypes.wstring_at(p_ptr)
                parts = [t.strip() for t in s.replace("，", ",").split(",") if t.strip()]
    finally:
        ole32.PropVariantClear(ctypes.byref(pv[0]))

    seen: set[str] = set()
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _write_keywords(store_ptr: int, keywords: list[str]) -> bool:
    """向 IPropertyStore 写入 System.Keywords，以 VT_VECTOR|VT_LPWSTR 格式。

    每个标签作为独立的 LPWSTR 元素写入向量中，与 Windows 属性处理器的
    内部存储格式一致。
    """
    if not store_ptr:
        return False

    n = len(keywords)

    # 分配字符串数组：n 个 CoTaskMem LPWSTR + 指针数组
    strings: list[int] = []

    if n == 0:
        # 空关键词：写入空 VT_VECTOR
        pv = (_PROPVARIANT * 1)()
        pv[0].vt = VT_VECTOR | VT_LPWSTR
        pv[0]._u = (ctypes.c_byte * 16)(*([0] * 16))
        # cElems = 0, pElems = NULL

        pk = (_PROPERTYKEY * 1)()
        pk[0] = PK_KEYWORDS

        FUNC_SV = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p,
            ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT),
        )
        FUNC_C = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        sv = FUNC_SV(_vmethod(store_ptr, 6))
        cm = FUNC_C(_vmethod(store_ptr, 7))

        hr = sv(store_ptr, pk, pv)
        if hr != 0:
            return False
        hr2 = cm(store_ptr)
        if hr2 != 0:
            return False
        ole32.PropVariantClear(ctypes.byref(pv[0]))
        return True

    try:
        # 1. 为每个关键词分配 LPWSTR
        for kw in keywords:
            encoded = kw.encode("utf-16-le") + b"\x00\x00"
            mem = ole32.CoTaskMemAlloc(len(encoded))
            if not mem:
                # 回滚已分配的
                for s in strings:
                    ole32.CoTaskMemFree(s)
                return False
            ctypes.memmove(mem, encoded, len(encoded))
            strings.append(mem)

        # 2. 分配指针数组 (LPWSTR*)
        ptr_array_size = n * ctypes.sizeof(ctypes.c_void_p)
        ptr_array = ole32.CoTaskMemAlloc(ptr_array_size)
        if not ptr_array:
            for s in strings:
                ole32.CoTaskMemFree(s)
            return False

        for i, s in enumerate(strings):
            ctypes.c_void_p.from_address(ptr_array + i * ctypes.sizeof(ctypes.c_void_p)).value = s

        # 3. 构造 PROPVARIANT: VT_VECTOR|VT_LPWSTR
        pv = (_PROPVARIANT * 1)()
        pv[0].vt = VT_VECTOR | VT_LPWSTR
        pv[0]._u = (ctypes.c_byte * 16)(*([0] * 16))

        # cElems at offset 8 (ULONG)
        ctypes.c_ulong.from_address(ctypes.addressof(pv) + 8).value = n
        # pElems at offset 16 (void*)
        ctypes.c_void_p.from_address(ctypes.addressof(pv) + 16).value = ptr_array

        # 4. SetValue + Commit
        pk = (_PROPERTYKEY * 1)()
        pk[0] = PK_KEYWORDS

        FUNC_SV = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p,
            ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT),
        )
        FUNC_C = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        sv = FUNC_SV(_vmethod(store_ptr, 6))
        cm = FUNC_C(_vmethod(store_ptr, 7))

        hr = sv(store_ptr, pk, pv)
        if hr != 0:
            ole32.PropVariantClear(ctypes.byref(pv[0]))
            return False

        hr2 = cm(store_ptr)
        if hr2 != 0:
            ole32.PropVariantClear(ctypes.byref(pv[0]))
            return False

        # 5. 释放 — PropVariantClear 会负责清理 VT_VECTOR 内存
        ole32.PropVariantClear(ctypes.byref(pv[0]))
        return True

    except Exception:
        return False


def _write_pkey(store_ptr: int, pkey: _PROPERTYKEY, value: str) -> bool:
    """向 IPropertyStore 写入单个标量字符串属性（如 Comment / Subject）。

    与 _write_keywords 的向量写入不同，标量属性（VT_LPWSTR）一次只存一个
    字符串；我们把标签用逗号拼成一个字符串写入，读出时再按逗号切回列表。
    成功后释放我们分配的字符串内存。
    """
    if not store_ptr:
        return False

    encoded = (value or "").encode("utf-16-le") + b"\x00\x00"
    mem = ole32.CoTaskMemAlloc(len(encoded))
    if not mem:
        return False
    ctypes.memmove(mem, encoded, len(encoded))
    try:
        pv = (_PROPVARIANT * 1)()
        pv[0].vt = VT_LPWSTR
        pv[0]._u = (ctypes.c_byte * 16)(*[0] * 16)
        ctypes.c_void_p.from_address(ctypes.addressof(pv) + 8).value = mem

        pk = (_PROPERTYKEY * 1)()
        pk[0] = pkey

        FUNC_SV = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p,
            ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT),
        )
        FUNC_C = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        sv = FUNC_SV(_vmethod(store_ptr, 6))
        cm = FUNC_C(_vmethod(store_ptr, 7))

        hr = sv(store_ptr, pk, pv)
        if hr != 0:
            return False
        hr2 = cm(store_ptr)
        if hr2 != 0:
            return False
        return True
    except Exception:
        return False
    finally:
        ole32.CoTaskMemFree(mem)


# --------------------------------------------------------------------------
# NTFS 备用数据流 (ADS) 兜底存储
# --------------------------------------------------------------------------
# 部分格式（如 .psd）Windows 没有可写 System.Keywords 的属性处理器，
# 连 IPropertyStore 都以失败打开；即便打开，System.Keywords(标记)/
# System.Comment(备注)/System.Subject(主题) 这三个可见属性也都写不进去。
# 对于这类文件，退而用 NTFS 备用数据流 `:tagfiles.keywords` 保存标签，
# 保证标签可持久化且能被本工具读回。
#
# 重要限制（务必如实告知用户）：ADS 中的标签不会显示在资源管理器的
# 「标记 / 备注 / 主题」任何一列（那些列读的都是 System.* 属性），
# 仅本工具自身可见。ADS 仅在 NTFS 本地盘有效，位于 FAT/exFAT/网络盘/
# 部分云同步（OneDrive、Dropbox 等）目录时会被过滤或写入失败。
ADS_STREAM = "tagfiles.keywords"


def _read_ads_keywords(filepath: str) -> list[str]:
    """从 NTFS 备用数据流读取标签列表（每行一个）。"""
    stream = filepath + ":" + ADS_STREAM
    try:
        with open(stream, "r", encoding="utf-8") as f:
            raw = f.read()
    except (FileNotFoundError, OSError, ValueError):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for line in raw.split("\n"):
        k = line.strip()
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _write_ads_keywords(filepath: str, keywords: list[str]) -> bool:
    """写入 NTFS 备用数据流；空列表写入空流（等价清空标签）。

    优先尝试删除数据流以保持干净；若删除被安全软件/沙箱拦截，
    则退化为写入空流，确保清空操作始终成功。
    """
    stream = filepath + ":" + ADS_STREAM
    try:
        if not keywords:
            try:
                os.remove(stream)
            except FileNotFoundError:
                return True
            except OSError:
                # 删除被拦截：退化为写入空流
                with open(stream, "w", encoding="utf-8"):
                    pass
            return True
        with open(stream, "w", encoding="utf-8") as f:
            f.write("\n".join(keywords) + "\n")
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------
# 单文件处理（原生 IPropertyStore 路径）
# 返回结果 dict；返回 None 表示「属性处理器不可用，应交 ADS 兜底」
#
# 多 PKey 兜底顺序（都写入「可见」的 Windows 属性，优先让资源管理器能看见）：
#   1) System.Keywords  (PID 5, 向量)  -> 资源管理器「标记」列
#   2) System.Comment   (PID 6, 标量)  -> 资源管理器「备注」列
#   3) System.Subject   (PID 3, 标量)  -> 资源管理器「主题」列
# 三个可见属性都写不进去（如 .psd 没有可写属性处理器）时，才交 ADS 兜底。
# --------------------------------------------------------------------------
def _reopen_store(filepath: str) -> int | None:
    """重新打开属性存储用于验证。失败返回 None。"""
    ppv = ctypes.c_void_p()
    hr = shell32.SHGetPropertyStoreFromParsingName(
        filepath, None, GPS_READWRITE,
        ctypes.byref(IID_IPROPERTYSTORE), ctypes.byref(ppv),
    )
    if hr != 0 or not ppv.value:
        return None
    return ppv.value


def _pkey_label(kind: str) -> str:
    return {
        "keywords": "资源管理器「标记」列",
        "comment": "资源管理器「备注」列",
        "subject": "资源管理器「主题」列",
    }.get(kind, kind)


def _attempt_pkey(
    filepath: str, store_ptr: int, pkey: _PROPERTYKEY,
    is_vector: bool, kind: str, tag: str, action: str, dry_run: bool,
) -> dict | None:
    """在已打开的 store 上尝试读写某个 PKey。成功返回结果 dict，失败返回 None。"""
    try:
        existing = _read_pkey(store_ptr, pkey)
    except Exception:
        return None

    if action == "add":
        if tag in existing:
            return _result(
                filepath, True, f"已包含该标签（{_pkey_label(kind)}）",
                ", ".join(existing), action, already_had=True,
                storage=f"native:{kind}",
            )
        new_list = existing + [tag]
    elif action == "remove":
        new_list = [k for k in existing if k != tag]
    else:  # replace
        new_list = [tag]

    new_list = _normalize_keywords(new_list)
    new_value = ", ".join(new_list)

    if dry_run:
        return _result(
            filepath, True, f"[试运行] 将写入（{_pkey_label(kind)}）",
            new_value, action, already_had=False, storage=f"native:{kind}",
        )

    ok = False
    try:
        if is_vector:
            ok = _write_keywords(store_ptr, new_list)
        else:
            ok = _write_pkey(store_ptr, pkey, new_value)
    except Exception:
        ok = False
    if not ok:
        return None  # 该 PKey 不可写，尝试下一个

    # 重新打开以验证（Commit 后同一 store 可能读到旧值）
    reopened = _reopen_store(filepath)
    if reopened is None:
        return None
    try:
        verify = _read_pkey(reopened, pkey)
    finally:
        _com_release(reopened)

    if action == "add" and tag not in verify:
        return None
    msg = {
        "add": f"已添加（{_pkey_label(kind)}）",
        "remove": f"已移除（{_pkey_label(kind)}）",
        "replace": f"已替换（{_pkey_label(kind)}）",
    }[action]
    return _result(
        filepath, True, msg,
        ", ".join(verify), action, already_had=False,
        storage=f"native:{kind}",
    )


def _process_native(filepath: str, tag: str, action: str, dry_run: bool) -> dict | None:
    filepath = os.path.abspath(filepath)
    if not os.path.exists(filepath):
        return _result(filepath, False, "文件不存在", "", action)
    if not os.path.isfile(filepath):
        return _result(filepath, False, "不是文件", "", action)

    co_uninit = _co_init()
    ppv = ctypes.c_void_p()
    try:
        hr = shell32.SHGetPropertyStoreFromParsingName(
            filepath, None, GPS_READWRITE,
            ctypes.byref(IID_IPROPERTYSTORE),
            ctypes.byref(ppv),
        )
        if hr != 0 or not ppv.value:
            # 属性处理器不可用（如 .psd 没有可写属性处理器）→ 交给 ADS 兜底
            return None

        store = ppv.value
        # 依次尝试可见属性，命中第一个可写的
        attempts = [
            (PK_KEYWORDS, True, "keywords"),
            (PK_COMMENT, False, "comment"),
            (PK_SUBJECT, False, "subject"),
        ]
        for pkey, is_vector, kind in attempts:
            res = _attempt_pkey(filepath, store, pkey, is_vector, kind, tag, action, dry_run)
            if res is not None:
                return res
        # 三个可见属性都写不进去 → 交给 ADS 兜底
        return None
    except Exception:
        # 任何未捕获异常都交给 ADS 兜底
        return None
    finally:
        if ppv.value:
            _com_release(ppv.value)
        if co_uninit:
            _co_uninit()


# --------------------------------------------------------------------------
# 单文件处理（NTFS 备用数据流 路径，兜底用）
# --------------------------------------------------------------------------
def _process_ads(filepath: str, tag: str, action: str, dry_run: bool) -> dict:
    filepath = os.path.abspath(filepath)
    if not os.path.exists(filepath):
        return _result(filepath, False, "文件不存在", "", action, storage="ads")
    if not os.path.isfile(filepath):
        return _result(filepath, False, "不是文件", "", action, storage="ads")

    try:
        existing = _read_ads_keywords(filepath)

        if action == "add":
            if tag in existing:
                return _result(
                    filepath, True, "已包含该标签（备用数据流·仅本工具可见）",
                    ", ".join(existing), action, already_had=True, storage="ads",
                )
            new_list = existing + [tag]
        elif action == "remove":
            new_list = [k for k in existing if k != tag]
        else:  # replace
            new_list = [tag]

        new_list = _normalize_keywords(new_list)
        new_value = ", ".join(new_list)

        if dry_run:
            return _result(
                filepath, True, "[试运行] 将写入（备用数据流·仅本工具可见）",
                new_value, action, already_had=False, storage="ads",
            )

        if not _write_ads_keywords(filepath, new_list):
            return _result(
                filepath, False,
                "备用数据流写入失败（可能位于不支持 ADS 的盘/云同步目录）",
                "", action, storage="ads",
            )

        verify = _read_ads_keywords(filepath)
        if action == "add" and tag not in verify:
            return _result(
                filepath, False,
                "写入后读取未发现目标标签（备用数据流未持久化）",
                ", ".join(verify), action, already_had=False, storage="ads",
            )
        msg = {
            "add": "已存入备用数据流（仅本工具可见）",
            "remove": "已移除备用数据流（仅本工具可见）",
            "replace": "已替换备用数据流（仅本工具可见）",
        }[action]
        return _result(
            filepath, True, msg,
            ", ".join(verify), action, already_had=False, storage="ads",
        )
    except Exception as e:
        return _result(
            filepath, False, f"备用数据流处理异常: {e}", "", action, storage="ads",
        )


# --------------------------------------------------------------------------
# 单文件处理：原生优先，失败兜底到 ADS
# --------------------------------------------------------------------------
def _process_one(filepath: str, tag: str, action: str, dry_run: bool) -> dict:
    native = _process_native(filepath, tag, action, dry_run)
    if native is not None:
        return native
    return _process_ads(filepath, tag, action, dry_run)


def _normalize_keywords(raw_list: list[str]) -> list[str]:
    seen = set()
    out = []
    for k in raw_list:
        k = (k or "").strip()
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _result(filepath, success, message, keywords, action, already_had=False, storage="native") -> dict:
    return {
        "file": filepath,
        "success": bool(success),
        "message": message,
        "keywords": keywords or "",
        "already_had": bool(already_had),
        "action": action,
        "storage": storage,
    }


# --------------------------------------------------------------------------
# 公开 API
# --------------------------------------------------------------------------
def process_files(
    files: Iterable[str],
    tag: str = "contains-synthetic-performer",
    action: str = "add",
    dry_run: bool = False,
) -> list[dict]:
    files_list = [str(f) for f in files]
    if not files_list:
        return []
    if action not in ("add", "remove", "replace"):
        raise ValueError(f"action 必须是 add/remove/replace，收到: {action}")
    if not tag.strip():
        raise ValueError("tag 不能为空")

    results: list[dict] = []
    for f in files_list:
        results.append(_process_one(f, tag, action, dry_run))
    return results


def process_files_threaded(
    files: list[str],
    tag: str,
    action: str,
    dry_run: bool,
    on_progress: Callable | None = None,
    max_workers: int = 4,
) -> list[dict]:
    total = len(files)
    all_results: list[dict] = []
    done = 0
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {
            ex.submit(_process_one, f, tag, action, dry_run): f
            for f in files
        }
        for fut in as_completed(futures):
            try:
                r = fut.result()
            except Exception as e:
                f = futures[fut]
                r = _result(f, False, f"线程异常: {e}", "", action)
            all_results.append(r)
            done += 1
            if on_progress:
                try:
                    on_progress(done, total)
                except Exception:
                    pass
    by_file = {r["file"]: r for r in all_results}
    return [by_file.get(f) or _result(f, False, "未在结果中找到", "", action) for f in files]


def is_image(path: str) -> bool:
    p = path.lower()
    return p.endswith((
        ".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif",
        ".webp", ".heic", ".heif", ".gif", ".jfif",
    ))


def collect_files_from_paths(paths: Iterable[str], recursive: bool = True) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        if not raw:
            continue
        p = os.path.normpath(raw)
        if not os.path.exists(p):
            continue
        if os.path.isfile(p):
            if p not in seen:
                seen.add(p); out.append(p)
            continue
        if os.path.isdir(p):
            if recursive:
                for root, dirs, files in os.walk(p):
                    dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
                    for name in files:
                        full = os.path.join(root, name)
                        if full not in seen:
                            seen.add(full); out.append(full)
            else:
                for name in os.listdir(p):
                    full = os.path.join(p, name)
                    if os.path.isfile(full) and full not in seen:
                        seen.add(full); out.append(full)
    return out
