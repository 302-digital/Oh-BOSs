#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
kube_version="${KUBE_VERSION:-1.32.0}"
checked=0
failed=0

while IFS= read -r file; do
    dir="$(dirname "$file")"
    if grep -qE '^kind: Component' "$file"; then
        continue
    fi
    if grep -qE 'https?://|\?ref=' "$file"; then
        echo "skip ${dir#"$root"/}: remote resources"
        continue
    fi
    echo "== ${dir#"$root"/}"
    checked=$((checked + 1))
    if ! kubectl kustomize "$dir" | kubeconform -strict -ignore-missing-schemas -summary \
        -kubernetes-version "$kube_version"; then
        failed=1
    fi
done < <(find "$root/deploy/k8s" -name kustomization.yaml | sort)

if [ "$checked" -eq 0 ]; then
    echo "no kustomizations found" >&2
    exit 1
fi
exit "$failed"
