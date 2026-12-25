# natalia.ovh

## Working rules

- No commits, pushes, deployments or remote workflow runs unless explicitly requested. Never change Pages settings without permission.
- Treat `content/contact.md` as user-owned. Read it fresh before editing, make targeted edits and preserve unstaged work. Stage it only with explicit permission.
- Keep contact prose lowercase in the source. No extra contact URLs or Matrix. Keep the user's bio, homepage description and the `/syf/` disallow rule in `layouts/robots.txt`.
- Do not write posts in the user's voice. Keep test content out of `content/blog/`. An empty blog is intentional.
- Never run Firefox. Use `/nix/store/*chromium*/bin/chromium --headless=new --no-sandbox` with a fresh `--user-data-dir` under `/tmp/opencode`, away from the user's browser.
- Back up SVGs before editing. Keep `bow.svg` and `trim.svg` hand-maintained.
- Keep `README.md` short and calm, with lowercase headings. Keep `ARCHITECTURE.md` concise and accurate. Keep the site static, with no `package.json`. Root `LICENSE` is The Unlicense.
- Favor maintainer readability over line count: use plain domain names (no cryptic shorthand mixins or one-letter helpers), inline 1-2 use wrappers unless they mark a domain step, I/O, or facade boundary, unpack dense one-liners into named steps, keep `Caddyfile`'s `@markdown` CEL as a documented facade, write 1-line why/invariant comments only (no boilerplate prose), and keep tests behavior-focused without `# What/Why/Prevents` repetition.

## Build and preview

- `flake.nix` is wiring only. Keep `nixpkgs.lib.systems.flakeExposed`, including platforms missing build dependencies. Add components in `nix/` and update the layout below. Stage new build inputs so the Git flake sees them.
- `static/` contains sources only: `assets/rss.css`, `assets/js/site.js`, `assets/img/{bow.svg,trim.svg,lace.png}`. Never put generated files there in the checkout. Keep `.gitignore` limited to `/public/` and `/result`.
- `nix build` produces `result/` and checks internal links. Inspect this build for production URLs. `nix build --no-link .#preview` also runs ShellCheck. `nix flake check` covers formatting, generated pages, Caddy negotiation and zizmor.
- Use `nix run .#preview` or `preview` in `nix develop`. It binds to all interfaces on port 1111 by default. Use `--interface 127.0.0.1` for private tests. Re-evaluate the flake for config, font or build changes. Stop only the identified preview process group, never use a broad `pkill -f`.
- Run `nix fmt` after edits. `nix/treefmt.nix` uses nixfmt, Ruff for Python and dprint for JS, Markdown and TOML. Blog Markdown and its fixtures keep their literal code spacing. Use `caddy fmt --overwrite Caddyfile` separately. Hand-format Hugo templates and CSS/SCSS with tabs. XML selectors are case-sensitive.

## Source layout

- `nix/package.nix` builds the site and checks local links, anchors and CSS assets offline with Lychee. `xmllint` isolates script tags from code samples. The build and preview share `generatedStatic` and run `nix/images.nix` on their own copies of the source SVGs. Hugo compiles `scss/main.scss` with Dart Sass.
- `layouts/` has Hugo output templates for `index.md`, `contact.md`, `blog.md`, per-post Markdown and `llms.txt`. Use `RenderShortcodes` for posts to preserve literal Markdown. Use `ref` for pages and `asset` for bundled files. Keep full addresses in the text outputs. Never maintain a second copy of the bio or contact data. Published posts require a title, date and a flat `/blog/<slug>/` URL.
- `nix/age.nix` uses `self.lastModifiedDate` (the latest Git commit) and `2002-05-01`, a user-chosen privacy reference. Keep `AGE_VALUE` in `content/_index.md`. The template reads the generated `age.txt` outside `static/`.
- `nix/preview.nix` uses Watchexec to restart in a clean temporary directory on content, layout or static edits. Hugo watches styles. `PROJECT_ROOT` can point to a test checkout. Never write through a source symlink. Keep the dev shell free of checkout-writing hooks.
- `nix/fonts.nix` packages subsetted fonts and OFL licenses. Keep the pinned CDN mirrors, WOFF2 and WOFF1.
- `layouts/_partials/discovery.html` publishes the manifest, oEmbed and homepage-only Discord embed (under 3,000 bytes, link buttons only). Keep compact `summary` cards using `assets/img/icon-512.png`, article dates, PNG favicon before SVG, and the light `theme-color` before the rose default in `layouts/baseof.html`. Use the 300px Gravatar only for the portrait and Person image.
- `layouts/_partials/structured-data.html` serializes the full graph with `jsonify` and HTML escaping to protect the script boundary. Keep `baseof.html` safe for the `404` page kind.
- `nix/checks.nix` runs `tests/check-site.py` (age boundaries, rendered pages, Markdown, RSS and fixtures from `tests/fixtures/`), `tests/check-caddy.py` (Caddy negotiation over HTTP) and offline zizmor. Keep Hestia, its daily GC and weekly Dependabot updates. Pin actions by full SHA with version comments, disable checkout credentials, explain extra permissions and keep untrusted input out of shell scripts.
- `Caddyfile` proxies GitHub Pages. Negotiate Markdown only for page paths, by `Accept` weights. Preserve deferred `Vary: Accept` alongside `Accept-Encoding`, the link to `/llms.txt` and direct `.md` responses. No user-agent sniffing.

## Browser and accessibility constraints

- `scss/main.scss` is the only Sass entry point. Follow browser color preference with a dark base, one light override and no toggle. Preserve static dark colors before `var()`, integer `rgb()` mixes and `px` before `rem` and `clamp()`.
- Vita uses WebKit 537 at 960×544. Keep `-webkit-` flex, transform and mask longhands; use margins instead of flex gap. Separate `:hover` from `:focus-visible`. Keep WOFF2 first, WOFF1 second, `font-display: fallback` and both preloads with `crossorigin`.
- Keep horizontal lace as native 24×15 `trim.png` with repeat-x longhands, no sizing or shorthand. Keep the fixed header height, 64rem nav bump, full-width layout at 55rem and centered column below 39rem. Keep explicit portrait heights and both `href` and `xlink:href` in `bow.svg`.
- PSP uses NetFront at 480×272. Keep both charset metas, HTML5 block display fallbacks and the entire JS file ES3-parseable. The legacy branch uses DOM0/1 only: swap bow SVG to PNG and prompt with full addresses. No static buttons or DOM creation in that branch.
- `content/contact.md` holds each destination once in `extra.tips`. Keep the explicit `{#hearts-tips}` anchor. `layouts/_partials/tips.html` derives payment URIs, labels and truncated displays. Keep the ENS name readable. JS creates copy buttons before hiding hex links from keyboard and assistive technology. Preserve the shared live region and clipboard, textarea and prompt fallbacks.
- Keep external links in the same tab. Raw contact anchors need `rel="noopener noreferrer external"` and service-prefixed accessible labels containing the visible text. Preserve skip link, focus ring, `aria-current`, decorative heart/caption hiding, narrow-screen reflow and no animations.
- `layouts/home.rss.xml` renders the blog's RSS feed with a CSS processing instruction. Keep `static/assets/rss.css` simple, with `pubDate` and `lastBuildDate` case intact. Keep feed discovery in the head and the copyable production URL linking to `/rss.xml` on the blog. Navigation stays home, blog, contact.
