# architecture

static personal site built with hugo and nix, served from github pages behind caddy.

## modules and boundaries

- `flake.nix`: flake wiring only (`packages.{default,preview}`, `devShells.default`, `formatter`, `checks.*`).
- `nix/package.nix`: builds the site in a scratch directory, rasterizes svgs via `nix/images.nix`, bundles fonts from `nix/fonts.nix`, writes `age.txt` via `nix/age.nix`, runs hugo + dart sass, and verifies local links/scripts offline with lychee + `xmllint`.
- `nix/preview.nix`: wraps `watchexec` + `hugo server` in a clean temp dir so `static/` never receives generated assets.
- `content/`: authored markdown (`_index.md`, `contact.md`, `blog/_index.md`, future blog posts).
- `layouts/`: html templates, rss feed (`home.rss.xml`), markdown mirrors (`home.markdown`, `home.blogindex.md`, `page.markdown`), `home.llms.txt`, `robots.txt`, shortcodes, and render hooks.
- `scss/main.scss`: sole sass entry point, compiled to `assets/css/main.css` with dark-base fallbacks for legacy browsers.
- `static/`: hand-maintained sources only (`assets/js/site.js`, `assets/rss.css`, `assets/img/{bow.svg,trim.svg,lace.png}`).
- `Caddyfile`: production reverse proxy with rfc 9110 `Accept` negotiation for markdown mirrors.
- `nix/checks.nix` & `tests/`: offline python checks against both the real site and a synthetic multi-post fixture build (`tests/fixtures/`), live caddy http negotiation tests (`tests/check-caddy.py`), and `zizmor` workflow auditing.

## data flow

1. **age**: latest git commit date (`self.lastModifiedDate`) -> `nix/age.nix` (vs `2002-05-01`) -> `age.txt` -> `layouts/_partials/bio.html` replaces `AGE_VALUE` in html, `index.md`, and `llms.txt`.
2. **fonts & images**: `nix/fonts.nix` subsets pinned woff2/woff fonts and copies ofl licenses into `generatedStatic`; `nix/package.nix` and `nix/preview.nix` copy `static/` + `generatedStatic` into a scratch folder and run `nix/images.nix` (`rsvg-convert`) for `bow.png`, `trim.png`, and `icon-{64,192,512}.png`.
3. **pages & discovery**: `layouts/baseof.html` renders html + json-ld (`structured-data.html`). `layouts/home.html` invokes `layouts/_partials/discovery.html` purely for its build side effects (`manifest.json`, `oembed.json`, `discord-embed.json`).
4. **tips**: `content/contact.md` `extra.tips` is the single source of truth; in html `tips.html` renders rows enhanced by `site.js` (copy buttons in modern browsers, prompt fallback in es3 legacy), and in parallel `contact-markdown.md` emits full untruncated addresses into `contact.md` and `llms.txt`.
5. **proxy**: caddy matches `@pages`, appends `Vary: Accept` alongside upstream `Accept-Encoding`, adds `Link: </llms.txt>`, and rewrites `/` -> `/index.md` or `/<page>` -> `/<page>.md` when `@markdown` matches.

## facade boundary (`Caddyfile`)

the `@markdown <<CEL` matcher in `Caddyfile` is intentionally isolated as a single self-contained facade so stock caddy can negotiate rfc 9110 `Accept` weights without custom go plugins. treat `tests/check-caddy.py` as its executable specification; change it only with passing http tests.

## key invariants and failure modes

- **legacy browsers**: ps vita (webkit 537) requires static dark colors before `var()`, integer `rgb()`, `px` before `rem`, `-webkit-` prefixes, separate `:hover`/`:focus-visible`, and `trim.png` `repeat-x` longhands. psp (netfront) requires dual charset metas, html5 block display fallbacks, and strictly es3-parseable `site.js`.
- **top-level page coupling**: only `/` and `/contact/` exist outside `/blog/`. adding another top-level page requires updating `layouts/page.html`, `layouts/page.markdown`, `layouts/_partials/structured-data.html`, `layouts/baseof.html`, `Caddyfile` `@pages`, and `tests/check-site.py` (`expected_page_types`).
- **markdown escaping**: `entries.md`, `page.markdown`, and `home.blogindex.md` double-`htmlEscape` because `transform.HTMLToMarkdown` and the markdown reader each decode entities once. hugo picks render hooks by media-type suffix or format (`render-link.md` for `markdown`/`blogindex`, `render-link.llms.txt` for `llms`) and the `include-text.markdown` shortcode by output format name.
- **git flake visibility**: nix only sees git-tracked files; stage new files before running `nix build` or `nix flake check`.

## where to change x

| task                                                    | file(s)                                                                                                                                                                |
| ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| edit bio or homepage copy                               | `content/_index.md`                                                                                                                                                    |
| edit contact links or donation addresses                | `content/contact.md` (keep `{#hearts-tips}` and `extra.tips`)                                                                                                          |
| publish a blog post                                     | `content/blog/<slug>.md` or `content/blog/<slug>/index.md`                                                                                                             |
| add a new top-level page                                | `content/<page>.md`, `layouts/page.html`, `layouts/page.markdown`, `layouts/_partials/structured-data.html`, `layouts/baseof.html`, `Caddyfile`, `tests/check-site.py` |
| change colors, typography, or layout                    | `scss/main.scss` (plus `static/assets/rss.css` / `layouts/baseof.html` / `discovery.html` if palette changes)                                                          |
| change copy-button or legacy js behavior                | `static/assets/js/site.js` (keep es3-parseable)                                                                                                                        |
| change markdown negotiation or proxy headers            | `Caddyfile` and `tests/check-caddy.py`                                                                                                                                 |
| change fonts or generated icons                         | `nix/fonts.nix`, `nix/images.nix`, `hugo.toml` (`icon_sizes`)                                                                                                          |
| run all build, link, html, caddy, format, and ci checks | `nix flake check`                                                                                                                                                      |
