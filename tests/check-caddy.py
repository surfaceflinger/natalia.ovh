#!/usr/bin/env -S nix shell --impure --expr '(import <nixpkgs> {}).caddy' -c python3
"""End-to-end tests for Caddy's Accept-header negotiation and response headers.

Starts the real Caddy server against a tiny local mock origin on loopback, sends real
HTTP requests, and checks which upstream path each request reached and which headers
came back. Run with `python3 tests/check-caddy.py --help`.
"""

import argparse
import http.server
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

MARKDOWN_TYPE = "text/markdown; charset=utf-8"
LINK_TO_LLMS = '</llms.txt>; rel="alternate"; type="text/plain"'


class ReadableTestResult(unittest.TextTestResult):
    def getDescription(self, test):
        if test.shortDescription():
            return test.shortDescription()
        return test._testMethodName.replace("_", " ")


class OriginHandler(http.server.BaseHTTPRequestHandler):
    """Stand-in for GitHub Pages: replies with the exact path Caddy sent upstream."""

    def do_GET(self):
        if self.path == "/redirect-test":
            self.send_response(301)
            self.send_header("Location", "https://natalia.ovh/contact/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = self.path.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        # Mimic a real upstream (like GitHub Pages) that sets Vary for compression, so
        # tests verify Caddy adds Vary: Accept alongside it rather than overwriting it.
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def free_loopback_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def vary_tokens(headers):
    """Collect all Vary values, whether comma-joined in one header or sent as several."""
    tokens = set()
    for value in headers.get_all("Vary", []):
        tokens.update(part.strip() for part in value.split(",") if part.strip())
    return tokens


class RunningProxy:
    """Starts and stops Caddy plus a mock GitHub Pages origin for the duration of the tests.

    The Caddyfile reads three environment variables:
    - SITE_ADDRESS: the local address Caddy listens on (here a random free loopback port)
    - GH_PAGES_UPSTREAM: the origin Caddy proxies to (here our mock origin)
    - GH_PAGES_HOST: the Host header sent upstream to GitHub Pages
    """

    def __init__(self, caddyfile_source):
        self.origin_port = free_loopback_port()
        self.proxy_port = free_loopback_port()
        self.site_address = f"http://127.0.0.1:{self.proxy_port}"
        self.origin_address = f"http://127.0.0.1:{self.origin_port}"
        self.caddyfile_source = caddyfile_source
        self.origin_server = None
        self.process = None
        self.temp_dir = None
        self.log_file = None

    def __enter__(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="check-caddy-")
        work = Path(self.temp_dir.name)
        config_path = work / "Caddyfile"
        config_path.write_text(
            "{\n"
            "\tadmin off\n"
            "\tdefault_bind 127.0.0.1\n"
            "\tpersist_config off\n"
            "}\n\n"
            f"import {self.caddyfile_source}\n",
            encoding="utf-8",
        )

        self.origin_server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", self.origin_port), OriginHandler
        )
        threading.Thread(target=self.origin_server.serve_forever, daemon=True).start()

        self.log_file = open(work / "caddy.log", "w+", encoding="utf-8")
        env = {
            **os.environ,
            "HOME": str(work),
            "XDG_DATA_HOME": str(work / "data"),
            "XDG_CONFIG_HOME": str(work / "config"),
            "SITE_ADDRESS": self.site_address,
            "GH_PAGES_UPSTREAM": self.origin_address,
            "GH_PAGES_HOST": "127.0.0.1",
        }
        caddy_bin = shutil.which("caddy") or "caddy"
        self.process = subprocess.Popen(
            [caddy_bin, "run", "--config", str(config_path)],
            cwd=work,
            env=env,
            stdout=self.log_file,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"Caddy exited early:\n{self.logs()}")
            try:
                with self.opener().open(self.site_address + "/", timeout=1):
                    return self
            except (urllib.error.URLError, OSError):
                time.sleep(0.1)
        raise RuntimeError(f"Caddy did not become ready:\n{self.logs()}")

    def __exit__(self, *_exc):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        if self.origin_server is not None:
            self.origin_server.shutdown()
            self.origin_server.server_close()
        if self.log_file is not None:
            self.log_file.close()
        if self.temp_dir is not None:
            self.temp_dir.cleanup()

    def opener(self):
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirectHandler()
        )

    def logs(self):
        if self.log_file is None:
            return ""
        self.log_file.flush()
        return Path(self.log_file.name).read_text(encoding="utf-8")

    def fetch(self, path, accept):
        request = urllib.request.Request(
            self.site_address + path, headers={"Accept": accept}
        )
        try:
            response = self.opener().open(request, timeout=5)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            body = response.read().decode("utf-8")
            return response.status, response.headers, body


class CaddyNegotiationTests(unittest.TestCase):
    """Each test checks real HTTP requests against the running Caddy configuration."""

    proxy = None

    def assert_negotiation(
        self,
        path,
        accept,
        upstream_path,
        content_type=None,
        vary=(),
        link=False,
    ):
        """Assert the upstream received `upstream_path` and the expected headers came back.

        The mock origin echoes the request target as plain text, so comparing the response
        body with `upstream_path` directly proves what Caddy rewrote (or did not rewrite).
        """
        status, headers, body = self.proxy.fetch(path, accept)
        context = f"GET {path} with Accept: {accept!r}"
        self.assertEqual(status, 200, f"{context} failed with HTTP {status}: {body}")
        self.assertEqual(body, upstream_path, context)
        if content_type is not None:
            self.assertEqual(headers.get("Content-Type"), content_type, context)
        missing_vary = set(vary) - vary_tokens(headers)
        self.assertEqual(missing_vary, set(), f"{context} is missing Vary entries")
        if link:
            self.assertEqual(headers.get("Link"), LINK_TO_LLMS, context)

    def test_explicit_markdown_requests(self):
        """Clients that prefer text/markdown receive the Markdown mirrors."""
        self.assert_negotiation(
            path="/",
            accept="text/markdown, text/html",
            upstream_path="/index.md",
            content_type=MARKDOWN_TYPE,
            vary={"Accept", "Accept-Encoding"},
            link=True,
        )
        self.assert_negotiation(
            path="/contact",
            accept="Text/Markdown;Q=0.9, text/html;q=0.8",
            upstream_path="/contact.md",
        )
        self.assert_negotiation(
            path="/blog/",
            accept="text/markdown",
            upstream_path="/blog.md",
            vary={"Accept", "Accept-Encoding"},
            link=True,
        )
        self.assert_negotiation(
            path="/blog/post/",
            accept="text/markdown",
            upstream_path="/blog/post.md",
        )

    def test_html_when_markdown_unwanted(self):
        """Clients that forbid Markdown or prefer HTML receive HTML, still with Vary."""
        self.assert_negotiation(
            path="/blog/",
            accept="text/markdown;q=0",
            upstream_path="/blog/",
            vary={"Accept", "Accept-Encoding"},
            link=True,
        )
        self.assert_negotiation(
            path="/blog/post/",
            accept="text/markdown;q=0.7, text/html",
            upstream_path="/blog/post/",
        )
        self.assert_negotiation(
            path="/",
            accept="text/markdown;q=0.2, */*;q=1",
            upstream_path="/",
        )
        self.assert_negotiation(
            path="/",
            accept="text/markdown;q=0.5, text/*;q=0.9, */*;q=0",
            upstream_path="/",
        )

    def test_specific_types_beat_wildcards(self):
        """Specific media ranges override wildcard weights when HTML has lower weight."""
        self.assert_negotiation(
            path="/",
            accept="text/markdown;q=0.5, text/html;q=0.1, */*;q=1",
            upstream_path="/index.md",
            content_type=MARKDOWN_TYPE,
        )
        self.assert_negotiation(
            path="/",
            accept="text/markdown;q=0.5, text/*;q=0.1, */*;q=1",
            upstream_path="/index.md",
            content_type=MARKDOWN_TYPE,
        )

    def test_malformed_weights_fall_back_to_html(self):
        """Invalid or empty q parameter values never produce Markdown or crash."""
        self.assert_negotiation(
            path="/", accept="text/markdown;q=abc", upstream_path="/"
        )
        self.assert_negotiation(
            path="/", accept="text/markdown;q=1, text/html;q=", upstream_path="/"
        )

    def test_quoted_parameters_do_not_confuse_parser(self):
        """Commas inside quoted header parameters never split media types."""
        self.assert_negotiation(
            path="/",
            accept='text/html;foo="a,text/markdown,b"',
            upstream_path="/",
        )
        self.assert_negotiation(
            path="/",
            accept='text/html;note="a\\",text/markdown,hi\\""',
            upstream_path="/",
        )

    def test_direct_markdown_url(self):
        """Direct .md URLs keep their Markdown Content-Type and are not rewritten."""
        self.assert_negotiation(
            path="/blog/post.md",
            accept="text/html",
            upstream_path="/blog/post.md",
            content_type=MARKDOWN_TYPE,
        )

    def test_slugs_with_reserved_characters(self):
        """Slugs with reserved characters such as # are not forced into flat .md rewrites."""
        self.assert_negotiation(
            path="/blog/C%23-notes/",
            accept="text/markdown",
            upstream_path="/blog/C%23-notes/",
        )

    def test_static_assets_never_negotiate(self):
        """Non-page paths like CSS, JS, images, and feeds never rewrite to .md."""
        self.assert_negotiation(
            path="/assets/css/main.css",
            accept="text/markdown",
            upstream_path="/assets/css/main.css",
        )

    def test_security_and_redirect_headers(self):
        """Responses include nosniff and strip upstream origin host from Location redirects."""
        status, headers, _body = self.proxy.fetch("/", "text/html")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")

        status, headers, _body = self.proxy.fetch("/redirect-test", "text/html")
        self.assertEqual(status, 301)
        self.assertEqual(headers.get("Location"), "/contact/")


def main():
    parser = argparse.ArgumentParser(description="Test Caddy Markdown negotiation.")
    parser.add_argument("caddyfile", type=Path, help="Path to the site's Caddyfile")
    args = parser.parse_args()
    CaddyNegotiationTests.proxy = RunningProxy(args.caddyfile.resolve())
    with CaddyNegotiationTests.proxy:
        runner = unittest.TextTestRunner(
            verbosity=2,
            resultclass=ReadableTestResult,
        )
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(CaddyNegotiationTests)
        result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
