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

        # What this checks: `Accept: text/markdown, text/html` (equal weights) on `/`
        # rewrites to `/index.md` with Markdown Content-Type, Vary, and Link headers.
        # Why it matters: AI agents and Markdown-first clients ask for Markdown and expect
        # plain Markdown back, plus a Link header pointing to /llms.txt.
        # What it prevents: serving HTML to a Markdown-preferring client, wrong Content-Type
        # triggering download or HTML rendering, or missing Vary causing cache mix-ups.
        self.assert_negotiation(
            path="/",
            accept="text/markdown, text/html",
            upstream_path="/index.md",
            content_type=MARKDOWN_TYPE,
            vary={"Accept", "Accept-Encoding"},
            link=True,
        )

        # What this checks: mixed-case media type and uppercase `Q=0.9` without trailing
        # slash on `/contact` still negotiate to `/contact.md`.
        # Why it matters: HTTP media types and parameter names are case-insensitive and
        # browsers/clients vary in formatting.
        # What it prevents: a case-sensitive parser missing `Text/Markdown` or `Q=`.
        self.assert_negotiation(
            path="/contact",
            accept="Text/Markdown;Q=0.9, text/html;q=0.8",
            upstream_path="/contact.md",
        )

        # What this checks: `/blog/` negotiates to `/blog.md` and carries the
        # `Link: </llms.txt>` discovery header.
        # Why it matters: /blog.md is Hugo's custom blog index format, and readers need
        # to find the full llms.txt index.
        # What it prevents: mapping /blog/ to a nonexistent `/blog/index.md` or losing
        # the Link header on the blog section.
        self.assert_negotiation(
            path="/blog/",
            accept="text/markdown",
            upstream_path="/blog.md",
            vary={"Accept", "Accept-Encoding"},
            link=True,
        )

        # What this checks: a post URL `/blog/post/` with `Accept: text/markdown` rewrites
        # to flat `/blog/post.md` (not `/blog/post/index.md`).
        # Why it matters: Hugo's Markdown output uses ugly URLs (`post.md` next to
        # `post/index.html`), not `post/index.md`.
        # What it prevents: a rewrite rule assuming trailing `/index.md` for posts.
        self.assert_negotiation(
            path="/blog/post/",
            accept="text/markdown",
            upstream_path="/blog/post.md",
        )

    def test_html_when_markdown_unwanted(self):
        """Clients that forbid Markdown or prefer HTML receive HTML, still with Vary."""

        # What this checks: `text/markdown;q=0` explicitly refuses Markdown and serves
        # `/blog/` HTML while keeping Vary: Accept and Accept-Encoding.
        # Why it matters: `q=0` means "not acceptable" in HTTP; serving Markdown anyway
        # violates the client's stated preferences, and Vary is still required on HTML.
        # What it prevents: ignoring `q=0` or omitting Vary: Accept on HTML responses so
        # shared caches serve cached Markdown to browsers (or HTML to agents).
        self.assert_negotiation(
            path="/blog/",
            accept="text/markdown;q=0",
            upstream_path="/blog/",
            vary={"Accept", "Accept-Encoding"},
            link=True,
        )

        # What this checks: Markdown q=0.7 loses to HTML at its default q=1.
        # Why it matters: default q weight is 1 when omitted; HTML is preferred whenever
        # its weight is higher than Markdown's.
        # What it prevents: treating the mere presence of `text/markdown` as an override
        # even when the client gave it a lower weight.
        self.assert_negotiation(
            path="/blog/post/",
            accept="text/markdown;q=0.7, text/html",
            upstream_path="/blog/post/",
        )

        # What this checks: `*/*;q=1` (accept anything at full weight) beats Markdown at
        # q=0.2 and serves HTML.
        # Why it matters: `*/*` includes HTML, and HTML's effective weight through the
        # wildcard is 1, which outranks Markdown's explicit 0.2.
        # What it prevents: treating `*/*` as weight 0 (or ignoring it) and serving
        # Markdown to generic clients that actually prefer higher-weight formats.
        self.assert_negotiation(
            path="/",
            accept="text/markdown;q=0.2, */*;q=1",
            upstream_path="/",
        )

        # What this checks: `text/*;q=0.9` gives HTML weight 0.9 (overriding `*/*;q=0`),
        # so HTML beats Markdown at q=0.5.
        # Why it matters: `text/*` covers `text/html` and is more specific than `*/*`.
        # What it prevents: looking only at `*/*` and wrongly concluding HTML is forbidden.
        self.assert_negotiation(
            path="/",
            accept="text/markdown;q=0.5, text/*;q=0.9, */*;q=0",
            upstream_path="/",
        )

    def test_specific_types_beat_wildcards(self):
        """Specific media ranges override wildcard weights when HTML has lower weight."""

        # What this checks: `text/html;q=0.1` gives HTML weight 0.1 even though `*/*;q=1`
        # exists, so Markdown at q=0.5 wins and is served.
        # Why it matters: this is the classic browser pattern with tuned weights
        # (`text/html` explicitly weighted low while `*/*` stays high).
        # What it prevents: a naive parser using `*/*;q=1` for HTML's weight and wrongly
        # serving HTML to a client that explicitly de-prioritized text/html.
        self.assert_negotiation(
            path="/",
            accept="text/markdown;q=0.5, text/html;q=0.1, */*;q=1",
            upstream_path="/index.md",
            content_type=MARKDOWN_TYPE,
        )

        # What this checks: `text/*;q=0.1` also overrides `*/*;q=1` for HTML because
        # `text/*` is more specific than `*/*`, letting Markdown q=0.5 win.
        # Why it matters: RFC 9110 content negotiation ranks by specificity first when
        # determining a media type's precedence weight.
        # What it prevents: treating `*/*` as more authoritative than `text/*`.
        self.assert_negotiation(
            path="/",
            accept="text/markdown;q=0.5, text/*;q=0.1, */*;q=1",
            upstream_path="/index.md",
            content_type=MARKDOWN_TYPE,
        )

    def test_malformed_weights_fall_back_to_html(self):
        """Invalid or empty q parameter values never produce Markdown or crash."""

        # What this checks: `text/markdown;q=abc` (non-numeric weight) is not treated as
        # a valid Markdown request; HTML is served instead.
        # Why it matters: HTTP clients sometimes send malformed Accept headers; negotiation
        # must fail safe to HTML rather than erroring or serving the wrong format.
        # What it prevents: `double()` conversion crashes or treating invalid q as 1.0.
        self.assert_negotiation(
            path="/", accept="text/markdown;q=abc", upstream_path="/"
        )

        # What this checks: `text/html;q=` (empty weight value) makes the header invalid
        # so the site falls back to HTML rather than trusting `text/markdown;q=1`.
        # Why it matters: if HTML's weight cannot be parsed reliably, guessing could
        # return Markdown to a browser that actually wants HTML.
        # What it prevents: partial parsing that ignores a broken HTML weight and returns
        # Markdown just because `text/markdown;q=1` looked valid on its own.
        self.assert_negotiation(
            path="/", accept="text/markdown;q=1, text/html;q=", upstream_path="/"
        )

    def test_quoted_parameters_do_not_confuse_parser(self):
        """Commas inside quoted header parameters never split media types."""

        # What this checks: `text/html;foo="a,text/markdown,b"` contains the literal text
        # `text/markdown` inside a quoted parameter, not as a separate media range.
        # Why it matters: naive string splitting on commas would see a fake
        # `text/markdown` entry and serve Markdown to an HTML-only client.
        # What it prevents: substring/split-based Accept sniffing.
        self.assert_negotiation(
            path="/",
            accept='text/html;foo="a,text/markdown,b"',
            upstream_path="/",
        )

        # What this checks: escaped quotes `\"` inside a quoted parameter value keep the
        # string quoted so the comma after it is not treated as a media separator.
        # Why it matters: quoted-string escaping in HTTP headers makes `"` appear as `\"`;
        # a naive quote toggle stops at the first `"` and misparses the rest.
        # What it prevents: broken state machines that mishandle `\"` inside quotes.
        self.assert_negotiation(
            path="/",
            accept='text/html;note="a\\",text/markdown,hi\\""',
            upstream_path="/",
        )

    def test_direct_markdown_url(self):
        """Direct .md URLs keep their Markdown Content-Type and are not rewritten."""

        # What this checks: requesting `/blog/post.md` directly with `Accept: text/html`
        # (like a browser opening a `.md` link from a page) serves `/blog/post.md` with
        # `Content-Type: text/markdown; charset=utf-8`.
        # Why it matters: `.md` links on pages must display or download as Markdown, not
        # be double-rewritten to `.md.md` or served as HTML just because the browser asked.
        # What it prevents: rewriting already-Markdown paths, or missing text/markdown MIME type.
        self.assert_negotiation(
            path="/blog/post.md",
            accept="text/html",
            upstream_path="/blog/post.md",
            content_type=MARKDOWN_TYPE,
        )

    def test_slugs_with_reserved_characters(self):
        """Slugs with reserved characters such as # are not forced into flat .md rewrites."""

        # What this checks: `/blog/C%23-notes/` (URL-encoded `#`) is NOT rewritten to a
        # `.md` file and reaches the origin as `/blog/C%23-notes/`.
        # Why it matters: the page matcher excludes `.`, `?`, and `#` in slug segments so
        # only simple flat slugs map to `<slug>.md`.
        # What it prevents: rewriting a slug with an excluded character into an invalid
        # upstream URL or turning part of a slug into a fragment/query.
        self.assert_negotiation(
            path="/blog/C%23-notes/",
            accept="text/markdown",
            upstream_path="/blog/C%23-notes/",
        )

    def test_static_assets_never_negotiate(self):
        """Non-page paths like CSS, JS, images, and feeds never rewrite to .md."""

        # What this checks: `/assets/css/main.css` with `Accept: text/markdown` is passed
        # straight to the origin as `/assets/css/main.css`.
        # Why it matters: browsers send varied Accept headers (and `*/*`) for CSS, fonts,
        # scripts, and images; rewriting `/assets/...` to `.md` would break site styling
        # and scripts for Markdown-preferring clients.
        # What it prevents: overly broad page matching catching asset or feed paths.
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
