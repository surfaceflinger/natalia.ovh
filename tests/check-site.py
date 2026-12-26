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
        """Non-post pages from production plus post pages from the fixture build."""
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

                self.assertIsNotNone(canonical, 'missing <link rel="canonical"> tag')
                self.assertEqual(canonical["href"], expected_url)
                self.assertEqual(node["url"], expected_url)
                self.assertEqual(node["@type"], schema_type)

    def test_person_profile_metadata(self):
        """Person JSON-LD and llms.txt expose the same profile and link back."""
        home = self.production.html("/")
        graph = json.loads(
            home.select_one('script[type="application/ld+json"]').string
        )["@graph"]
        person = next(node for node in graph if node.get("@type") == "Person")
        profile = page_schema_node(home)

        self.assertEqual(person["mainEntityOfPage"]["@id"], profile["@id"])
        self.assertEqual(profile["mainEntity"]["@id"], person["@id"])

        llms = self.production.read_url_file("/llms.txt")
        expected_lines = [
            f"- name: {person['name']}",
            f"- nickname: {person['alternateName']}",
            f"- description: {person['description']}",
            f"- occupation: {person['hasOccupation']['name']}",
            f"- works at: [{person['worksFor']['name']}]({person['worksFor']['url']})",
            f"- open to: {person['seeks']['name'].lower()}",
            f"- knows about: {', '.join(person['knowsAbout'])}",
        ]
        for line in expected_lines:
            self.assertIn(line, llms)

    def test_social_preview_cards(self):
        """Pages use compact summary cards pointing at the generated site icon."""
        for site, url_path in self.page_samples:
            with self.subTest(site=site.label, page=url_path):
                doc = site.html(url_path)
                card = doc.select_one('meta[name="twitter:card"]')
                og = doc.select_one('meta[property="og:image"]')
                icon_path = "/assets/img/icon-512.png"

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

                self.assertIsNotNone(link, "missing Markdown alternate link")
                self.assertEqual(link["href"], site.base_url + mirror_url_path)
                mirror = site.read_url_file(mirror_url_path)
                self.assertTrue(
                    mirror.startswith("# "),
                    msg=f"Mirror does not start with a heading: {mirror[:80]!r}",
                )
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

                if site is self.production:
                    self.assertIsNone(latest)
                    self.assertIsNone(listing)
                    continue

                self.assertIsNotNone(latest)
                self.assertIsNotNone(listing)
                self.assertEqual(latest.splitlines(), listing.splitlines()[:3])

    def test_empty_blog_feed_is_empty(self):
        """The production feed contains no items while the blog is empty."""
        site = self.production
        items = ET.parse(site.root / "rss.xml").findall("./channel/item")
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
                # Subset (not equality) so posts with sitemap.disable = true stay excluded.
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
                for text in texts:
                    self.assertIn(f"{site.expected_age}-year-old", text)

    def test_contact_donation_rows(self):
        """Each donation coin renders once with correct copy data, payment URI, and label."""
        site = self.production
        contact = site.html("/contact/")
        rows = contact.select(".tips li")

        heading_ids = [h["id"] for h in contact.select("h2[id]")]
        self.assertIn(
            "hearts-tips",
            heading_ids,
            msg=f"Contact h2 anchor IDs were {heading_ids}",
        )
        self.assertEqual([tip["coin"] for tip in site.tips], DONATION_COINS)
        self.assertEqual(len(rows), len(site.tips))

        for row, tip in zip(rows, site.tips, strict=True):
            coin, address = tip["coin"], tip["address"]
            self.assertEqual(row.select_one(".coin").text, coin)
            self.assertEqual(row.select_one(".addr-row")["data-copy"], address)
            self.assertEqual(row.a["href"], f"{coin}:{address}")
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
        for a in contact.select('main a[href^="https://"], main a[href^="discord:"]'):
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
        published_slugs = {"zazolc-test", "custom", "older", "c++"}

        self.assertEqual({p.stem for p in blog.glob("*.md")}, published_slugs)
        self.assertEqual(
            {p.parent.name for p in blog.glob("*/index.html")},
            published_slugs,
        )
        for url_path in ("/index.md", "/blog.md", "/llms.txt", "/rss.xml"):
            self.assertNotIn("Unpublished body.", site.read_url_file(url_path))

    def test_bio_shortcode_urls_in_text_exports(self):
        """`{{< ref >}}` in the bio resolves to one clean absolute URL in Markdown and llms.txt."""
        site = self.fixture
        link = f"[Test biography]({site.base_url}/contact/#hearts-tips)"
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
        self.assertEqual(
            expected - feed_links,
            set(),
            msg=f"Missing RSS links. Found: {sorted(feed_links)}",
        )

    def test_literal_post_titles_and_descriptions(self):
        """Titles and descriptions keep literal punctuation in Markdown post lists."""
        site = self.fixture
        base = site.base_url
        # Literal expected strings avoid computing the same escaping bug on both sides.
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

                self.assertEqual(node["headline"], doc.h1.get_text())
                self.assertEqual(node["@id"], f"{expected_url}#article")
                self.assertEqual(node["mainEntityOfPage"]["@id"], expected_url)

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
                self.assertEqual(links, expected_links)

    def test_rss_feed_entries(self):
        """RSS lists exactly the feed-enabled fixture posts, newest first."""
        site = self.fixture
        base = site.base_url
        items = ET.parse(site.root / "rss.xml").findall("./channel/item")
        feed_urls = [item.findtext("link") for item in items]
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

        self.assertEqual(bundle.h1.text, "When ] closes a bracket")
        self.assertEqual(
            bundle.blockquote.text.strip(),
            "Literal *stars* and [notes](example.txt)",
        )
        # Scan raw Markdown so entity mangling like `&#43;` or `&amp;` is not hidden by CommonMark decoding.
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
