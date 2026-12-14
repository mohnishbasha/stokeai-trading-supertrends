{{- /*
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
Copyright 2026 Serverless Ventures LLC
*/ -}}
{{- define "st.fullname" -}}
{{- .Release.Name | trunc 53 | trimSuffix "-" -}}
{{- end -}}

{{- define "st.postgresName" -}}
{{ include "st.fullname" . }}-postgres
{{- end -}}

{{- define "st.labels" -}}
app.kubernetes.io/name: stokeai-supertrends
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | quote }}
{{- end -}}

{{- define "st.selector" -}}
app.kubernetes.io/name: stokeai-supertrends
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* Application image: a digest wins over the tag; global.imageRegistry prefixes it (air-gap). */}}
{{- define "st.image" -}}
{{- $registry := .Values.global.imageRegistry | default "" -}}
{{- $prefix := ternary (printf "%s/" (trimSuffix "/" $registry)) "" (ne $registry "") -}}
{{- if .Values.image.digest -}}
{{ $prefix }}{{ .Values.image.repository }}@{{ .Values.image.digest }}
{{- else -}}
{{ $prefix }}{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}
{{- end -}}
{{- end -}}

{{- define "st.postgresImage" -}}
{{- $registry := .Values.global.imageRegistry | default "" -}}
{{- $prefix := ternary (printf "%s/" (trimSuffix "/" $registry)) "" (ne $registry "") -}}
{{ $prefix }}{{ .Values.postgres.image.repository }}:{{ .Values.postgres.image.tag }}{{ if .Values.postgres.image.digest }}@{{ .Values.postgres.image.digest }}{{ end }}
{{- end -}}

{{/* The Secret the pods read: an existing one, or the one generated for the bundled Postgres. */}}
{{- define "st.secretName" -}}
{{- .Values.secrets.existingSecret | default (printf "%s-credentials" (include "st.fullname" .)) -}}
{{- end -}}

{{- define "st.generateSecret" -}}
{{- if and .Values.postgres.enabled (not .Values.secrets.existingSecret) -}}true{{- end -}}
{{- end -}}

{{- define "st.allowedHosts" -}}
{{- $n := include "st.fullname" . -}}
{{- $hosts := concat .Values.api.allowedHosts (list $n (printf "%s.%s" $n .Release.Namespace) (printf "%s.%s.svc" $n .Release.Namespace) (printf "%s.%s.svc.cluster.local" $n .Release.Namespace)) -}}
{{ join "," $hosts }}
{{- end -}}

{{/* Settings shared by every pod that runs the application image. */}}
{{- define "st.env" -}}
- name: SUPERTRENDS_ENV
  value: {{ .Values.env | quote }}
{{- if .Values.deployedAt }}
- name: SUPERTRENDS_DEPLOYED_AT
  value: {{ .Values.deployedAt | quote }}
{{- end }}
- name: SUPERTRENDS_MARKET_PROVIDER
  value: {{ .Values.providers.market | quote }}
- name: SUPERTRENDS_FUNDAMENTALS_PROVIDER
  value: {{ .Values.providers.fundamentals | quote }}
- name: SUPERTRENDS_MASSIVE_BASE_URL
  value: {{ .Values.providers.massiveBaseUrl | quote }}
- name: SUPERTRENDS_PROVIDER_RATE_PER_MIN
  value: {{ .Values.providers.ratePerMinute | quote }}
- name: SUPERTRENDS_NARRATIVE_PROVIDER
  value: {{ .Values.llm.narrativeProvider | quote }}
- name: SUPERTRENDS_LLM_TIMEOUT_SECONDS
  value: {{ .Values.llm.timeoutSeconds | quote }}
- name: SUPERTRENDS_MODEL_REVIEW
  value: {{ .Values.llm.review | default false | quote }}
- name: SUPERTRENDS_LLM_DISABLE_THINKING
  value: {{ .Values.llm.disableThinking | default false | quote }}
{{- if .Values.llm.baseUrl }}
- name: SUPERTRENDS_LLM_BASE_URL
  value: {{ .Values.llm.baseUrl | quote }}
{{- end }}
{{- if .Values.llm.model }}
- name: SUPERTRENDS_LLM_MODEL
  value: {{ .Values.llm.model | quote }}
{{- end }}
{{- if .Values.llm.apiKeySecret.name }}
- name: SUPERTRENDS_LLM_API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.llm.apiKeySecret.name | quote }}
      key: {{ .Values.llm.apiKeySecret.key | quote }}
{{- end }}
{{- if .Values.scoring.config }}
- name: SUPERTRENDS_SCORING_CONFIG
  value: /etc/supertrends/scoring.yaml
{{- end }}
- name: SUPERTRENDS_ALLOWED_HOSTS
  value: {{ include "st.allowedHosts" . | quote }}
- name: SUPERTRENDS_TRADING_ENABLED
  value: {{ .Values.trading.enabled | quote }}
{{- with .Values.trading }}
{{- if .enabled }}
- name: SUPERTRENDS_TRADING_SIZING
  value: {{ .sizing | quote }}
- name: SUPERTRENDS_TRADING_RISK_PER_TRADE_PCT
  value: {{ .riskPerTradePct | quote }}
- name: SUPERTRENDS_TRADING_MAX_POSITION_PCT
  value: {{ .maxPositionPct | quote }}
- name: SUPERTRENDS_TRADING_NOTIONAL_PER_PICK_USD
  value: {{ .notionalPerPickUsd | quote }}
- name: SUPERTRENDS_TRADING_CATASTROPHIC_STOP_ATR
  value: {{ .catastrophicStopAtr | quote }}
- name: SUPERTRENDS_TRADING_MAX_GAP_ATR
  value: {{ .maxGapAtr | quote }}
- name: SUPERTRENDS_TRADING_MAX_HOLD_SESSIONS
  value: {{ .maxHoldSessions | quote }}
- name: SUPERTRENDS_TRADING_MAX_OPEN_POSITIONS
  value: {{ .maxOpenPositions | quote }}
- name: SUPERTRENDS_TRADING_MAX_DAILY_NEW_POSITIONS
  value: {{ .maxDailyNewPositions | quote }}
- name: SUPERTRENDS_TRADING_MAX_DRAWDOWN_PCT
  value: {{ .maxDrawdownPct | quote }}
- name: SUPERTRENDS_TRADING_ALLOW_SHORT
  value: {{ .allowShort | quote }}
- name: SUPERTRENDS_TRADING_TRAIL_STOP
  value: {{ .trailStop | quote }}
{{- end }}
{{- end }}
{{- if .Values.watchlist.seed }}
- name: SUPERTRENDS_WATCHLIST_SEED
  value: {{ .Values.watchlist.seed | quote }}
{{- end }}
{{- end -}}

{{- define "st.envFrom" -}}
- secretRef:
    name: {{ include "st.secretName" . }}
{{- if .Values.secrets.apiTokenSecret.enabled }}
{{- /* After the Secret above: for a key in both, the later envFrom source wins. */}}
- secretRef:
    name: {{ include "st.fullname" . }}-api-token
{{- end }}
{{- if .Values.providers.alternateSecret.enabled }}
- secretRef:
    name: {{ include "st.fullname" . }}-alternate
{{- end }}
{{- if and .Values.trading.enabled .Values.trading.externalSecret.enabled }}
- secretRef:
    name: {{ include "st.fullname" . }}-paper-trading
{{- else if and .Values.trading.enabled .Values.trading.existingSecret }}
- secretRef:
    name: {{ .Values.trading.existingSecret }}
{{- end }}
{{- end -}}

{{- define "st.scheduling" -}}
{{- with .Values.nodeSelector }}
nodeSelector: {{ toYaml . | nindent 2 }}
{{- end }}
{{- with .Values.tolerations }}
tolerations: {{ toYaml . | nindent 2 }}
{{- end }}
{{- with .Values.affinity }}
affinity: {{ toYaml . | nindent 2 }}
{{- end }}
{{- end -}}

{{/* The ServiceAccount every pod runs as (no token is mounted: automountServiceAccountToken false). */}}
{{- define "st.serviceAccountName" -}}
{{ include "st.fullname" . }}
{{- end -}}

{{/* Scoring override ConfigMap mount, for pods that load the scoring config. */}}
{{- define "st.scoringVolumeMounts" -}}
{{- if .Values.scoring.config }}
- name: scoring
  mountPath: /etc/supertrends
  readOnly: true
{{- end }}
{{- end -}}

{{- define "st.scoringVolumes" -}}
{{- if .Values.scoring.config }}
- name: scoring
  configMap:
    name: {{ include "st.fullname" . }}-scoring
{{- end }}
{{- end -}}

{{/*
Cross-field checks that JSON Schema cannot express (ADR-111). Each one fails the render with a
message that starts with "stokeai-supertrends:".
*/}}
{{- define "st.validate" -}}
{{- if .Values.scoring.config -}}
{{- $w := .Values.scoring.config.weights -}}
{{- if not (kindIs "map" $w) -}}
{{- fail "stokeai-supertrends: scoring.config must be a complete scoring config with a weights map" -}}
{{- end -}}
{{- $total := 0.0 -}}
{{- range $k, $v := $w -}}
{{- $total = addf $total $v -}}
{{- end -}}
{{- $d := subf $total 100.0 -}}
{{- if or (gt $d 0.000001) (lt $d -0.000001) -}}
{{- fail (printf "stokeai-supertrends: scoring.config.weights must sum to 100, got %v" $total) -}}
{{- end -}}
{{- end -}}
{{- if and .Values.postgres.enabled .Values.externalDatabase.enabled -}}
{{- fail "stokeai-supertrends: postgres.enabled and externalDatabase.enabled are mutually exclusive" -}}
{{- end -}}
{{- if .Values.externalSecrets.enabled -}}
{{- if not .Values.secrets.existingSecret -}}
{{- fail "stokeai-supertrends: externalSecrets.enabled needs secrets.existingSecret (the target Secret name)" -}}
{{- end -}}
{{- if or (not .Values.externalSecrets.secretStoreRef.name) (not .Values.externalSecrets.remoteKey) -}}
{{- fail "stokeai-supertrends: externalSecrets.enabled needs externalSecrets.secretStoreRef.name and externalSecrets.remoteKey" -}}
{{- end -}}
{{- end -}}
{{- if and .Values.ingress.enabled (not .Values.ingress.host) -}}
{{- fail "stokeai-supertrends: ingress.enabled needs ingress.host" -}}
{{- end -}}
{{- if gt (int .Values.autoscaling.minReplicas) (int .Values.autoscaling.maxReplicas) -}}
{{- fail "stokeai-supertrends: autoscaling.minReplicas must not exceed autoscaling.maxReplicas" -}}
{{- end -}}
{{- if and .Values.seed.enabled (or (ne .Values.providers.market "fixture") (ne .Values.providers.fundamentals "fixture")) -}}
{{- fail "stokeai-supertrends: seed.enabled needs the fixture providers (demo seed refuses vendor data)" -}}
{{- end -}}
{{- end -}}
