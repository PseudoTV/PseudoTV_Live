"""In-memory HTTP proxy server for IPTV Simple, playback, Web Manager, and Multiroom."""

from __future__ import annotations

import gzip
import json
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from .constants import ADDON_VERSION, DEFAULT_PROXY_BIND, DEFAULT_PROXY_PORT
from .kodi_compat import log
from .mem_store import ChannelConfig, MemStore

_WEB_MANAGER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>PseudoTV Live MEM Manager</title>
<style>
  body { font-family: system-ui, sans-serif; background: #11161d; color: #e6edf3; margin: 0; padding: 20px; }
  h1 { margin: 0 0 8px; font-size: 1.4rem; }
  .stats { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 16px; }
  .card { background: #1b222c; border: 1px solid #2d3748; border-radius: 8px; padding: 10px 14px; }
  table { width: 100%; border-collapse: collapse; background: #1b222c; border-radius: 8px; overflow: hidden; }
  th, td { padding: 10px 12px; border-bottom: 1px solid #2d3748; text-align: left; }
  th { background: #222b38; font-size: 0.85rem; text-transform: uppercase; color: #9fb0c7; }
  button { background: #2f81f7; color: #fff; border: 0; padding: 6px 12px; border-radius: 6px; cursor: pointer; }
  button.danger { background: #da3633; }
  .row-actions { display: flex; gap: 8px; }
  form { display: flex; gap: 8px; flex-wrap: wrap; margin: 16px 0; }
  input, select { background: #0d1117; color: #e6edf3; border: 1px solid #30363d; padding: 6px 10px; border-radius: 6px; }
</style>
</head>
<body>
  <h1>PseudoTV Live MEM — In-Memory Manager</h1>
  <div class="stats" id="stats"></div>
  <form id="addForm">
    <input name="number" type="number" step="0.1" placeholder="Ch #" required style="width:80px" />
    <input name="name" placeholder="Channel Name" required />
    <select name="source_type">
      <option value="library">Library</option>
      <option value="xsp">Smart Playlist (XSP)</option>
      <option value="plugin">Plugin</option>
      <option value="iptv">IPTV</option>
    </select>
    <input name="source_path" placeholder="Source path / query" style="min-width:240px" />
    <input name="groups" placeholder="Groups (comma-sep)" value="PseudoTV" />
    <button type="submit">Add Channel</button>
    <button type="button" onclick="rebuildAll()">Rebuild All</button>
  </form>
  <table>
    <thead><tr><th>#</th><th>Name</th><th>Source</th><th>Groups</th><th>Now Playing</th><th>Actions</th></tr></thead>
    <tbody id="chBody"></tbody>
  </table>
<script>
async function load() {
  const [st, chs] = await Promise.all([
    fetch('/api/status').then(r => r.json()),
    fetch('/api/channels').then(r => r.json())
  ]);
  const kb = (st.memory.total_payload_bytes / 1024).toFixed(1);
  document.getElementById('stats').innerHTML =
    `<div class="card"><b>Channels:</b> ${st.memory.channels}</div>` +
    `<div class="card"><b>RAM Payload:</b> ${kb} KB</div>` +
    `<div class="card"><b>Interned Strings:</b> ${st.memory.strings_count}</div>` +
    `<div class="card"><b>Version:</b> ${st.version}</div>`;
  const tbody = document.getElementById('chBody');
  tbody.innerHTML = '';
  for (const c of chs.channels) {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${c.number}</td><td>${c.name}</td><td>${c.source_type}</td>` +
      `<td>${(c.groups||[]).join(', ')}</td><td>${c.now_playing || '-'}</td>` +
      `<td class="row-actions"><button class="danger" onclick="delCh('${c.id}')">Delete</button></td>`;
    tbody.appendChild(tr);
  }
}
document.getElementById('addForm').onsubmit = async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const num = parseFloat(fd.get('number'));
  const body = {
    id: 'ptv_' + String(num).replace('.', '_'),
    number: num,
    name: fd.get('name'),
    source_type: fd.get('source_type'),
    source_paths: fd.get('source_path') ? [fd.get('source_path')] : [],
    groups: fd.get('groups').split(',').map(s => s.trim()).filter(Boolean)
  };
  await fetch('/api/channels', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
  e.target.reset();
  load();
};
async function delCh(id) {
  await fetch('/api/channels/' + encodeURIComponent(id), { method: 'DELETE' });
  load();
}
async function rebuildAll() {
  await fetch('/api/rebuild', { method: 'POST' });
  load();
}
load();
</script>
</body>
</html>
"""


class _ThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class MemProxyServer:
    """In-memory HTTP server proxying M3U, XMLTV, Genres, Playback, and Manager API."""

    def __init__(
        self,
        store: MemStore,
        host: str = DEFAULT_PROXY_BIND,
        port: int = DEFAULT_PROXY_PORT,
        on_rebuild: Callable[[str | None], Any] | None = None,
        on_flush: Callable[[], Any] | None = None,
    ) -> None:
        self.store = store
        self.host = host
        self.port = port
        self.on_rebuild = on_rebuild
        self.on_flush = on_flush
        self.started_at = time.time()
        self._server: _ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def actual_port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self.port

    def base_url(self, host_override: str = "127.0.0.1") -> str:
        return f"http://{host_override}:{self.actual_port}"

    def start(self) -> int:
        if self._server is not None:
            return self.actual_port

        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                # Suppress noisy stdout logging; route debug to Kodi log if needed
                pass

            def _send_bytes(
                self,
                status: int,
                content_type: str,
                body: bytes,
                etag: str | None = None,
                is_gzip: bool = False,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache")
                if etag:
                    self.send_header("ETag", etag)
                if is_gzip:
                    self.send_header("Content-Encoding", "gzip")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _send_json(self, status: int, data: Any) -> None:
                body = json.dumps(data, separators=(",", ":")).encode("utf-8")
                self._send_bytes(status, "application/json; charset=utf-8", body)

            def _serve_gz_or_raw(self, content_type: str, gz_bytes: bytes, etag: str) -> None:
                inm = self.headers.get("If-None-Match", "")
                if inm and inm == etag:
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    self.send_header("ETag", etag)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                accept_enc = self.headers.get("Accept-Encoding", "")
                if "gzip" in accept_enc.lower():
                    self._send_bytes(HTTPStatus.OK, content_type, gz_bytes, etag=etag, is_gzip=True)
                else:
                    raw = gzip.decompress(gz_bytes)
                    self._send_bytes(HTTPStatus.OK, content_type, raw, etag=etag, is_gzip=False)

            def _read_json_body(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length <= 0:
                    return {}
                raw = self.rfile.read(length)
                return json.loads(raw.decode("utf-8"))

            def do_HEAD(self) -> None:
                self.do_GET()

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"
                qs = parse_qs(parsed.query)
                host_hdr = self.headers.get("Host") or f"127.0.0.1:{proxy.actual_port}"
                base_url = f"http://{host_hdr}"

                if path in ("/", "/manager"):
                    self._send_bytes(
                        HTTPStatus.OK,
                        "text/html; charset=utf-8",
                        _WEB_MANAGER_HTML.encode("utf-8"),
                    )
                    return

                if path == "/m3u":
                    group = qs.get("group", [None])[0]
                    gz, etag = proxy.store.get_m3u(base_url=base_url, group_filter=group)
                    self._serve_gz_or_raw("audio/x-mpegurl; charset=utf-8", gz, etag)
                    return

                if path == "/xmltv":
                    gz, etag = proxy.store.get_xmltv(base_url=base_url)
                    self._serve_gz_or_raw("application/xml; charset=utf-8", gz, etag)
                    return

                if path == "/genres":
                    gz, etag = proxy.store.get_genres()
                    self._serve_gz_or_raw("application/xml; charset=utf-8", gz, etag)
                    return

                if path.startswith("/now/"):
                    cid = unquote(path[len("/now/") :])
                    now_prog = proxy.store.get_now_playing(cid)
                    if not now_prog:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    self._send_json(HTTPStatus.OK, now_prog)
                    return

                if path == "/api/status":
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "version": ADDON_VERSION,
                            "uptime_sec": int(time.time() - proxy.started_at),
                            "store_version": proxy.store.version,
                            "memory": proxy.store.memory_stats(),
                        },
                    )
                    return

                if path == "/api/channels":
                    chans = []
                    for c in proxy.store.list_channels():
                        d = c.to_dict()
                        np = proxy.store.get_now_playing(c.id)
                        d["now_playing"] = np["title"] if np else ""
                        chans.append(d)
                    self._send_json(HTTPStatus.OK, {"channels": chans})
                    return

                if path == "/api/export":
                    chans = [c.to_dict() for c in proxy.store.list_channels()]
                    self._send_json(HTTPStatus.OK, {"version": ADDON_VERSION, "channels": chans})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown_route", "path": path})

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"
                try:
                    if path == "/api/channels":
                        data = self._read_json_body()
                        cfg = ChannelConfig.from_dict(data)
                        proxy.store.upsert_channel(cfg)
                        if proxy.on_rebuild:
                            proxy.on_rebuild(cfg.id)
                        if proxy.on_flush:
                            proxy.on_flush()
                        self._send_json(HTTPStatus.OK, {"ok": True, "id": cfg.id})
                        return

                    if path == "/api/rebuild":
                        data = self._read_json_body()
                        cid = data.get("channel_id")
                        if proxy.on_rebuild:
                            proxy.on_rebuild(cid)
                        if proxy.on_flush:
                            proxy.on_flush()
                        self._send_json(HTTPStatus.OK, {"ok": True})
                        return

                    if path == "/api/import":
                        data = self._read_json_body()
                        count = 0
                        for item in data.get("channels", []):
                            cfg = ChannelConfig.from_dict(item)
                            proxy.store.upsert_channel(cfg)
                            count += 1
                        if proxy.on_flush:
                            proxy.on_flush()
                        self._send_json(HTTPStatus.OK, {"ok": True, "imported": count})
                        return

                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown_route"})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

            def do_DELETE(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"
                if path.startswith("/api/channels/"):
                    cid = unquote(path[len("/api/channels/") :])
                    removed = proxy.store.remove_channel(cid)
                    if removed and proxy.on_flush:
                        proxy.on_flush()
                    self._send_json(HTTPStatus.OK, {"ok": removed})
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "unknown_route"})

        self._server = _ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="ptvl-mem-proxy",
            daemon=True,
        )
        self._thread.start()
        log(f"MEM HTTP Proxy listening on {self.host}:{self.actual_port}")
        return self.actual_port

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
            self._thread = None
            log("MEM HTTP Proxy stopped")
