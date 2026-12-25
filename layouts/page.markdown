{{- /* Double htmlEscape compensates for HTMLToMarkdown and the Markdown reader each decoding entities. */ -}}
{{- if not .Draft -}}
{{ printf "<h1>%s</h1>" (.Title | htmlEscape | htmlEscape) | transform.HTMLToMarkdown }}

{{ if eq .Path "/contact" -}}
{{ partial "contact-markdown.md" . }}
{{- else -}}
{{ .Date.Format "2006-01-02" }}

{{ with .Description -}}
> {{ . | htmlEscape | htmlEscape | transform.HTMLToMarkdown }}

{{ end -}}
{{ trim .RenderShortcodes "\r\n" }}
{{- end }}
{{ end -}}
