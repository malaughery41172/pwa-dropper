"""
PWA Dropper — Local launcher
Double-click to run. Opens PWA Dropper in your browser with GitHub auth handled automatically.
Requires: Python 3.8+, gh CLI (GitHub CLI) authenticated.
"""
import http.server
import json
import os
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
import socket

PORT = 0  # auto-pick a free port
APP_DIR = os.path.dirname(os.path.abspath(__file__))
GH_CLIENT_ID = "178c6fc778ccc68e1d6a"  # GitHub CLI public OAuth client


def find_gh():
    """Find gh CLI on PATH or common install locations."""
    for p in [
        "gh",
        r"C:\Program Files\GitHub CLI\gh.exe",
        r"C:\Program Files (x86)\GitHub CLI\gh.exe",
        os.path.expanduser("~/scoop/shims/gh.exe"),
    ]:
        try:
            r = subprocess.run([p, "--version"], capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                return p
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return None


def get_gh_token(gh_path):
    """Get token from gh CLI if authenticated."""
    try:
        r = subprocess.run([gh_path, "auth", "token"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return None


def github_api(path, token, method="GET", data=None):
    """Simple GitHub API call."""
    url = f"https://api.github.com{path}" if path.startswith("/") else path
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Authorization", f"token {token}")
    req.add_header("Accept", "application/json")
    if body:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


class ProxyHandler(http.server.SimpleHTTPRequestHandler):
    """Serves static files + proxies GitHub device flow (bypasses CORS)."""

    gh_token = None
    gh_path = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=APP_DIR, **kwargs)

    def do_POST(self):
        if self.path == "/api/device-code":
            self._proxy_device_code()
        elif self.path == "/api/device-poll":
            self._proxy_device_poll()
        elif self.path == "/api/set-token":
            self._handle_set_token()
        else:
            self.send_error(404)

    def do_GET(self):
        if self.path == "/api/token":
            self._handle_get_token()
        elif self.path == "/api/status":
            self._handle_status()
        else:
            super().do_GET()

    def _send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length)) if length > 0 else {}

    def _proxy_device_code(self):
        """Start GitHub device flow — proxied to avoid CORS."""
        try:
            data = urllib.parse.urlencode({
                "client_id": GH_CLIENT_ID,
                "scope": "repo"
            }).encode()
            req = urllib.request.Request(
                "https://github.com/login/device/code",
                data=data, method="POST"
            )
            req.add_header("Accept", "application/json")
            with urllib.request.urlopen(req) as resp:
                result = json.loads(resp.read())
            self._send_json(result)
        except Exception as e:
            self._send_json({"error": str(e)}, 500)

    def _proxy_device_poll(self):
        """Poll for device flow token — proxied to avoid CORS."""
        try:
            body = self._read_body()
            data = urllib.parse.urlencode({
                "client_id": GH_CLIENT_ID,
                "device_code": body["device_code"],
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code"
            }).encode()
            req = urllib.request.Request(
                "https://github.com/login/oauth/access_token",
                data=data, method="POST"
            )
            req.add_header("Accept", "application/json")
            with urllib.request.urlopen(req) as resp:
                result = json.loads(resp.read())

            # If we got a token, save it
            if "access_token" in result:
                ProxyHandler.gh_token = result["access_token"]

            self._send_json(result)
        except Exception as e:
            self._send_json({"error": str(e)}, 500)

    def _handle_get_token(self):
        """Return current token (if any)."""
        if ProxyHandler.gh_token:
            self._send_json({"token": ProxyHandler.gh_token})
        else:
            self._send_json({"token": None})

    def _handle_set_token(self):
        """Accept a token from the UI."""
        body = self._read_body()
        if body.get("token"):
            ProxyHandler.gh_token = body["token"]
            self._send_json({"ok": True})
        else:
            self._send_json({"error": "No token"}, 400)

    def _handle_status(self):
        """Return server status and auth info."""
        info = {"server": True, "has_token": ProxyHandler.gh_token is not None}
        if ProxyHandler.gh_token:
            try:
                user = github_api("/user", ProxyHandler.gh_token)
                info["user"] = {"login": user["login"], "name": user.get("name"), "avatar_url": user.get("avatar_url")}
            except Exception:
                info["has_token"] = False
                ProxyHandler.gh_token = None
        self._send_json(info)

    def log_message(self, format, *args):
        pass  # Suppress request logs


def main():
    print("=" * 50)
    print("  PWA Dropper — Local Server")
    print("=" * 50)

    # Try to get token from gh CLI
    gh = find_gh()
    if gh:
        print(f"  Found gh CLI: {gh}")
        token = get_gh_token(gh)
        if token:
            ProxyHandler.gh_token = token
            try:
                user = github_api("/user", token)
                print(f"  Logged in as: {user['login']}")
            except Exception:
                print("  Token found but could not verify")
        else:
            print("  gh CLI not authenticated — use Login button in app")
    else:
        print("  gh CLI not found — use Login button in app")

    ProxyHandler.gh_path = gh

    # Start server on a free port
    server = http.server.HTTPServer(("127.0.0.1", PORT), ProxyHandler)
    actual_port = server.server_address[1]
    url = f"http://localhost:{actual_port}"

    print(f"\n  Server running at: {url}")
    print(f"  Press Ctrl+C to stop\n")

    # Open browser
    threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Shutting down...")
        server.shutdown()


if __name__ == "__main__":
    main()
