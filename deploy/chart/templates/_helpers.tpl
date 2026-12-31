{{- define "fastapi-demo.image" -}}
{{- if .Values.backendImage -}}
{{- .Values.backendImage -}}
{{- else -}}
{{- include "fastapi-demo.registry" . }}fastapi-demo:{{ .Chart.AppVersion }}
{{- end -}}
{{- end -}}

{{- define "fastapi-demo.registry" -}}
{{- with .Values.registry }}{{ . }}/{{ end -}}
{{- end -}}
