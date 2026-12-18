"""A per-crawl forward proxy that connects only to one pinned DDEV origin."""
import contextlib
import http.client
import os
import re
import select
import shutil
import socket
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


@contextlib.contextmanager
def only_origin(origin):
    url = urlsplit(origin)
    host = url.hostname
    port = url.port or (443 if url.scheme == "https" else 80)
    endpoint = f"{host}:{port}"
    addresses = {info[4][0] for info in socket.getaddrinfo(host, port)}
    if not addresses or any(not (a.startswith("127.") or a == "::1") for a in addresses):
        raise ValueError(f"Proxy requires a loopback origin: {host}")
    address = sorted(addresses)[0]
    requests = set()

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_CONNECT(self):
            if url.scheme != "https" or self.path.lower() != endpoint:
                self.send_error(403)
                return
            try:
                with socket.create_connection((address, port), timeout=20) as upstream:
                    requests.add(self.path.lower())
                    self.send_response(200)
                    self.end_headers()
                    peers = {self.connection: upstream, upstream: self.connection}
                    while True:
                        readable, _, _ = select.select(list(peers), [], [], 60)
                        if not readable:
                            return
                        for source in readable:
                            data = source.recv(65536)
                            if not data:
                                return
                            peers[source].sendall(data)
            except OSError:
                return

        def do_GET(self):
            dest = urlsplit(self.path)
            if url.scheme != "http" or dest.scheme != url.scheme or dest.netloc.lower() != url.netloc.lower():
                self.send_error(403)
                return
            connection = http.client.HTTPConnection(address, port, timeout=20)
            path = dest.path or "/"
            if dest.query:
                path += "?" + dest.query
            headers = {k: v for k, v in self.headers.items() if k.lower() not in {"connection", "proxy-connection"}}
            try:
                connection.request(self.command, path, headers=headers)
                remote = connection.getresponse()
                requests.add(self.path)
                self.send_response(remote.status)
                for k, v in remote.getheaders():
                    if k.lower() not in {"connection", "transfer-encoding"}:
                        self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    shutil.copyfileobj(remote, self.wfile)
            except OSError:
                return
            finally:
                connection.close()

        do_HEAD = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            thread.join()


def profile_runner(run, sf_home, home, port):
    """Set Screaming Frog's system proxy in a profile scoped to this crawl."""
    profile = home / sf_home.name
    profile.mkdir(parents=True, exist_ok=True)
    accepted = next(
        line for line in (sf_home / "spider.config").read_text().splitlines()
        if line.startswith("eula.accepted=")
    )
    (profile / "spider.config").write_text(f"{accepted}\nstorage.mode.db_migration=1\n")
    (profile / "proxy.config").write_text(
        f"proxy.enabled=true\nproxy.address=127.0.0.1\nproxy.port={port}\n"
    )
    for name in ("licence.txt", "lease.json", "machine-id.txt", "node", "chrome", "trusted_certs"):
        source = sf_home / name
        destination = profile / name
        if not source.exists() or destination.exists():
            continue
        if source.is_dir():
            destination.symlink_to(source, target_is_directory=True)
        else:
            shutil.copyfile(source, destination)
            destination.chmod(0o600)
    proxy = f"http://127.0.0.1:{port}"
    env = {**os.environ, "JAVA_TOOL_OPTIONS": f'-Duser.home="{home}"',
           "HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "http_proxy": proxy, "https_proxy": proxy,
           "NO_PROXY": "", "no_proxy": ""}
    return partial(run, env=env)


def used_proxy(log, port):
    return bool(re.search(rf"proxySettings: ProxySettings \[mEnabled=true, mHost=127\.0\.0\.1, mPort={port}\b", log))
