{{/* Labels. Called with a list: the chart's context and the component (server, a worker, migrate or a job). */}}
{{- define "backend.selector" -}}
app.kubernetes.io/name: {{ (index . 0).Values.app }}
app.kubernetes.io/component: {{ index . 1 }}
{{- end }}

{{- define "backend.labels" -}}
{{ include "backend.selector" . }}
silicon/group: {{ (index . 0).Values.group }}
silicon/environment: {{ (index . 0).Values.environment }}
{{- end }}

{{/* Short name of this release, made from the commit and the images. The same input always gives the same name. */}}
{{- define "backend.release" -}}
{{- $digests := list .Values.image.digest -}}
{{- range .Values.workers }}{{ if .image }}{{ $digests = append $digests .image.digest }}{{ end }}{{ end -}}
{{ .Values.commit | default "none" | trunc 8 }}-{{ join "," $digests | sha256sum | trunc 8 }}
{{- end }}

{{/*
Order. Called with a list: context, wave, and "job" for the migrate job, "first" for what the migrate job needs, or "" for the rest.
Argo CD goes by its waves. A plain `helm install` has no waves, so there the first two groups become Helm hooks.
*/}}
{{- define "backend.order" -}}
{{- $ := index . 0 }}{{ $wave := index . 1 }}{{ $kind := index . 2 -}}
{{- if eq $.Values.installer "argocd" -}}
argocd.argoproj.io/sync-wave: {{ $wave | quote }}
{{- if eq $kind "job" }}
argocd.argoproj.io/hook: Sync
argocd.argoproj.io/hook-delete-policy: BeforeHookCreation
{{- end }}
{{- else if $kind -}}
helm.sh/hook: pre-install,pre-upgrade
helm.sh/hook-weight: {{ $wave | quote }}
helm.sh/hook-delete-policy: before-hook-creation
{{- else -}}
silicon/installer: helm
{{- end }}
{{- end }}

{{/* A practice copy uses its own ServiceAccount, so that it can never get the AWS rights of the real app. */}}
{{- define "backend.serviceAccount" -}}
{{ .Values.app }}{{ if .Values.practice }}-practice{{ end }}
{{- end }}

{{/* Address of an image. Called with a list: context and image. Always by digest, never by tag. */}}
{{- define "backend.image" -}}
{{- $ := index . 0 }}{{ $image := index . 1 -}}
{{- $first := first (splitList "/" $image.repository) -}}
{{- if or (contains "." $first) (contains ":" $first) -}}
{{ $image.repository }}@{{ $image.digest }}
{{- else -}}
{{ required "platform.registry is missing: Argo CD must pass the address of the image store" $.Values.platform.registry }}/{{ $image.repository }}@{{ $image.digest }}
{{- end }}
{{- end }}

{{/* Stops when a value that Argo CD must pass is empty. Called with a list: name, value, what it is. */}}
{{- define "backend.needed" -}}
{{- if not (index . 1) }}{{ fail (printf "platform.%s is missing: %s" (index . 0) (index . 2)) }}{{ end -}}
{{- end }}

{{/* All settings that are not secret, and those the infrastructure fills in. */}}
{{- define "backend.settingsData" -}}
{{- include "backend.needed" (list "loadBalancerCidrs" .Values.platform.loadBalancerCidrs "Argo CD must pass the networks of the load balancer") -}}
{{- include "backend.needed" (list "region" .Values.platform.region "Argo CD must pass the AWS region") -}}
TRUSTED_PROXY_NETWORKS: {{ join "," .Values.platform.loadBalancerCidrs | quote }}
AWS_REGION: {{ .Values.platform.region | quote }}
AWS_EC2_METADATA_DISABLED: "true"   # rights come only from EKS Pod Identity, never from the server. Otherwise an AWS library may wait for it
{{- if or .Values.peers.tcp .Values.peers.udp }}
PEERS_HOST: {{ .Values.app }}-peers.{{ .Release.Namespace }}.svc.cluster.local
{{- end }}
{{- range .Values.buckets }}
{{- $existing := get $.Values.platform.bucketNames .name }}
{{- if and $existing (not $.Values.practice) }}
{{ .env }}: {{ $existing | quote }}
{{- else }}
{{ .env }}: {{ printf "%s-%s-%s-%s" (required "platform.bucketPrefix is missing: Argo CD must pass the first part of the bucket names" $.Values.platform.bucketPrefix) (ternary "practice" $.Values.environment $.Values.practice) $.Values.app .name | quote }}
{{- end }}
{{- end }}
{{- range $name, $value := .Values.settings }}
{{ $name | quote }}: {{ $value | quote }}   {{- /* the name too: YES or ON would become "true" */}}
{{- end }}
{{- end }}

{{/* The addresses of all our apps, from one file. Only a practice copy may use another one, for a stand-in. */}}
{{- define "backend.addresses" -}}
{{- $all := .Files.Get "files/addresses.yaml" | fromYaml -}}
{{- if not (get $all "SILICON_ACCOUNTS_BACKEND_URL") }}{{ fail "files/addresses.yaml is missing or empty in the chart" }}{{ end -}}
{{- $own := list .Values.settings .Values.server.secrets -}}
{{- range .Values.workers }}{{ $own = concat $own (list (.settings | default dict) .secrets) }}{{ end -}}
{{- if not .Values.practice }}{{ range $part := $own }}{{ range $name, $_ := $part }}
{{- if hasKey $all $name }}{{ fail (printf "%s comes from files/addresses.yaml, an app can't change it" $name) }}{{ end -}}
{{- end }}{{ end }}{{ end -}}
{{- /* A practice copy never gets Ting's real address: nobody real may be notified, not even in the first moment of a pod, when its network rules
may not be there yet. Two apps that practise together can be told to (practiceTing), and Ting's own copy keeps its address. */}}
{{- if and .Values.practice (not .Values.practiceTing) (ne .Values.app "ting") }}{{ $_ := set $all "SILICON_TING_BACKEND_URL" "https://ting.invalid" }}{{ end -}}
{{ toYaml $all }}
{{- end }}

{{/*
The names below end in a fingerprint of the content. A changed setting gives a new name, and that starts new copies.
The old copies keep their old settings until the update has worked, so a failed update can't break them.
*/}}
{{- define "backend.addressesName" -}}
{{ .Values.app }}-addresses-{{ include "backend.addresses" . | sha256sum | trunc 8 }}
{{- end }}

{{- define "backend.settingsName" -}}
{{ .Values.app }}-settings-{{ include "backend.settingsData" . | sha256sum | trunc 8 }}
{{- end }}

{{- define "backend.secretsName" -}}
{{- $s := .Values.secrets -}}
{{- if eq $s.source "existing" }}{{ required "secrets.existingName is missing" $s.existingName }}
{{- else }}{{ .Values.app }}-secrets-{{ list $s.store $s.path (toString $s.version) $s.shared | toJson | sha256sum | trunc 8 }}
{{- end }}
{{- end }}

{{- define "backend.migrateSecretsName" -}}
{{- $s := .Values.secrets -}}
{{- if eq $s.source "existing" }}{{ required "secrets.existingMigrateName is missing" $s.existingMigrateName }}
{{- else }}{{ .Values.app }}-migrate-secrets-{{ list $s.store $s.path (toString $s.version) $s.migrate | toJson | sha256sum | trunc 8 }}
{{- end }}
{{- end }}

{{/*
On which servers the copies run. Called with a dict: root, component, scale, callsServer.
Two or more copies: never two on one server if another one is free, and spread over zones where possible.
Releases recorded until 26 December 2026 have `strictSpread` in their values. They keep the rules about servers that AWS may take back, although there are
none any more: without them, all 22 apps would restart at the same moment. Each app loses them with its next release. When no values.yaml has it: delete.
*/}}
{{- define "backend.placement" -}}
{{- $ := .root -}}{{- $component := .component -}}
{{- $many := ge (int .scale.min) 2 -}}
{{- $old := hasKey $.Values "strictSpread" -}}
{{- if .callsServer }}
nodeSelector: { silicon/group: calls }
{{- end }}
{{- if and $old .callsServer }}
affinity:
  nodeAffinity:
    requiredDuringSchedulingIgnoredDuringExecution:
      nodeSelectorTerms:
        - matchExpressions: [{ key: karpenter.sh/capacity-type, operator: NotIn, values: [spot] }]
{{- else if and $old (not $many) }}
affinity:
  nodeAffinity:
    preferredDuringSchedulingIgnoredDuringExecution:
      - weight: 100
        preference:
          matchExpressions: [{ key: karpenter.sh/capacity-type, operator: In, values: [on-demand] }]
{{- end }}
topologySpreadConstraints:
{{- $rules := dict "kubernetes.io/hostname" (ternary "DoNotSchedule" "ScheduleAnyway" $many) "topology.kubernetes.io/zone" "ScheduleAnyway" }}
{{- if and $old $many (not .callsServer) }}{{ $_ := set $rules "karpenter.sh/capacity-type" (ternary "DoNotSchedule" "ScheduleAnyway" $.Values.strictSpread) }}{{ end }}
{{- range $key, $rule := $rules }}
  - topologyKey: {{ $key }}
    maxSkew: 1
    whenUnsatisfiable: {{ $rule }}
    nodeTaintsPolicy: Honor          # a server that is being emptied doesn't count
    matchLabelKeys: [pod-template-hash]   # count only copies of the same version
    labelSelector:
      matchLabels: {{- include "backend.selector" (list $ $component) | nindent 8 }}
{{- end }}
{{- end }}

{{/*
The inside of a pod, the same for the server, workers, migrate and jobs. Called with a dict:
  root, component, command, image, size, settings (only for this program), secrets (name read: stored name), secretsFrom (the Kubernetes Secret, if not the shared one),
  http (answers on port 8080), innerPorts, healthPort (is this port open? instead of http), ports (tcp, udp), callsServer, certificate, wait (seconds before SIGTERM), stop (seconds after it), restart,
  scale and update (only programs that run all the time)
*/}}
{{- define "backend.pod" -}}
{{- $ := .root -}}
{{- $secret := .secretsFrom | default (include "backend.secretsName" $) -}}
{{- $ports := .ports | default (dict "tcp" list "udp" list) -}}
{{- $hostPorts := and .callsServer (not $.Values.practice) | default false -}}
metadata:
  labels:
    {{- include "backend.labels" (list $ .component) | nindent 4 }}
    silicon/release: {{ include "backend.release" $ }}
    {{- if $.Values.practice }}
    silicon/practice: "true"
    {{- end }}
  annotations:
    silicon/commit: {{ $.Values.commit | quote }}
spec:
  serviceAccountName: {{ include "backend.serviceAccount" $ }}
  automountServiceAccountToken: false
  enableServiceLinks: false        # otherwise Kubernetes adds settings such as HOOK_PORT by itself
  restartPolicy: {{ .restart | default "Always" }}
  terminationGracePeriodSeconds: {{ add (.wait | default 0) .stop 5 }}   # waiting + finishing + 5 to spare
  securityContext:
    runAsNonRoot: true
    runAsUser: 65532
    runAsGroup: 65532
    fsGroup: 65532
    seccompProfile: { type: RuntimeDefault }
  tolerations:                     # a server that is gone: start elsewhere soon. Without this Kubernetes waits 5 minutes
    - { key: node.kubernetes.io/not-ready, operator: Exists, effect: NoExecute, tolerationSeconds: {{ $.Values.platform.deadServerSeconds }} }
    - { key: node.kubernetes.io/unreachable, operator: Exists, effect: NoExecute, tolerationSeconds: {{ $.Values.platform.deadServerSeconds }} }
    {{- if $hostPorts }}
    - { key: silicon/group, operator: Equal, value: calls, effect: NoSchedule }
    {{- end }}
  {{- if .scale }}
  {{- include "backend.placement" (dict "root" $ "component" .component "scale" .scale "callsServer" $hostPorts) | nindent 2 }}
  {{- end }}
  containers:
    - name: {{ .component }}
      image: {{ include "backend.image" (list $ .image) }}
      command: {{ toJson .command }}
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities: { drop: [ALL] }
      envFrom:                     # the later one wins
        - configMapRef: { name: {{ include "backend.addressesName" $ }} }
        - configMapRef: { name: {{ include "backend.settingsName" $ }} }
      env:
        - name: POD_NAME
          valueFrom: { fieldRef: { fieldPath: metadata.name } }
        - name: POD_IP
          valueFrom: { fieldRef: { fieldPath: status.podIP } }
        {{- if $hostPorts }}
        - name: HOST_IP
          valueFrom: { fieldRef: { fieldPath: status.hostIP } }
        {{- end }}
        {{- range $name, $value := .settings }}
        - { name: {{ $name | quote }}, value: {{ $value | replace "$(" "$$(" | quote }} }   # $$( stops Kubernetes from filling something in
        {{- end }}
        {{- range $name, $stored := .secrets }}
        - name: {{ $name }}
          valueFrom: { secretKeyRef: { name: {{ $secret }}, key: {{ $stored }} } }
        {{- end }}
      {{- if or .http .innerPorts $ports.tcp $ports.udp }}
      ports:
        {{- if .http }}
        - { name: http, containerPort: 8080, protocol: TCP }
        {{- end }}
        {{- range .innerPorts }}
        - { name: inner-{{ . }}, containerPort: {{ . }}, protocol: TCP }
        {{- end }}
        {{- range $protocol, $numbers := dict "TCP" $ports.tcp "UDP" $ports.udp }}
        {{- range $numbers }}
        - { name: {{ lower $protocol }}-{{ . }}, containerPort: {{ . }}, protocol: {{ $protocol }}{{ if $hostPorts }}, hostPort: {{ . }}{{ end }} }
        {{- end }}
        {{- end }}
      {{- end }}
      {{- if .http }}
      startupProbe:                # up to 60 seconds to start
        httpGet: { path: /healthz, port: http }
        periodSeconds: 1
        timeoutSeconds: 2
        failureThreshold: 60
      livenessProbe:               # doesn't run any more: restart
        httpGet: { path: /healthz, port: http }
        periodSeconds: 10
        timeoutSeconds: 5
        failureThreshold: 3
      readinessProbe:              # can't work now: send no requests
        httpGet: { path: /readyz, port: http }
        periodSeconds: 5
        timeoutSeconds: 3
        failureThreshold: 2
      {{- else if .healthPort }}
      startupProbe:                # up to 60 seconds to start
        tcpSocket: { port: {{ .healthPort }} }
        periodSeconds: 1
        failureThreshold: 60
      livenessProbe:               # its port is closed: restart
        tcpSocket: { port: {{ .healthPort }} }
        periodSeconds: 10
        timeoutSeconds: 5
        failureThreshold: 3
      readinessProbe:
        tcpSocket: { port: {{ .healthPort }} }
        periodSeconds: 5
        timeoutSeconds: 3
        failureThreshold: 2
      {{- end }}
      {{- if .wait }}
      lifecycle:
        preStop: { sleep: { seconds: {{ .wait }} } }
      {{- end }}
      resources:                   # no limit on the processor: a copy may use what nobody else needs
        requests:
          {{- /* A call suffers when the processor is short, so programs on the servers for calls reserve all they need. */}}
          cpu: {{ ternary .size.cpu ($.Values.cpuRequest | default $.Values.platform.cpuRequest) $hostPorts | quote }}
          memory: {{ .size.memory | quote }}
          ephemeral-storage: {{ .size.tmp | quote }}
        limits:
          memory: {{ .size.memory_limit | quote }}
      volumeMounts:
        - { name: tmp, mountPath: /tmp }
        - { name: rds, mountPath: /certificates, readOnly: true }
        {{- if .certificate }}
        - { name: certificate, mountPath: /certificate, readOnly: true }   # a whole folder, so that a renewed one arrives
        {{- end }}
  volumes:
    - name: tmp
      emptyDir: { sizeLimit: {{ .size.tmp | quote }} }
    - name: rds                    # /certificates/rds.pem, Amazon's public certificates for the database
      configMap: { name: {{ $.Values.app }}-rds-certificates }
    {{- if .certificate }}
    - name: certificate
      secret: { secretName: {{ $.Values.app }}-certificate, defaultMode: 288 }   # 0440, written so that no program reads it as another number
    {{- end }}
{{- end }}

{{/* "100m" and "1.5" as thousandths of a processor. */}}
{{- define "backend.milli" -}}
{{- $text := toString . -}}
{{- if hasSuffix "m" $text }}{{ trimSuffix "m" $text }}{{ else }}{{ mulf (float64 $text) 1000 | int }}{{ end }}
{{- end }}

{{/* Everything about how a program is updated and scaled, the same for the server and the workers. */}}
{{- define "backend.scaling" -}}
{{- $ := .root -}}
{{- $own := div (mul (include "backend.milli" .size.cpu | int) .scale.cpu_percent) 100 -}}
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: {{ .name }}
  labels: {{- include "backend.labels" (list $ .component) | nindent 4 }}
  annotations: {{- include "backend.order" (list $ "1" "") | nindent 4 }}
spec:
  scaleTargetRef: { apiVersion: apps/v1, kind: Deployment, name: {{ .name }} }
  minReplicas: {{ .scale.min }}
  maxReplicas: {{ .scale.max }}
  metrics:
    - type: Resource
      resource:
        name: cpu
        target: { type: AverageValue, averageValue: {{ max $own (include "backend.milli" $.Values.platform.scaleAtCpu | int) }}m }
  behavior:
    scaleDown:                     # slowly: at most one copy less per minute, after 5 quiet minutes
      stabilizationWindowSeconds: 300
      policies:
        - { type: Pods, value: 1, periodSeconds: 60 }
---
# When a server is emptied on purpose, at most one copy goes at a time. With a single copy that one may go too,
# otherwise it would block the server from being replaced for ever.
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: {{ .name }}
  labels: {{- include "backend.labels" (list $ .component) | nindent 4 }}
  annotations: {{- include "backend.order" (list $ "1" "") | nindent 4 }}
spec:
  maxUnavailable: 1
  unhealthyPodEvictionPolicy: AlwaysAllow
  selector:
    matchLabels: {{- include "backend.selector" (list $ .component) | nindent 6 }}
{{- end }}

{{- define "backend.deploymentSpec" -}}
{{- $ := .root -}}
{{- if $.Values.paused }}
replicas: 0                        # paused
{{- else }}
# No `replicas` here: the HorizontalPodAutoscaler owns that number. With it, every sync by Argo CD would undo the scaling.
# Argo CD has no exception (ignoreDifferences) for it either: with one, a paused app would keep its 0 copies for ever.
{{- end }}
revisionHistoryLimit: 3
minReadySeconds: 5
progressDeadlineSeconds: {{ $.Values.progressDeadlineSeconds }}
{{- if eq .update "stop_first" }}
strategy: { type: Recreate }       # two copies never run at the same time. Nothing answers until the new one is ready
{{- else }}
strategy:                          # also with a single copy: the new one works before the old one goes
  type: RollingUpdate
  rollingUpdate: { maxUnavailable: 0, maxSurge: 1 }
{{- end }}
selector:
  matchLabels: {{- include "backend.selector" (list $ .component) | nindent 4 }}
template: {{- include "backend.pod" . | nindent 2 }}
{{- end }}
