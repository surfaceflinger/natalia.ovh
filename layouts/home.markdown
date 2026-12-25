# {{ site.Title }}

{{ partial "bio.html" . | transform.HTMLToMarkdown }}
{{- partial "entries.md" (dict "heading" "Latest posts" "posts" (first 3 (partial "blog-pages.html" false))) }}
