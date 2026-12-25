<h{{ .Level }} id="{{ .Anchor | htmlEscape }}">
	{{- if and (eq .Page.Path "/contact") (eq .Anchor "hearts-tips") }}Tips (donations){{ else }}{{ .Text }}{{ end -}}
</h{{ .Level }}>
