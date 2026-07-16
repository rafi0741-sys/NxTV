#!/usr/bin/env python3
"""
NXTV local server + IPTV proxy (Windows/Mac/Linux).

Why this exists:
    A browser tab enforces CORS, so many Xtream/M3U providers won't load
    when you open the app directly. This tiny server does two things:
      1. Serves index.html at http://localhost:8777/
      2. Proxies IPTV requests server-side (where CORS does not apply)

    The app's fetch() calls are transparently rerouted through /proxy by a
    small shim injected into the page, so the app code itself is unchanged.

Requirements:
    Python 3.8+ (standard library only — nothing to pip install).

Run:
    Double-click start-nxtv.bat  (Windows)
    or:  python nxtv_server.py
"""

import http.server
import socketserver
import urllib.request
import urllib.parse
import urllib.error
import os
import sys
import webbrowser
import threading

PORT = 8777

def _base_dir():
    # When frozen by PyInstaller, bundled data lives in sys._MEIPASS.
    # Otherwise use the folder of this script.
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))

HERE = _base_dir()
INDEX = os.path.join(HERE, "index.html")
_HLS_CACHE = None  # in-memory cache for hls.min.js fetched from CDN

# Shim injected before </head>: reroutes every cross-origin fetch through /proxy.
SHIM = """
<script>
window.__NXTV_DESKTOP = true;
(function(){
  var _fetch = window.fetch.bind(window);
  window.fetch = function(input, init){
    try{
      var url = (typeof input === 'string') ? input : (input && input.url);
      if(url && /^https?:\\/\\//i.test(url) && url.indexOf(location.origin) !== 0){
        var proxied = '/proxy?url=' + encodeURIComponent(url);
        if(typeof input === 'string') return _fetch(proxied, init);
        return _fetch(new Request(proxied, input), init);
      }
    }catch(e){}
    return _fetch(input, init);
  };
})();
</script>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # In a --noconsole build, sys.stderr is None; guard against it.
        try:
            if sys.stderr:
                sys.stderr.write("· " + (fmt % args) + "\n")
        except Exception:
            pass

    def _send(self, code, body, ctype="text/plain", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        if isinstance(body, str):
            body = body.encode("utf-8", "replace")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        # ---- Quit endpoint (lets the app shut the server down cleanly) ----
        if parsed.path == "/quit":
            self._send(200, "NXTV is shutting down. You can close this tab.")
            threading.Thread(target=lambda: (__import__("time").sleep(0.4), os._exit(0)), daemon=True).start()
            return

        # ---- Proxy endpoint ----
        if parsed.path == "/proxy":
            qs = urllib.parse.parse_qs(parsed.query)
            target = qs.get("url", [None])[0]
            if not target:
                self._send(400, "missing url")
                return
            self._proxy(target)
            return

        # ---- Serve the app ----
        if parsed.path in ("/", "/index.html"):
            self._serve_index()
            return

        # ---- Serve hls.min.js (fetch from CDN once, cache in memory) ----
        if parsed.path == "/hls.min.js":
            self._serve_hls()
            return

        # ---- Serve any sibling static file ----
        safe = os.path.normpath(parsed.path.lstrip("/"))
        fpath = os.path.join(HERE, safe)
        if os.path.isfile(fpath) and fpath.startswith(HERE):
            ctype = "application/javascript" if fpath.endswith(".js") else "application/octet-stream"
            with open(fpath, "rb") as f:
                self._send(200, f.read(), ctype)
            return

        self._send(404, "not found")

    def _serve_index(self):
        if not os.path.isfile(INDEX):
            self._send(500, "index.html not found next to this server file.")
            return
        with open(INDEX, "r", encoding="utf-8", errors="replace") as f:
            html = f.read()
        if "</head>" in html:
            html = html.replace("</head>", SHIM + "</head>", 1)
        else:
            html = SHIM + html
        self._send(200, html, "text/html; charset=utf-8")

    def _serve_hls(self):
        # 1. bundled copy next to the app?
        local = os.path.join(HERE, "hls.min.js")
        if os.path.isfile(local):
            with open(local, "rb") as f:
                self._send(200, f.read(), "application/javascript")
            return
        # 2. cached in memory from a previous fetch?
        global _HLS_CACHE
        if _HLS_CACHE is not None:
            self._send(200, _HLS_CACHE, "application/javascript")
            return
        # 3. fetch from CDN once, cache it
        try:
            req = urllib.request.Request(
                "https://cdnjs.cloudflare.com/ajax/libs/hls.js/1.5.13/hls.min.js",
                headers={"User-Agent": "Mozilla/5.0 (NXTV)"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                _HLS_CACHE = resp.read()
            self._send(200, _HLS_CACHE, "application/javascript")
        except Exception as e:
            self._send(502, "// could not load hls.js: %s" % e, "application/javascript")

    def _proxy(self, target):
        try:
            req = urllib.request.Request(target, headers={
                # Many Xtream panels 403 anything that isn't a known IPTV player UA.
                "User-Agent": "VLC/3.0.20 LibVLC/3.0.20",
                "Accept": "*/*",
                "Connection": "keep-alive",
            })
            # follow redirects (Xtream live streams often 301/302 to a real host)
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = resp.read()
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
                final_url = resp.geturl()  # after any redirects

            # If this is an HLS playlist, rewrite the URLs inside it so that
            # segment/sub-playlist requests also come back through /proxy.
            lowered = (ctype or "").lower()
            looks_like_m3u8 = (
                "mpegurl" in lowered
                or target.split("?")[0].endswith(".m3u8")
                or data[:7] == b"#EXTM3U"
            )
            if looks_like_m3u8:
                data = self._rewrite_m3u8(data, final_url)
                ctype = "application/vnd.apple.mpegurl"

            self._send(200, data, ctype)
        except urllib.error.HTTPError as e:
            self._send(e.code, "upstream error: %s" % e.reason)
        except Exception as e:
            self._send(502, "proxy failed: %s" % e)

    def _rewrite_m3u8(self, data, base_url):
        """Rewrite each URI line (and URI="" attributes) in an m3u8 to go
        through /proxy, resolving relative paths against base_url."""
        try:
            text = data.decode("utf-8", "replace")
        except Exception:
            return data
        out = []
        for line in text.splitlines():
            s = line.strip()
            if not s:
                out.append(line)
                continue
            if s.startswith("#"):
                # rewrite URI="..." inside tags like #EXT-X-KEY / #EXT-X-MEDIA
                if 'URI="' in s:
                    pre, rest = s.split('URI="', 1)
                    uri, post = rest.split('"', 1)
                    absu = urllib.parse.urljoin(base_url, uri)
                    line = pre + 'URI="/proxy?url=' + urllib.parse.quote(absu, safe="") + '"' + post
                out.append(line)
            else:
                # a media segment or sub-playlist URL line
                absu = urllib.parse.urljoin(base_url, s)
                out.append("/proxy?url=" + urllib.parse.quote(absu, safe=""))
        return ("\n".join(out)).encode("utf-8")


class ThreadingServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


def _say(msg):
    try:
        if sys.stdout:
            sys.stdout.write(msg + "\n")
            sys.stdout.flush()
    except Exception:
        pass


def main():
    global PORT
    # allow a custom port: NXTV.exe 9000
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        PORT = int(sys.argv[1])

    # find a free port automatically if the default is taken
    import socket as _socket
    def _free(p):
        s = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", p)); return True
        except OSError:
            return False
        finally:
            s.close()
    if not _free(PORT):
        for p in range(PORT + 1, PORT + 25):
            if _free(p):
                PORT = p
                break

    url = "http://localhost:%d/" % PORT
    _say("=" * 48)
    _say("  NXTV is starting…")
    _say("  Open:  " + url)
    _say("=" * 48)

    # open the browser shortly after the server binds
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    try:
        with ThreadingServer(("127.0.0.1", PORT), Handler) as httpd:
            httpd.serve_forever()
    except OSError as e:
        _say("Could not start on port %d (%s)." % (PORT, e))


if __name__ == "__main__":
    main()
