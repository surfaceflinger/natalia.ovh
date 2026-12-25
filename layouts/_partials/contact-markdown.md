{{- if not (index .Fragments.HeadingsMap "hearts-tips") -}}
	{{- errorf "The contact page needs a tips heading with {#hearts-tips}" -}}
{{- end -}}
{{ .RenderShortcodes | .RenderString | transform.HTMLToMarkdown }}
{{ range .Params.extra.tips }}
- {{ .coin }}: `{{ .address }}`{{ end -}}
