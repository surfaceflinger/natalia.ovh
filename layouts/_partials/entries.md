{{- /* HTMLToMarkdown and the Markdown reader each decode HTML entities. */ -}}
{{- with .posts }}

## {{ $.heading }}
{{ range . }}
{{- $link := printf `<a href="%s">%s</a>` (.Permalink | htmlEscape) (.Title | htmlEscape | htmlEscape) }}
- {{ .Date.Format "2006-01-02" }} - {{ $link | transform.HTMLToMarkdown }}
{{- with .Description }}: {{ . | htmlEscape | htmlEscape | transform.HTMLToMarkdown }}{{ end }}
{{- end }}
{{- end -}}
