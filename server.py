"""
server.py - TagFiles HTML 版后端 API 服务器（Windows + macOS 双平台）
使用 Python stdlib，零依赖。启动后 HTML 前端通过 fetch 调用。
自动检测平台并加载对应核心引擎：
  Windows → core.py（IPropertyStore COM）
  macOS   → core_mac.py（xattr + Spotlight）
"""

from __future__ import annotations

import json
import os
import sys
import platform
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

PORT = 8765

sys.path.insert(0, os.path.dirname(__file__))

# ── 平台自适应加载 ────────────────────────────────────

_current_platform = platform.system()
if _current_platform == "Darwin":
    from core_mac import process_files, process_files_threaded, collect_files_from_paths
    _engine = "macOS (xattr + Spotlight)"
elif _current_platform == "Windows":
    from core import process_files, process_files_threaded, collect_files_from_paths
    _engine = "Windows (IPropertyStore COM)"
else:
    print(f"[TagFiles] 警告: 不支持的平台 '{_current_platform}'，尝试加载 macOS 引擎作为回退")
    try:
        from core_mac import process_files, process_files_threaded, collect_files_from_paths
        _engine = f"{_current_platform} (core_mac 回退)"
    except ImportError:
        from core import process_files, process_files_threaded, collect_files_from_paths
        _engine = f"{_current_platform} (core 回退)"

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 静默日志

    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in CORS_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def do_OPTIONS(self):
        self.send_response(204)
        for k, v in CORS_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/ping":
            self._json({"ok": True, "message": "TagFiles server running"})
        elif parsed.path == "/api/collect":
            # 通过 query ?path=xxx 收集文件（这里用 POST 更方便，GET 仅做 ping）
            self._json({"files": []})
        else:
            self._json({"error": "Not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        body = self._read_body()
        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError:
            self._json({"error": "Invalid JSON"}, 400)
            return

        if parsed.path == "/api/process":
            files = data.get("files", [])
            tag = data.get("tag", "contains-synthetic-performer")
            action = data.get("action", "add")
            dry_run = data.get("dry_run", False)

            if not files:
                self._json({"error": "No files provided"}, 400)
                return
            if not tag:
                self._json({"error": "Tag is empty"}, 400)
                return

            # 同步处理（小批量），大批量用 ThreadPoolExecutor 分批
            real = collect_files_from_paths(files, recursive=True)
            if not real:
                self._json({"results": []})
                return

            try:
                results = process_files(real, tag=tag, action=action, dry_run=dry_run)
            except Exception as e:
                self._json({"results": [{"file": p, "success": False, "message": str(e),
                                         "keywords": "", "already_had": False,
                                         "action": action} for p in real]})
                return

            self._json({"results": results})

        elif parsed.path == "/api/collect":
            paths = data.get("paths", [])
            expanded = collect_files_from_paths(paths, recursive=True)
            self._json({"files": expanded})

        else:
            self._json({"error": "Not found"}, 404)


def main():
    # 检查是否已经开始
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", PORT))
        sock.close()
    except OSError:
        print(f"[TagFiles] 端口 {PORT} 已被占用，可能在运行中")
        return

    server = HTTPServer(("127.0.0.1", PORT), Handler)
    print(f"[TagFiles] 引擎: {_engine}")
    print(f"[TagFiles] 服务器已启动: http://127.0.0.1:{PORT}")
    print(f"[TagFiles] 按 Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[TagFiles] 服务器已停止")
        server.shutdown()


if __name__ == "__main__":
    main()
