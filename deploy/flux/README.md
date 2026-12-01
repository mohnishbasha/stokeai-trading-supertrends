# Flux manifests for Super Trends

Pull-based deployment of the signed Helm chart and image (ARCHITECTURE section 10.6, ADR-115). CI never holds cluster credentials. Everything here is safe to publish: it carries no secret values, hostnames, or cluster identifiers. Real values live in the Stoke GitOps repository.

```
deploy/flux/
  base/                      Namespace, OCIRepository (cosign verified), HelmRelease
  overlays/stage/            namespace supertrends-stage, chart pinned to one sha- tag
  overlays/prod/             namespace supertrends, chart pinned to a released version
  components/external-secrets/   optional ExternalSecret objects
```

Validate locally: `make flux-validate` (needs `kustomize` and `kubeconform`, and network for the CRD schemas).

## What to replace

| Placeholder | Where | Fill from |
|---|---|---|
| `REPLACE_WITH_SHA_CHART_VERSION` | `overlays/stage/patch-ocirepository.yaml` | chart version of the `staging` push, such as `1.0.0-sha-abc1234` |
| `semver: "1.0.0"` | `overlays/prod/patch-ocirepository.yaml` | the released chart version |
| `sha256:REPLACE_WITH_RELEASE_DIGEST` | both `patch-helmrelease.yaml` files | image digest from the release workflow summary |
| `REPLACE_FROM_STOKE_INVENTORY` | `base/helmrelease.yaml` (`llm.baseUrl`, `llm.model`) | `private/STOKE_INVENTORY.md` |
| `replace-from-stoke-inventory`, `REPLACE_WITH_REMOTE_KEY_*` | External Secrets component | secret store name and remote keys, if used |

Stage uses an exact tag because `sha-` prereleases do not sort by time, so a semver range cannot select the newest one. Prod uses an exact version so promotion is a reviewed change.

The Stoke Flux version is not known until the owner runs `scripts/stoke-inventory.sh`. The manifests use `source.toolkit.fluxcd.io/v1` and `helm.toolkit.fluxcd.io/v2`. Confirm the cluster serves both before the first sync.

## Use from the Stoke GitOps repository

Option A, reference this repository (the overlay is applied as is, then patched):

```yaml
apiVersion: source.toolkit.fluxcd.io/v1
kind: GitRepository
metadata: { name: stokeai-supertrends, namespace: flux-system }
spec:
  interval: 10m
  url: https://github.com/mohnishbasha/stokeai-trading-supertrends
  ref: { tag: v1.0.0 }
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata: { name: supertrends-prod, namespace: flux-system }
spec:
  interval: 10m
  prune: true
  sourceRef: { kind: GitRepository, name: stokeai-supertrends }
  path: ./deploy/flux/overlays/prod
  patches:
    - target: { kind: HelmRelease, name: supertrends }
      patch: |
        - op: replace
          path: /spec/values/image/digest
          value: sha256:<digest>
        - op: replace
          path: /spec/values/llm/baseUrl
          value: <gateway url>
        - op: replace
          path: /spec/values/llm/model
          value: <model>
```

Option B, copy `deploy/flux/` into the Stoke repository and edit the placeholders in place. Re-copy when a release changes the base.

## Secrets

No Secret values are in git. The HelmRelease expects two Secrets in each namespace, created by the owner (commands in ARCHITECTURE section 10.6): `supertrends-secrets` and `supertrends-postgres`. The inventory decides how they get there.

- Plain Secrets created by the owner with `kubectl create secret` (default, nothing to add).
- External Secrets: add `components: [../../components/external-secrets]` to the overlay and replace the store name and remote keys.
- SOPS: encrypt the two Secret manifests with the cluster's age key in the Stoke GitOps repository, add them to that repository's Kustomization, and set `decryption: { provider: sops, secretRef: { name: <age key secret> } }` on the Flux Kustomization. The encrypted files never enter this repository.

## Promotion and rollback

Promotion: open a pull request to the Stoke GitOps repository that changes the chart version and the image digest in the overlay. Flux verifies the chart signature, installs, runs the Helm tests, and rolls back on a failed upgrade.

Rollback: revert that pull request. In an emergency:

```bash
flux suspend helmrelease supertrends -n supertrends
helm rollback supertrends <revision> -n supertrends --wait
# fix forward in git, then
flux resume helmrelease supertrends -n supertrends
```

Check state with `flux get helmrelease supertrends -n supertrends` and `helm history supertrends -n supertrends`.
