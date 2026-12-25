# natalia.ovh

my site.

edit the homepage in `content/_index.md` and the contact page in `content/contact.md`. each donation address lives once in the `tips` list at the top of the contact page.

## building

```sh
nix build
```

the finished site is in `./result`. hugo renders the pages, their markdown copies, `llms.txt` and the rss feed. the build also checks local links.

## previewing

```sh
nix run .#preview
```

open <http://127.0.0.1:1111>. the preview listens on all interfaces, so you can also use this computer's local network address. it watches content, layouts, styles and static files. rerun `nix run .#preview` after changing `hugo.toml`, fonts or the build itself.

to preview drafts on this computer only, try `nix run .#preview -- --interface 127.0.0.1 --port 8080 --drafts`. inside `nix develop`, run `preview` with the same flags. drafts have no markdown copy or social card.

## serving with caddy

publish the contents of `./result` to github pages. `Caddyfile` proxies that site. set `SITE_ADDRESS` to your domain, `GH_PAGES_UPSTREAM` to the origin (like `https://USER.github.io`) and `GH_PAGES_HOST` to the domain configured on pages. then run `caddy run`.

if pages serves the site under `/REPO/`, leave the path out of the origin. put `rewrite * /REPO{uri}` just before `reverse_proxy` and use `header_down Location ^(https?://[^/]+)?/REPO/ /` for redirects. replace `REPO` with the repository name.

the homepage, contact page, blog and posts also have `.md` links. caddy serves these when `Accept` explicitly requests `text/markdown` with a positive weight at least as high as html. html uses the most specific matching weight from `text/html`, `text/*` or `*/*`. malformed weights fall back to html.

## age on the front page

the build uses the latest commit date and a fixed reference date to fill in `AGE_VALUE` in the bio.

## formatting and checks

run `nix fmt` to format the sources and `nix flake check` to test the site, caddy routes, formatting and workflows. github actions also builds the site and preview on pushes to master and pull requests.

## writing a post

create `content/blog/my-post.md`:

```markdown
+++
title = "post title"
date = 2026-12-23
description = "a short line about the post"
draft = true
+++

write here.
```

for a post with its own files, use `content/blog/my-post/index.md`. each post needs a title and a date in the header or at the start of the filename. customize `/blog/my-post/` with `slug`, keeping it to one segment without `.`, `?` or `#`.

use `[contact]({{% ref "/contact" %}})` for a page and `[file]({{% asset "example.txt" %}})` for a bundled file. both work in markdown and on the local network. put `{{< include-text "example.txt" >}}` inside a fenced code block to show the file verbatim. save raw markdown samples as `example.md.txt` so hugo treats them as files.

use `draft = true` to keep a post and its files out of the public build. hiding a post from listings can still leave its files public. add the files to git so nix can see them. remove the draft flag to publish, even for future dates. the homepage lists the latest three posts, `/blog/` lists them all, and `/rss.xml` is the feed.
