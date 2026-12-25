{{- /* Plain-text variant prevents HTML escaping when RenderShortcodes runs for Markdown outputs. */ -}}
{{- with partial "bundled-file.html" . }}{{ .Content | strings.TrimSuffix "\n" }}{{ end -}}
