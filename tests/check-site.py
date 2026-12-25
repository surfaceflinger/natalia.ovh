#!/usr/bin/env -S nix shell --impure --expr '(import <nixpkgs> {}).python3.withPackages (p: [p.beautifulsoup4 p.markdown-it-py])' -c python3
"""Behavioral tests for the rendered website, its text exports, and its feeds.

Run with `python3 tests/check-site.py --help` to point this at any Hugo output folder.
Every test prints a plain-English description and fails with a readable diff.
"""

import argparse
import json
import re
import sys
import tomllib
import unittest
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar
from urllib.parse import unquote

try:
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt
except ImportError:
    BeautifulSoup = None
    MarkdownIt = None

PAGE_SCHEMA_TYPES = {
    "ProfilePage",
    "Blog",
    "ContactPage",
    "WebPage",
    "BlogPosting",
}

DONATION_COINS = ["monero", "bitcoin", "litecoin", "ethereum"]
FIXTURE_POST_URLS = [
    "/blog/custom/",
    "/blog/zazolc-test/",
    "/blog/older/",
    "/blog/c++/",
]


class ReadableTestResult(unittest.TextTestResult):
    def getDescription(self, test):
        if test.shortDescription():
            return test.shortDescription()
        return test._testMethodName.replace("_", " ")


def parse_html(text):
    return BeautifulSoup(text, "html.parser")


def render_markdown(text):
    markdown = MarkdownIt("commonmark").enable("table")
    return BeautifulSoup(
        markdown.render(text),
        "html.parser",
        preserve_whitespace_tags={"pre", "code"},
    )


def markdown_section(markdown_text, heading):
    marker = f"## {heading}\n"
    _, found, after = markdown_text.partition(marker)
    if not found:
        return None
    body, _, _ = after.partition("\n## ")
    return body.strip()


def page_schema_node(doc):
    scripts = doc.select('script[type="application/ld+json"]')
    if len(scripts) != 1 or not scripts[0].string:
        raise AssertionError(
            f"Expected 1 non-empty JSON-LD script, found {len(scripts)}"
        )
    graph = json.loads(scripts[0].string)["@graph"]
    pages = [node for node in graph if node.get("@type") in PAGE_SCHEMA_TYPES]
    if len(pages) != 1:
        raise AssertionError(f"Expected 1 page node in JSON-LD graph, found: {graph}")
    return pages[0]


def post_mirror_title_and_date(markdown_text):
    lines = markdown_text.splitlines()
    if len(lines) < 3:
        raise AssertionError(f"Post Markdown mirror is too short:\n{markdown_text}")
    return lines[0], lines[2]


def display_address(coin, address):
    if coin == "ethereum":
        return address
    return f"{address[:10]}...{address[-10:]}"


def load_toml_frontmatter(markdown_file):
    text = markdown_file.read_text(encoding="utf-8")
    _, found, rest = text.partition("+++\n")
    if not found:
        raise AssertionError(f"Expected +++ TOML front matter in {markdown_file}")
    header, closed, _ = rest.partition("\n+++")
    if not closed:
        raise AssertionError(f"Unclosed +++ TOML front matter in {markdown_file}")
    return tomllib.loads(header)


@dataclass(frozen=True)
class BuiltSite:
    label: str
    root: Path
    base_url: str
    post_urls: list
    tips: list
    expected_age: int

    @property
    def expected_page_types(self):
        return {
            "/": "ProfilePage",
            "/blog/": "Blog",
            "/contact/": "ContactPage",
            "/404.html": "WebPage",
            **{url: "BlogPosting" for url in self.post_urls},
        }

    def markdown_mirror_url(self, url_path):
        if url_path == "/":
            return "/index.md"
        return f"{url_path.rstrip('/')}.md"

    def html_file(self, url_path):
        relative = unquote(url_path.lstrip("/"))
        if url_path.endswith("/"):
            return self.root / relative / "index.html"
        return self.root / relative

    def html(self, url_path):
        file = self.html_file(url_path)
        if not file.is_file():
            raise AssertionError(f"Expected HTML page at {file}, but it does not exist")
        return parse_html(file.read_text(encoding="utf-8"))

    def read_url_file(self, url_path):
        file = self.root / unquote(url_path.lstrip("/"))
        if not file.is_file():
            raise AssertionError(f"Expected file at {file}, but it does not exist")
        return file.read_text(encoding="utf-8")


class AgeCalculationTests(unittest.TestCase):
    age_cases: ClassVar[list] = []

    def test_birthday_boundary(self):
        """The displayed age flips from 23 to 24 at 00:00:00 on May 1."""

        # What this checks: age.nix returns 23 at 2026-04-30 23:59:59 and 24 at
        # 2026-05-01 00:00:00 (each case's `actual` was computed by Nix's age.nix).
        # Why it matters: age is computed from Git's latest commit date (YYYYMMDDHHMMSS)
        # against nat's chosen privacy reference birthday of May 1, 2002.
        # What it prevents: off-by-one age errors (e.g. `<=` vs `<` on monthDay "0501",
        # or month/day swapped) around the exact midnight birthday boundary.
        for case in self.age_cases:
            with self.subTest(boundary=case["label"]):
                self.assertEqual(case["actual"], case["expected"], msg=case["label"])


class SiteContractTests(unittest.TestCase):
    """Rules every build of the site must satisfy, with or without blog posts."""

    sites: ClassVar[list] = []
    production: ClassVar[BuiltSite] = None
    fixture: ClassVar[BuiltSite] = None

    @property
    def page_samples(self):
        """Non-post pages from production plus post pages from the fixture build.

        Non-post pages use identical templates and URLs in both builds, so checking them
        once avoids duplicate work; posts only exist in the fixture build.
        """
        non_post_pages = ["/", "/blog/", "/contact/", "/404.html"]
        return [(self.production, path) for path in non_post_pages] + [
            (self.fixture, path) for path in self.fixture.post_urls
        ]

    def test_pages_canonical_and_schema(self):
        """Pages serve HTML with matching canonical and schema.org type."""
        for site, url_path in self.page_samples:
            with self.subTest(site=site.label, page=url_path):
                doc = site.html(url_path)
                node = page_schema_node(doc)
                canonical = doc.select_one('link[rel="canonical"]')
                schema_type = site.expected_page_types[url_path]
                expected_url = site.base_url + url_path

                # What this checks: the page has a <link rel="canonical"> pointing to
                # its own public URL, and its JSON-LD node describes that same URL.
                # Why it matters: search engines use canonical and structured-data URLs
                # to decide which address to index and show in results.
                # What it prevents: preview cards or search results linking to the wrong
                # domain, localhost preview URLs leaking to production, or mismatched IDs.
                self.assertIsNotNone(canonical, 'missing <link rel="canonical"> tag')
                self.assertEqual(canonical["href"], expected_url)
                self.assertEqual(node["url"], expected_url)

                # What this checks: structured data uses the right schema.org @type for
                # home, blog index, contact, 404, and posts.
                # Why it matters: each page kind has a specific meaning to crawlers.
                # What it prevents: a 404 or listing page being indexed as an article, or
                # a regular page losing its schema type during template refactors.
                self.assertEqual(node["@type"], schema_type)

    def test_social_preview_cards(self):
        """Pages use compact summary cards pointing at the generated site icon."""
        for site, url_path in self.page_samples:
            with self.subTest(site=site.label, page=url_path):
                doc = site.html(url_path)
                card = doc.select_one('meta[name="twitter:card"]')
                og = doc.select_one('meta[property="og:image"]')
                icon_path = "/assets/img/icon-512.png"

                # What this checks: every non-draft page uses twitter:card="summary" and
                # advertises og:image pointing at /assets/img/icon-512.png, and that file
                # exists inside the build output.
                # Why it matters: compact summary cards give clean link previews without
                # per-page banner generation, and a 404 og:image breaks embeds.
                # What it prevents: reverting to summary_large_image, pointing og:image
                # at a missing file, or dropping icon-512.png from the build.
                self.assertIsNotNone(card, "missing twitter:card meta tag")
                self.assertEqual(card["content"], "summary")
                self.assertIsNotNone(og, "missing og:image meta tag")
                self.assertEqual(og["content"], site.base_url + icon_path)
                image_file = site.root / icon_path.lstrip("/")
                self.assertTrue(image_file.is_file(), f"missing {image_file}")

    def test_markdown_mirror_links(self):
        """Non-404 pages advertise Markdown mirrors that exist and start with a title."""
        for site, url_path in self.page_samples:
            if url_path == "/404.html":
                continue
            with self.subTest(site=site.label, page=url_path):
                doc = site.html(url_path)
                mirror_url_path = site.markdown_mirror_url(url_path)
                link = doc.select_one('link[rel="alternate"][type="text/markdown"]')

                # What this checks: <link rel="alternate" type="text/markdown"> points
                # to the matching .md URL and that .md file exists starting with "# ".
                # Why it matters: LLMs and agents discover the clean Markdown version
                # of a page through this alternate link.
                # What it prevents: dead .md links after changing Caddy rewrite rules
                # or Hugo's ugly URLs / baseName settings.
                self.assertIsNotNone(link, "missing Markdown alternate link")
                self.assertEqual(link["href"], site.base_url + mirror_url_path)
                mirror = site.read_url_file(mirror_url_path)
                self.assertTrue(
                    mirror.startswith("# "),
                    msg=f"Mirror does not start with a heading: {mirror[:80]!r}",
                )

                # What this checks: a post's Markdown mirror prints the exact same
                # publication date as the HTML page's <time datetime="...">.
                # Why it matters: people reading the .md version should see when the
                # post was published, matching the web page.
                # What it prevents: losing the date line or formatting it differently
                # when page.markdown is refactored.
                if site is self.fixture:
                    _title_line, date_line = post_mirror_title_and_date(mirror)
                    self.assertEqual(date_line, doc.time["datetime"])

    def test_markdown_post_lists(self):
        """Empty blogs omit post lists; non-empty blogs show the same latest three on the home list."""
        for site in self.sites:
            with self.subTest(site=site.label):
                home_md = site.read_url_file("/index.md")
                blog_md = site.read_url_file("/blog.md")
                latest = markdown_section(home_md, "Latest posts")
                listing = markdown_section(blog_md, "Posts")

                # What this checks: an empty production blog omits both post-list sections.
                # Why it matters: the real blog is intentionally empty until nat writes a
                # post; an empty "Latest posts" heading would look broken on the homepage.
                # What it prevents: rendering an empty "Latest posts" or "Posts" section
                # when there are no posts to show.
                if site is self.production:
                    self.assertIsNone(latest)
                    self.assertIsNone(listing)
                    continue

                # What this checks: the homepage's "## Latest posts" list is literally the
                # first three lines of /blog/'s "## Posts" list.
                # Why it matters: both lists are generated from the same post collection
                # and should never disagree about dates, titles, or URLs.
                # What it prevents: homepage Markdown drifting from the blog Markdown
                # (for example sorting one by lastmod and the other by date).
                self.assertIsNotNone(latest)
                self.assertIsNotNone(listing)
                self.assertEqual(latest.splitlines(), listing.splitlines()[:3])

    def test_empty_blog_feed_is_empty(self):
        """The production feed contains no items while the blog is empty."""
        site = self.production
        items = ET.parse(site.root / "rss.xml").findall("./channel/item")

        # What this checks: rss.xml has zero <item> entries on the production build.
        # Why it matters: the real blog is intentionally empty, so the RSS feed must
        # also be empty until nat publishes a post.
        # What it prevents: feed items from non-blog pages or stale fixture content.
        self.assertEqual(items, [])

    def test_sitemap_membership(self):
        """sitemap.xml only lists URLs that exist as public HTML pages, never 404."""
        for site in self.sites:
            with self.subTest(site=site.label):
                sitemap_urls = {
                    loc.text
                    for loc in ET.parse(site.root / "sitemap.xml").iterfind(".//{*}loc")
                }
                allowed_urls = {
                    site.base_url + path
                    for path in site.expected_page_types
                    if path != "/404.html"
                }

                # What this checks: every <loc> in sitemap.xml is one of our real public
                # non-404 pages. (Subset, not equality, so `sitemap.disable = true` works.)
                # Why it matters: crawlers follow sitemap.xml to discover pages; a dead URL
                # there wastes crawl budget and triggers search-console errors.
                # What it prevents: unrendered link-only posts, drafts, or 404.html from
                # being submitted to search engines.
                self.assertLessEqual(sitemap_urls, allowed_urls)

    def test_age_replacement(self):
        """AGE_VALUE in the bio source is replaced by the numeric age in HTML and text."""
        for site in self.sites:
            with self.subTest(site=site.label):
                texts = [
                    site.html_file("/").read_text(encoding="utf-8"),
                    site.read_url_file("/index.md"),
                    site.read_url_file("/llms.txt"),
                ]

                # What this checks: all three public versions of the bio (index.html,
                # index.md, llms.txt) contain "<age>-year-old" instead of AGE_VALUE.
                # Why it matters: readers and LLM tools read different formats of the bio,
                # and seeing a literal "AGE_VALUE-year-old" placeholder looks broken.
                # What it prevents: one template forgetting to substitute age.txt or using
                # an off-by-one year after a change to nix/age.nix.
                for text in texts:
                    self.assertIn(f"{site.expected_age}-year-old", text)

    def test_contact_donation_rows(self):
        """Each donation coin renders once with correct copy data, payment URI, and label."""
        site = self.production
        contact = site.html("/contact/")
        rows = contact.select(".tips li")

        # What this checks: the page keeps the `#hearts-tips` anchor ID and lists
        # monero, bitcoin, litecoin, and ethereum in that order.
        # Why it matters: the repo rules and external references depend on the
        # #hearts-tips anchor, and tip order/identity is fixed.
        # What it prevents: accidentally dropping or renaming the anchor ID when
        # editing Markdown headings, or silently reordering donation methods.
        heading_ids = [h["id"] for h in contact.select("h2[id]")]
        self.assertIn(
            "hearts-tips",
            heading_ids,
            msg=f"Contact h2 anchor IDs were {heading_ids}",
        )
        self.assertEqual([tip["coin"] for tip in site.tips], DONATION_COINS)
        self.assertEqual(len(rows), len(site.tips))

        # What this checks: each <li> row displays the right coin name, exposes the
        # full address in data-copy for the JS button, and links to `coin:address`.
        # Why it matters: copy buttons copy `data-copy` and wallet apps open `href`;
        # the visible text is intentionally shortened and cannot be clicked raw.
        # What it prevents: copying a truncated `...` string, opening an invalid
        # payment URI scheme, or mismatching the coin label with the address below.
        for row, tip in zip(rows, site.tips, strict=True):
            coin, address = tip["coin"], tip["address"]
            self.assertEqual(row.select_one(".coin").text, coin)
            self.assertEqual(row.select_one(".addr-row")["data-copy"], address)
            self.assertEqual(row.a["href"], f"{coin}:{address}")

            # What this checks: the anchor text is the full address only for ENS
            # (natpilled.eth), otherwise `first10...last10`; full hex addresses live
            # in the hover tooltip `title`.
            # Why it matters: hex addresses are 40+ characters and wrap horribly,
            # whereas a readable ENS name should stay intact. Full values remain
            # reachable via tooltip, copy button, and plain-text outputs.
            # What it prevents: truncating the ENS name, hiding the full hex address
            # from every mouse-over/JS-less affordance, or showing a half-truncated
            # string that differs from what gets copied.
            self.assertEqual(row.a.get("title", row.a.text), address)
            self.assertEqual(row.a.text, display_address(coin, address))

    def test_full_donation_addresses_in_text(self):
        """contact.md and llms.txt contain the complete, untruncated addresses."""
        site = self.production
        texts = [
            site.read_url_file("/contact.md"),
            site.read_url_file("/llms.txt"),
        ]
        for tip in site.tips:
            entry = f"- {tip['coin']}: `{tip['address']}`"
            for text in texts:
                # What this checks: each coin has a `- coin: \`full_address\`` line
                # in both plain-text exports.
                # Why it matters: LLM agents and text-only tools reading contact.md
                # or llms.txt cannot run JS or hover for tooltips to find addresses.
                # What it prevents: truncating addresses in Markdown exports or
                # dropping a coin from llms.txt.
                self.assertIn(entry, text)

    def test_discovery_manifests_and_robots(self):
        """manifest.json, oembed.json, discord-embed.json, and robots.txt match contracts."""
        site = self.production

        manifest = json.loads(site.read_url_file("/manifest.json"))
        self.assertEqual(manifest["start_url"], "/")
        icon_srcs = [icon["src"] for icon in manifest["icons"]]
        self.assertEqual(
            icon_srcs, ["/assets/img/icon-192.png", "/assets/img/icon-512.png"]
        )
        for src in icon_srcs:
            self.assertTrue((site.root / src.lstrip("/")).is_file(), f"missing {src}")

        oembed = json.loads(site.read_url_file("/oembed.json"))
        self.assertEqual(oembed["version"], "1.0")
        self.assertEqual(oembed["type"], "link")
        self.assertEqual(oembed["author_url"], site.base_url + "/")

        discord_raw = site.read_url_file("/discord-embed.json")
        self.assertLess(len(discord_raw.encode("utf-8")), 3000)
        card = json.loads(discord_raw)["component"]
        self.assertEqual(card["type"], 17)
        buttons = [
            btn
            for comp in card["components"]
            if comp.get("type") == 1
            for btn in comp.get("components", [])
        ]
        self.assertEqual([b["label"] for b in buttons], ["Blog", "Contact", "RSS"])
        for btn in buttons:
            self.assertEqual(btn["type"], 2)
            self.assertEqual(btn["style"], 5)

        robots = site.read_url_file("/robots.txt")
        self.assertIn("Disallow: /syf/", robots)
        self.assertIn(f"Sitemap: {site.base_url}/sitemap.xml", robots)

    def test_head_ordering_and_accessibility(self):
        """Pages preserve dual charsets, favicon/theme-color order, skip link, and aria-current."""
        for site, url_path in self.page_samples:
            with self.subTest(site=site.label, page=url_path):
                doc = site.html(url_path)
                head_html = str(doc.head)

                self.assertIsNotNone(doc.select_one('meta[charset="utf-8"]'))
                self.assertIsNotNone(
                    doc.select_one(
                        'meta[http-equiv="Content-Type"][content="text/html; charset=utf-8"]'
                    )
                )
                self.assertLess(
                    head_html.index("/assets/img/icon-64.png"),
                    head_html.index("/assets/img/bow.svg"),
                )
                self.assertLess(
                    head_html.index('media="(prefers-color-scheme: light)"'),
                    head_html.index('content="#f2a3b9"'),
                )
                preloads = doc.select('link[rel="preload"][as="font"]')
                self.assertEqual(len(preloads), 2)
                for preload in preloads:
                    self.assertTrue(preload.has_attr("crossorigin"))

                self.assertIsNotNone(doc.select_one('a.skip[href="#main"]'))
                current_links = [
                    a["href"] for a in doc.select('nav a[aria-current="page"]')
                ]
                if url_path == "/404.html":
                    self.assertEqual(current_links, [])
                elif url_path.startswith("/blog/"):
                    self.assertEqual(current_links, ["/blog/"])
                else:
                    self.assertEqual(current_links, [url_path])

        contact = self.production.html("/contact/")
        for a in contact.select('main a[href^="https://"]'):
            self.assertEqual(a.get("rel"), ["noopener", "noreferrer", "external"])
            self.assertIn(a.get_text(), a.get("aria-label", ""))

    def test_css_legacy_browser_invariants(self):
        """Compiled main.css keeps Vita/PSP fallbacks, integer rgb(), and separate hover/focus."""
        css = self.production.read_url_file("/assets/css/main.css")

        self.assertIsNone(
            re.search(r"rgb\(\s*\d*\.\d+", css),
            "compiled CSS contains fractional rgb() channels",
        )
        self.assertIsNone(
            re.search(r":hover\s*,\s*[^\{]*:focus-visible", css),
            ":hover and :focus-visible must stay in separate rule blocks",
        )
        self.assertIn('background-image: url("../img/trim.png");', css)
        self.assertIn("background-repeat: repeat-x;", css)
        self.assertIn("display: -webkit-flex;\n  display: flex;", css)
        self.assertIn("-webkit-mask-image:", css)
        self.assertIn("-webkit-transform:", css)
        self.assertIn("max-width: 768px;\n  max-width: 48rem;", css)
        self.assertIn(
            "background-color: #211b1f;\n  background-color: var(--paper);", css
        )
        self.assertIn("font-display: fallback;", css)
        self.assertLess(
            css.index("petit-formal-script.woff2"),
            css.index('petit-formal-script.woff"'),
        )

    def test_site_js_is_es3_compatible(self):
        """site.js avoids ES5+/ES6+ syntax tokens so PSP NetFront can parse the whole file."""
        js = self.production.read_url_file("/assets/js/site.js")
        # Strip line/block comments and string literals before scanning syntax tokens.
        stripped = re.sub(
            r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
            " ",
            js,
            flags=re.DOTALL,
        )
        forbidden = [
            (
                r"\b(?:const|let|class|import|export|async|await|yield)\b",
                "ES6+ keyword",
            ),
            (r"=>", "arrow function"),
            (r"`", "template literal"),
            (r"\.\.\.", "spread/rest operator"),
            (r",\s*[\}\]]", "ES5 trailing comma"),
        ]
        for pattern, label in forbidden:
            self.assertIsNone(
                re.search(pattern, stripped),
                f"site.js contains forbidden {label}",
            )


class FixtureSiteTests(unittest.TestCase):
    """Regression tests driven by the synthetic multi-post site in tests/fixtures/."""

    fixture = None

    def test_unpublished_posts_stay_private(self):
        """Drafts and non-rendering posts produce no files or exported text."""
        site = self.fixture
        blog = site.root / "blog"

        # Published fixtures are:
        # - 2026-12-10-Zażółć_Test.md with slug = "zazolc-test" -> zazolc-test.md
        # - bundle/index.md with slug = "custom" -> custom.md
        # - older.md (no slug) -> older.md
        # - oldest.md with slug = "c++" -> c++.md
        # Draft fixtures are draft.md, quoted-draft.md, and not-rendered.md.
        published_slugs = {"zazolc-test", "custom", "older", "c++"}

        # What this checks: only those four slugs have a top-level .md file and an
        # index.html directory under /blog/.
        # Why it matters: Hugo page bundles can publish files even when not listed.
        # What it prevents: draft posts (both `draft = true` and `"draft" = true`) or
        # [build] render = "never" posts leaving HTML or Markdown files behind.
        self.assertEqual({p.stem for p in blog.glob("*.md")}, published_slugs)
        self.assertEqual(
            {p.parent.name for p in blog.glob("*/index.html")},
            published_slugs,
        )

        # What this checks: the body text "Unpublished body." never appears in any
        # listing, feed, or LLM summary.
        # Why it matters: file-level filtering alone could still let excluded titles or
        # excerpts leak through metadata JSON, RSS, or Markdown lists.
        # What it prevents: private draft text leaking into llms.txt, blog.md, or rss.xml.
        for url_path in ("/index.md", "/blog.md", "/llms.txt", "/rss.xml"):
            self.assertNotIn("Unpublished body.", site.read_url_file(url_path))

    def test_bio_shortcode_urls_in_text_exports(self):
        """`{{< ref >}}` in the bio resolves to one clean absolute URL in Markdown and llms.txt."""
        site = self.fixture
        link = f"[Test biography]({site.base_url}/contact/#hearts-tips)"

        # What this checks: the `[Test biography]({{< ref "/contact#hearts-tips" >}})` line
        # in tests/fixtures/_index.md becomes a single full URL in index.md and llms.txt.
        # Why it matters: the bio is HTML on the homepage and converted back to Markdown in
        # index.md and llms.txt via HTMLToMarkdown.
        # What it prevents: the link hook doubling the absolute URL into
        # `https://natalia.ovh/https://natalia.ovh/contact/...` or leaving `/contact/` relative.
        self.assertIn(link, site.read_url_file("/llms.txt"))
        self.assertIn(link, site.read_url_file("/index.md"))

    def test_rss_description_links(self):
        """Links inside RSS <description> HTML point to real absolute URLs."""
        site = self.fixture
        feed_links = {
            a["href"]
            for item in ET.parse(site.root / "rss.xml").findall("./channel/item")
            for a in parse_html(item.findtext("description")).select("a[href]")
        }
        expected = {
            f"{site.base_url}/",
            f"{site.base_url}/contact/#hearts-tips",
            f"{site.base_url}/blog/custom/",
            f"{site.base_url}/blog/custom/example.txt",
            f"{site.base_url}/blog/custom/a%29+&b.txt",
            f"{site.base_url}/blog/c++/",
        }

        # What this checks: every kind of link used in post bodies appears with its full
        # absolute URL among links extracted from RSS <description> HTML.
        # Why it matters: RSS items render outside the site origin in feed readers, so
        # relative links break, and shortcode URLs are embedded inside Goldmark link hrefs.
        # What it prevents: the `.markdown` render hook being selected for RSS (or vice
        # versa) and resolving absolute shortcode URLs as relative to the post permalink,
        # producing `https://natalia.ovh/blog/post/https://natalia.ovh/...`.
        self.assertEqual(
            expected - feed_links,
            set(),
            msg=f"Missing RSS links. Found: {sorted(feed_links)}",
        )

    def test_literal_post_titles_and_descriptions(self):
        """Titles and descriptions keep literal punctuation in Markdown post lists."""
        site = self.fixture
        base = site.base_url

        # These strings are written out literally on purpose (not computed from Hugo's
        # parser) so that if front-matter or HTML-to-Markdown escaping breaks, the test
        # cannot accidentally pass by computing the same wrong value on both sides.
        expected_entries = {
            f"{base}/blog/zazolc-test/": '2026-12-10 - A "literal" </script> end tag: First line and second line.',
            f"{base}/blog/custom/": "2026-12-10 - When ] closes a bracket: Literal *stars* and [notes](example.txt)",
            f"{base}/blog/older/": "2026-12-08 - 日本語",
            f"{base}/blog/c++/": "2026-12-07 - Oldest",
        }
        for url_path in ("/llms.txt", "/blog.md"):
            # Post entries begin with a YYYY-MM-DD date; llms.txt also has non-date links.
            entries = {
                li.a["href"]: li.text
                for li in render_markdown(site.read_url_file(url_path)).select("li")
                if li.a and li.text.startswith("2026-")
            }

            # What this checks: in both llms.txt and blog.md, each list item's link and
            # visible text match the literal expected strings after Markdown parsing.
            # Why it matters: titles and descriptions contain double quotes, `</script>`,
            # closing brackets `]`, asterisks `*`, and `[notes](...)` that Goldmark and
            # HTMLToMarkdown could turn into active links, italics, or HTML entities.
            # What it prevents: `&quot;` showing up in titles, `[notes](example.txt)`
            # becoming a real nested link inside a list item, or `*stars*` turning italic.
            self.assertEqual(entries, expected_entries)

    def test_post_shortcode_urls(self):
        """`ref` shortcode links in a post become absolute URLs without entity mangling."""
        site = self.fixture
        post = site.read_url_file("/blog/zazolc-test.md")
        base = site.base_url
        links = [
            (label, url)
            for label, url in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", post)
            if label in ("Root", "Tips", "Bundle")
        ]

        # What this checks: `<>`-delimited ref shortcodes inside a post become three plain
        # absolute Markdown links (and slug `custom` resolves for /blog/bundle).
        # Why it matters: posts are exported via RenderShortcodes to keep literal Markdown,
        # so shortcode output lands directly inside Markdown link parentheses `(...)`.
        # What it prevents: HTML-escaped URLs like `https://natalia.ovh/blog/c&#43;&#43;/`
        # or relative `/blog/custom/` links that break when read outside the site.
        self.assertEqual(
            links,
            [
                ("Root", f"{base}/"),
                ("Tips", f"{base}/contact/#hearts-tips"),
                ("Bundle", f"{base}/blog/custom/"),
            ],
        )

    def test_article_schema(self):
        """Blog articles link their headline, publication date, and #article ID together."""
        site = self.fixture
        for url_path in site.post_urls:
            with self.subTest(page=url_path):
                doc = site.html(url_path)
                node = page_schema_node(doc)
                expected_url = site.base_url + url_path

                # What this checks: the JSON-LD headline equals the visible <h1> text.
                # Why it matters: readers and search engines must see the same title
                # on the page and in rich snippets.
                # What it prevents: a post title containing quotes, HTML entities like
                # `&quot;`, or `</script>` becoming escaped gibberish or a different title.
                self.assertEqual(node["headline"], doc.h1.get_text())

                # What this checks: the article has a unique `#article` @id and points
                # mainEntityOfPage back to the canonical URL.
                # Why it matters: Google Article rich results use mainEntityOfPage and
                # @id to tie an article to its canonical web page.
                # What it prevents: duplicate or broken entity graphs where the article
                # and the page are disconnected or self-referencing incorrectly.
                self.assertEqual(node["@id"], f"{expected_url}#article")
                self.assertEqual(node["mainEntityOfPage"]["@id"], expected_url)

                # What this checks: JSON-LD datePublished matches the HTML
                # article:published_time <meta> tag character for character.
                # Why it matters: two conflicting dates on the same page confuse search
                # engines and feed readers about when the post came out.
                # What it prevents: template formatting drift between Open Graph meta
                # tags and JSON-LD (e.g. one using UTC and another local timezone).
                published = doc.select_one('meta[property="article:published_time"]')
                self.assertIsNotNone(published)
                self.assertEqual(node["datePublished"], published["content"])

    def test_post_list_links(self):
        """The homepage shows the 3 newest public posts, and /blog/ shows all 4, by date."""
        site = self.fixture
        latest_three = ["/blog/custom/", "/blog/zazolc-test/", "/blog/older/"]
        expected_by_page = {
            "/": latest_three,
            "/blog/": latest_three + ["/blog/c++/"],
        }
        for page, expected_links in expected_by_page.items():
            with self.subTest(page=page):
                doc = site.html(page)
                links = [a["href"] for a in doc.select(".posts a")]

                # What this checks: post links match literal expected URLs in date order
                # (2026-12-10 custom & zazolc-test, then 2026-12-08 older, then 2026-12-07
                # c++), with only the newest three on the homepage and all four on /blog/.
                # Why it matters: visitors expect newest posts first, the homepage is a
                # three-post summary, and drafts / render="never" posts must stay out.
                # What it prevents: date-sorting regressions, wrong homepage post limit,
                # or draft / non-rendering posts appearing in HTML listings (expected
                # values are literal strings, independent of Hugo's own templates).
                self.assertEqual(links, expected_links)

    def test_rss_feed_entries(self):
        """RSS lists exactly the feed-enabled fixture posts, newest first."""
        site = self.fixture
        base = site.base_url
        items = ET.parse(site.root / "rss.xml").findall("./channel/item")
        feed_urls = [item.findtext("link") for item in items]

        # What this checks: RSS items are exactly custom, zazolc-test, and c++ in that
        # date order — excluding older.md (include_in_feeds = false, dated between custom
        # and c++) and excluding draft.md, quoted-draft.md, and not-rendered.md.
        # Why it matters: include_in_feeds = false is how nat opts a post out of RSS, and
        # feed readers list items in the order the feed provides them.
        # What it prevents: opted-out or draft posts appearing in the feed, or older
        # posts appearing above newer ones. Literal URLs keep the expectation
        # independent of Hugo's own post-selection partial.
        self.assertEqual(
            feed_urls,
            [f"{base}/blog/custom/", f"{base}/blog/zazolc-test/", f"{base}/blog/c++/"],
        )

    def test_bundle_titles_and_links(self):
        """A page bundle's title, description, asset links, and ref links export cleanly."""
        site = self.fixture
        raw_markdown = site.read_url_file("/blog/custom.md")
        bundle = render_markdown(raw_markdown)
        base = site.base_url

        # What this checks: YAML title `'When ] closes a bracket'` becomes a clean H1 and
        # the description becomes a blockquote with literal `*stars*` and `[notes](...)`.
        # Why it matters: descriptions are inserted into Markdown as blockquotes and
        # titles as headings; punctuation in front matter must be shown literally.
        # What it prevents: title `]` prematurely closing a Markdown link or asterisks
        # rendering as emphasis in the description line.
        self.assertEqual(bundle.h1.text, "When ] closes a bracket")
        self.assertEqual(
            bundle.blockquote.text.strip(),
            "Literal *stars* and [notes](example.txt)",
        )

        # What this checks: `asset` and `ref` links in both `{{< >}}` and `{{% %}}` notations
        # appear verbatim in the raw .md file as `a%29+&b.txt` and `/blog/c++/`.
        # Why it matters: parentheses, `+`, and `&` in filenames or slugs are common and
        # sensitive to URL-encoding and HTML-escaping. Reading the raw .md text (instead of
        # Markdown-rendered HTML) also catches HTML entities like `&#43;` or `&amp;` that
        # CommonMark would silently decode back to `+` and `&`.
        # What it prevents: entity-mangled or double-escaped shortcode URLs inside .md
        # links, unescaped parentheses breaking link syntax, or relative asset URLs.
        links = [
            (label, url)
            for label, url in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", raw_markdown)
            if label in ("Asset", "Code", "C++")
        ]
        self.assertEqual(
            links,
            [
                ("Asset", f"{base}/blog/custom/example.txt"),
                ("Code", f"{base}/blog/custom/a%29+&b.txt"),
                ("C++", f"{base}/blog/c++/"),
            ],
        )

    def test_included_text_preserves_bytes(self):
        """`include-text` keeps exact quotes, spacing, and ampersands inside code fences."""
        site = self.fixture
        bundle = render_markdown(site.read_url_file("/blog/custom.md"))
        source_file = site.root / "blog/custom/a)+&b.txt"
        source_text = source_file.read_text(encoding="utf-8")

        # What this checks: the text from include-text inside the ```sh fence equals the
        # source file byte for byte after Markdown -> HTML parsing, and a bare include-text
        # outside a fence renders its text too.
        # Why it matters: shell snippets contain `echo "a  b" && echo 'a+b'`; HTML entity
        # encoding or Markdown escaping would turn `&&` into `&amp;&amp;` and confuse readers.
        # What it prevents: include-text losing quotes/spaces, double-escaping `&`, or
        # rendering raw text as HTML tags in the web page and RSS description.
        self.assertEqual(bundle.pre.code.text, source_text)
        self.assertIn("Bundled text fixture.", bundle.text)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Check the generated site, its Markdown mirrors, RSS feed, and test-fixture site.",
    )
    parser.add_argument("--config", type=Path, required=True, help="Path to hugo.toml")
    parser.add_argument(
        "--contact", type=Path, required=True, help="Path to content/contact.md"
    )
    parser.add_argument(
        "--site", type=Path, required=True, help="Production Hugo output directory"
    )
    parser.add_argument(
        "--age", type=int, required=True, help="Expected age on the production homepage"
    )
    parser.add_argument(
        "--fixture", type=Path, required=True, help="Fixture Hugo output directory"
    )
    parser.add_argument(
        "--fixture-age",
        type=int,
        required=True,
        help="Expected age on the fixture homepage",
    )
    parser.add_argument(
        "--age-cases",
        type=Path,
        required=True,
        help="JSON list of birthday boundary cases from age.nix",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if BeautifulSoup is None or MarkdownIt is None:
        sys.exit(
            "Missing Python packages. Install them with:\n"
            "  pip install beautifulsoup4 markdown-it-py\n"
            "Or run this script directly (./tests/check-site.py) to use its nix-shell shebang."
        )
    AgeCalculationTests.age_cases = json.loads(
        args.age_cases.read_text(encoding="utf-8")
    )
    config = tomllib.loads(args.config.read_text(encoding="utf-8"))
    base_url = config["baseURL"].rstrip("/")
    tips = load_toml_frontmatter(args.contact)["extra"]["tips"]
    production = BuiltSite("production", args.site, base_url, [], tips, args.age)
    fixture = BuiltSite(
        "fixture", args.fixture, base_url, FIXTURE_POST_URLS, [], args.fixture_age
    )
    SiteContractTests.sites = [production, fixture]
    SiteContractTests.production = production
    SiteContractTests.fixture = fixture
    FixtureSiteTests.fixture = fixture

    runner = unittest.TextTestRunner(
        verbosity=2,
        resultclass=ReadableTestResult,
        failfast=False,
    )
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
