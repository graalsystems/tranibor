{{/*
The components' values keys (ADR 0226 R6). Each subchart reads its values from an internal key, its
directory's name (`api`, `web`, `orchestrator`…), which holds the chart's defaults and nothing else.
An operator sets a component under `tranibor-<component>` (`tranibor-api.runDoor.hostnames`): the key
carries no default, so what is under it is what the operator wrote.
`templates/values/keys/merged/first.yaml` merges it into the internal key before anything renders.
The former keys `choregos-<component>` were read too for the window of ADR 0226 (0.30.x and 0.31.x);
since 0.32.0 a values file that still sets one refuses to render and names the key to use: Helm
ignores an unknown key without a word, and the operator's settings would be dropped.
*/}}

{{/* The components, by their internal key: `tranibor-<key>` is the values key. */}}
{{- define "tranibor.components" -}}
api web orchestrator tools postgresql temporal litellm ecphoria laya websearch objectstore keycloak
{{- end -}}

{{/*
Merges `.from` into `.into` in place, the way Helm merges a values file over the defaults: a map
merges key by key, anything else (a list, a scalar, false, 0, "") replaces, and null removes the key.
Written out rather than sprig's `mergeOverwrite`, whose handling of empty and null values follows the
merge library's version, not Helm's rule.
*/}}
{{- define "tranibor.mergeValues" -}}
{{- $into := .into -}}
{{- range $key, $value := .from -}}
{{- if kindIs "invalid" $value -}}
{{- $_ := unset $into $key -}}
{{- else if and (kindIs "map" $value) (kindIs "map" (get $into $key)) -}}
{{- include "tranibor.mergeValues" (dict "into" (get $into $key) "from" $value) -}}
{{- else -}}
{{- $_ := set $into $key (deepCopy $value) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Reads `tranibor-<component>` into the component's internal key, once per render (merging twice gives
the same values), after refusing what 0.32.0 no longer reads: a component's former top-level key, and
a `global.internalApiUrl` that names the API's former Service in the cluster (`<service>`,
`<service>.<namespace>`, `<service>.<namespace>.svc…`), which the chart no longer renders. A public
hostname that happens to start with the former name is the operator's own and is not refused.
*/}}
{{- define "tranibor.componentValues" -}}
{{- range $component := splitList " " (include "tranibor.components" $) -}}
{{- $current := printf "tranibor-%s" $component -}}
{{- $former := printf "choregos-%s" $component -}}
{{- if hasKey $.Values $former -}}
{{- fail (printf "%s is no longer read: it is the former name of %s, read only until 0.31.x (ADR 0226). Move its settings under %s (a values file's top-level `%s:`, a `--set %s.`); docs/deployment.md, \"Upgrading to 0.32.0: the chart reads only its own keys\"." $former $current $current $current $current) -}}
{{- end -}}
{{- $value := index $.Values $current -}}
{{- if not (kindIs "invalid" $value) -}}
{{- if not (kindIs "map" $value) -}}
{{- fail (printf "%s: a component's values are a map of its settings, not %s" $current (kindOf $value)) -}}
{{- end -}}
{{- if not (kindIs "map" (index $.Values $component)) -}}
{{- $_ := set $.Values $component dict -}}
{{- end -}}
{{- include "tranibor.mergeValues" (dict "into" (index $.Values $component) "from" $value) -}}
{{- end -}}
{{- end -}}
{{- $apiUrl := ((.Values.global | default dict).internalApiUrl | default "") | toString -}}
{{- if $apiUrl -}}
{{- $labels := (urlParse $apiUrl).host | default "" | splitList ":" | first | splitList "." -}}
{{- if and (eq (first $labels) "choregos-api") (or (le (len $labels) 2) (eq (index $labels 2) "svc")) -}}
{{- fail (printf "global.internalApiUrl=%s names the API's former Service, choregos-api, which the chart no longer renders since 0.32.0 (ADR 0226). Name tranibor-api (http://tranibor-api:8000, the default when the value is empty)." $apiUrl) -}}
{{- end -}}
{{- end -}}
{{- end -}}
