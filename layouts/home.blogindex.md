{{- /* Double htmlEscape compensates for HTMLToMarkdown and the Markdown reader each decoding entities. */ -}}
{{- with site.GetPage "/blog" -}}
{{ printf "<h1>%s</h1>" (.Title | htmlEscape | htmlEscape) | transform.HTMLToMarkdown }}

{{ .RenderShortcodes | .RenderString | transform.HTMLToMarkdown }}
{{- end }}
{{- partial "entries.md" (dict "heading" "Posts" "posts" (partial "blog-pages.html" false)) }}
