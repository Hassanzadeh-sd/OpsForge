{{- define "opsforge.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "opsforge.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name (include "opsforge.name" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "opsforge.namespace" -}}
{{- default .Release.Namespace .Values.namespaceOverride -}}
{{- end -}}

{{- define "opsforge.labels" -}}
app.kubernetes.io/name: {{ include "opsforge.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "opsforge.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "opsforge.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{- define "opsforge.image" -}}
{{- printf "%s:%s" .Values.image.repository (.Values.image.tag | default .Chart.AppVersion) -}}
{{- end -}}

{{- define "opsforge.runtimeClaim" -}}
{{- default (printf "%s-runtime" (include "opsforge.fullname" .)) .Values.persistence.existingClaim -}}
{{- end -}}

{{- define "opsforge.envFrom" -}}
- configMapRef:
    name: {{ include "opsforge.fullname" . }}-config
- secretRef:
    name: {{ .Values.secrets.oauth }}
    optional: true
{{- end -}}

{{- define "opsforge.volumeMounts" -}}
- name: runtime-store
  mountPath: /var/lib/opsforge
- name: private-algorithms
  mountPath: /var/lib/opsforge-custom
  readOnly: true
- name: runtime-tmp
  mountPath: /tmp
{{- end -}}

{{- define "opsforge.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: ["ALL"]
{{- end -}}

{{- define "opsforge.volumePermissionInitContainers" -}}
{{- if and .Values.persistence.enabled .Values.persistence.volumePermissions.enabled }}
initContainers:
  - name: runtime-store-permissions
    image: {{ include "opsforge.image" . | quote }}
    imagePullPolicy: {{ .Values.image.pullPolicy }}
    command: ["sh", "-ec"]
    args:
      - |
        chown -R {{ .Values.persistence.volumePermissions.runAsUser }}:{{ .Values.persistence.volumePermissions.runAsGroup }} /var/lib/opsforge || \
          echo "WARNING: storage backend rejected chown; the application will verify write access"
        chmod -R u+rwX,g+rwX /var/lib/opsforge || \
          echo "WARNING: storage backend rejected chmod; the application will verify write access"
    securityContext:
      runAsNonRoot: false
      runAsUser: 0
      runAsGroup: 0
      allowPrivilegeEscalation: false
      readOnlyRootFilesystem: true
      capabilities:
        drop: ["ALL"]
    volumeMounts:
      - name: runtime-store
        mountPath: /var/lib/opsforge
{{- end -}}
{{- end -}}
