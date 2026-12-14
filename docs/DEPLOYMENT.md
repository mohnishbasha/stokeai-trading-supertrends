# Super Trends deployment guide

<!-- SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 -->

This guide covers building, running, and operating Super Trends: on one machine, on a local kind cluster, and on Stoke through Flux. The design behind it is in `docs/ARCHITECTURE.md` section 10 (Build and Deployment). The two documents must agree; if they differ, the architecture is the reference and this guide is the bug.

Super Trends produces model output for research and education only. It is not investment advice. Every surface that shows a pick also shows the disclaimer, and nothing in this guide turns that off.

**How to read the commands.** Every command in a code block is one of these:

- run in CI as written (most `make` targets), so a failure shows up on the pull request;
- marked `# ci: <path>`, which names the workflow, test, or script that runs the same command in CI;
- marked `# owner, cluster only`, for commands that need the Stoke cluster or its GitOps repository, which only the owner can reach.

`tests/unit/test_deployment_doc.py` enforces this. A new command must fall into one of the three groups, or the test fails.

Every step ends with a **Verify** command. Do not move on until it passes.

## 1. Local build

Prerequisites (`make setup` runs `scripts/check-prereqs.sh`, which prints anything missing and how to install it):

| Tool | Minimum | Needed for |
|---|---|---|
| Python | 3.12 | backend |
| uv | 0.5 | Python environment and lock |
| Node.js | 22 LTS (`.nvmrc`) | UI and Pi extension build |
| Docker with buildx | 27 | images, Compose, demo |
| make, jq, git | any recent | tooling |
| kind, kubectl, helm | kind 0.24, kubectl 1.31, helm 3.16 | kind loop and charts |
| kubeconform, kustomize | current | `make helm-lint`, `make flux-validate` |
| cosign, trivy | current | image scan and signature checks |

Docker must be running, and the first build needs network access to pull the base images and the `kindest/node` image. `make setup` may print `npm warn install-scripts` lines; they are expected.

```bash
git clone https://github.com/mohnishbasha/stokeai-trading-supertrends.git && cd stokeai-trading-supertrends   # ci: .github/workflows/ci.yml
make setup
make build
```

`make build` writes the wheel to `dist/supertrends-<VERSION>-py3-none-any.whl` and the UI bundle to `ui/dist/`. For a release build, `make build-release` uses locked dependencies, with the toolchain pinned by `.python-version` and `.nvmrc`.

**Verify**

```bash
uv run supertrends --version   # ci: tests/unit/test_version.py
make check
make test
make coverage
```

`supertrends --version` prints the version and the commit. `make coverage` with Postgres takes more than ten minutes on a laptop.

## 2. Local deploy

### Compose from the built image

```bash
make image
make up
```

`make up` starts the app, Postgres, a one-shot `migrate` service, a one-shot `seed` service (fixture ingest plus one run), and the LLM mock from `deploy/compose/docker-compose.local.yml`. The API listens on `SUPERTRENDS_HOST_PORT` (default 8080). If that port is taken, run `SUPERTRENDS_HOST_PORT=18090 make up` and pass the same variable to `make smoke`.

**Verify**

```bash
make smoke
make down
```

`make smoke` is the same suite that later runs against kind and Stoke. `make down` removes the volumes.

### Demo mode (no keys, no cluster)

```bash
make demo
make demo-verify
make demo-down
```

The demo serves synthetic data on `DEMO_PORT` (default 8090) and shows a "DEMO DATA" banner on every screen. `make demo-verify` prints one PASS or FAIL line per product function and writes `demo-report/index.html` with one screenshot per screen. It needs the Playwright browser: `npx --prefix ui playwright install --with-deps chromium`.

### Native CLI against a running stack

```bash
uv run supertrends status   # ci: tests/unit/test_cli_reads.py
uv run supertrends run daily   # ci: tests/unit/test_cli_run_daily.py
uv run supertrends today   # ci: tests/unit/test_cli_reads.py
uv run supertrends healthcheck --url http://127.0.0.1:8080   # ci: tests/unit/test_cli_healthcheck.py
```

`healthcheck` exits 0 when the API is ready. `make dev` runs Postgres in Compose and the LLM mock, the API (with reload) and the UI on the host; `make dev-down` removes its database.

### Single host with systemd (no Kubernetes)

```bash
make build-release   # ci: tests/unit/test_systemd_units.py
sudo scripts/install.sh                 # ci: tests/unit/test_systemd_units.py
sudoedit /etc/supertrends/supertrends.env   # owner, cluster only
sudo systemctl restart supertrends   # owner, cluster only
systemctl list-timers supertrends-daily.timer   # owner, cluster only
```

The API runs as `supertrends.service` (it applies migrations first). `supertrends-daily.timer` starts `supertrends-daily.service` at `Mon..Fri 17:30 America/New_York`, the same schedule as the CronJob. Re-running `install.sh` upgrades the wheel and units and keeps the env file. `sudo scripts/install.sh --uninstall` removes the units and `/opt/supertrends` and keeps `/etc/supertrends` and the database. Needs Python 3.12 and a reachable Postgres. A real-host install is an owner step.

## 3. Images

```bash
make image
make image-scan IMAGE_REF=release-scan:local
```

`make image` builds the image for the local architecture as `ghcr.io/mohnishbasha/stokeai-supertrends:<VERSION>`. `make image-scan` fails on any fixed HIGH or CRITICAL finding.

Publishing is done by CI only. A push to `staging` runs `release-images.yml` and `release-chart.yml`, which publish `ghcr.io/mohnishbasha/stokeai-supertrends` and the chart `ghcr.io/mohnishbasha/charts/stokeai-supertrends`. Staging builds get a `<VERSION>-sha-<commit>` version, and a `v*` tag publishes the release version. Each image is built for linux/amd64 and linux/arm64, scanned, signed with cosign (keyless, GitHub OIDC), and carries an SBOM and provenance. The image digest and chart version are in each workflow run summary.

**Verify** (use the digest from the workflow summary)

```bash
make image-verify IMAGE_REF=ghcr.io/mohnishbasha/stokeai-supertrends@sha256:<digest>
make image-verify SIGNER_WORKFLOW=release-chart.yml IMAGE_REF=ghcr.io/mohnishbasha/charts/stokeai-supertrends@sha256:<digest>
```

## 4. Chart

The chart is in `deploy/helm/stokeai-supertrends`. Profiles:

| Profile | File | Use |
|---|---|---|
| kind | `values-kind.yaml` | local cluster, bundled Postgres, fixture provider, chart-generated secrets |
| stoke | `values-stoke.yaml` | Stoke staging and production through Flux; cluster values are patched in the GitOps repository |
| hosted | `values-hosted.yaml` | AWS: external Postgres, ALB ingress, External Secrets |

`values.schema.json` rejects unknown keys, invalid cron expressions, and literal secret values.

```bash
make helm-lint
make helm-package CHART_VERSION=1.0.0-sha-abc1234 APP_VERSION=1.0.0
make flux-validate
```

**Verify:** `make helm-lint` renders every profile and validates the output with kubeconform, then runs the schema negative tests. `make flux-validate` builds the Flux base and both overlays with kustomize and validates them with `kubeconform -strict`. It needs network access for the schemas.

## 5. kind loop

This is the full local cluster loop, starting from a clean clone (the `git clone` command in section 1). CI runs the same sequence in the `ci / kind-e2e` job.

```bash
make setup
make image
make kind-up
make kind-load
make helm-install
make helm-test
make smoke
make kind-down
```

- `make kind-up` creates the cluster `supertrends` and maps the API to host port 18080. If that port is taken, export another one for the whole session (for example `export SUPERTRENDS_HOST_PORT=18090`) before `make kind-up`, so `make smoke` uses it too.
- If your kind version's default node image does not start, pin one, for example `KIND_NODE_IMAGE=kindest/node:v1.34.0 make kind-up`.
- `make helm-install` installs release `supertrends` into namespace `supertrends` with `PROFILE=kind`. It waits up to five minutes for the migrate Job, the API, the worker, and Postgres.
- `make smoke` reads the generated API token from the `supertrends-credentials` Secret, triggers a run for the last completed session, and checks health, recommendations, the disclaimer, and the UI.

**Verify:** `make helm-test` and `make smoke` both pass. `make kind-down` deletes the cluster along with the bundled Postgres volume.

Air-gapped install (local registry, mirrored images and chart, `global.imageRegistry`):

```bash
make airgap-test
```

## 6. Stoke through Flux

Every make target that acts on StokeAI is named `stokeai-*` and listed under StokeAI in `make help`. These targets take `KUBE_CONTEXT` and `NAMESPACE` only from the command line or the environment, never the kind and production defaults of the kind loop. The old names (`deploy-stoke`, `stoke-stage-verify`, and the others) stop with the new name.

Stoke is the production cluster. It pulls Super Trends through Flux. The public repository ships `deploy/flux/`: a base (namespace, cosign-verified `OCIRepository`, `HelmRelease`) and `stage` and `prod` overlays with `REPLACE_` placeholders. The real values live only in the private Stoke GitOps repository. Promotion is a pull request there, never `helm upgrade` by hand. The agent has no route to Stoke. The owner checklist (`docs/OWNER_CHECKLIST.md`, items 4, 5, 7, and 38) lists what is still open.

Staging in one command, once `private/stoke-values.yaml` is filled in (step 2) and `develop` is merged into `staging` (step 1):

```bash
make stokeai-deploy KUBE_CONTEXT=<stoke-context> STAGE_URL=https://<stage-host> GITOPS_DIR=~/src/<stoke-gitops-clone>   # owner, cluster only; ci: tests/unit/test_deploy_stoke.py
```

`stokeai-deploy` (`scripts/deploy-stoke.sh`) runs steps 2 to 5 below and prints one line per step. Full output goes to `private/deploy-stoke.log`. The steps:

1. **Inventory.** It runs the inventory against that one context, skipped once `private/STOKE_INVENTORY.md` exists.
2. **Secrets.** It creates the two Secrets from section 7 with generated values, but only when they are missing. Values pass through 0600 temp files, never argv or the log. Export `SUPERTRENDS_MASSIVE_API_KEY` (and `SUPERTRENDS_LLM_API_KEY`) first to include them.
3. **Release.** It takes the chart version and image digest from the latest `staging` build unless `CHART_VERSION` and `IMAGE_DIGEST` are given.
4. **Bundle.** It builds the bundle with `--strict`.
5. **GitOps pull request.** It pushes a `deploy/supertrends-stage-<chart>` branch from a scratch worktree, so your clone is left as it is, opens the pull request with `gh`, and waits for the merge (`MERGE_TIMEOUT`, default 3600 s).
6. **Flux sync.** It waits for the HelmRelease.
7. **Verify.** It runs `stokeai-stage-verify`.

A rerun resumes: Secrets that exist are kept, and a bundle already on the GitOps default branch opens no new pull request. Optional settings: `GITOPS_PATH` (default `supertrends-stage`), `PROVIDER=massive`, `ROLLBACK=1`. It refuses the production namespace. Referencing `GITOPS_PATH` from the cluster's Flux Kustomization is a one-time edit in the GitOps repository, done by hand.

The same steps one at a time:

Staging, in order:

1. Merge `develop` into `staging`. CI publishes a `<VERSION>-sha-<commit>` chart and the image (section 3). Copy the chart version and image digest from the run summaries.
2. Fill in `private/stoke-values.yaml` (git-ignored; the template and a field-by-field guide are in `private/README.md`). Then generate the stage overlay:

   ```bash
   make stokeai-gitops-bundle CHART_VERSION=1.0.0-sha-abc1234 IMAGE_DIGEST=sha256:<digest>   # ci: tests/unit/test_stoke_stage.py
   ```

   This writes `private/gitops/supertrends-stage/` and lists any placeholder that is still unresolved, by name only. Use `PROVIDER=massive` once the API key Secret exists. Add `BUNDLE_ARGS=--strict` to fail while placeholders remain.
3. Create the Secrets in `supertrends-stage` (section 7).
4. Copy the directory into the GitOps repository, reference it from the cluster's Flux Kustomization, and open a pull request there.
5. After Flux reconciles:

   ```bash
   flux get helmreleases -n supertrends-stage --context <stoke-context>   # owner, cluster only
   make stokeai-stage-verify KUBE_CONTEXT=<stoke-context> STAGE_URL=https://<stage-host>   # owner, cluster only
   ```

   `stokeai-stage-verify` reconciles, waits for the HelmRelease and the API, runs `helm test`, runs the smoke suite against the stage URL, runs a daily pipeline for the last completed session, and appends PASS or FAIL per step to `private/stoke-stage-record.md`. It refuses the production namespace.

Production is the same flow with the `prod` overlay: a `v*` tag publishes the release version, and a GitOps pull request pins that chart version and the image digest in namespace `supertrends`.

**Verify:** the HelmRelease is `Ready`, and `stokeai-stage-verify` ends with "all steps passed".

### Staging on one Spark node, with Helm

This path is an interim exception to "never `helm upgrade` by hand". Use it only until the Stoke GitOps repository renders a `supertrends-stage` layer. It is for staging only and stays outside Flux:

```bash
make stokeai-deploy-spark   # owner, cluster only; ci: tests/unit/test_deploy_spark.py
```

`stokeai-deploy-spark` (`scripts/deploy-spark.sh`) prints one line per step. It passes `CHART_VERSION` to the script only when you set it on the command line or in the environment; without it the target deploys `REF` (TS-DEP-978). Full output goes to `private/deploy-spark.log`. The steps:

1. **Resolve.** It exports the chart from `REF` (default `origin/staging`, fetched first). It then looks up the digest of `sha-<commit>` on GHCR unless `IMAGE_DIGEST` is given.
2. **Install.** It runs `helm upgrade --install` into `supertrends-stage`. The values are the chart's `values-stoke.yaml` with `deploy/spark/values.yaml` on top: template narratives, the bundled Postgres, a chart-generated `supertrends-credentials`, and `supertrends-stage.openstoke.com` in `api.allowedHosts`. Metrics selectors stay off until the Stoke inventory resolves them. With `PROVIDER=alternate` (the default) it also layers `deploy/spark/values-alpaca.yaml`, so market data comes from Alpaca and fundamentals from the fixture; `PROVIDER=fixture` leaves that file out and runs on synthetic data.
3. **Helm test.**
4. **Smoke.** It runs `tests/smoke` through `kubectl port-forward` on `LOCAL_PORT` (default 18092). `SMOKE=0` skips this step.

The default node is `KUBE_CONTEXT=stoke-bundle1-1`, the platform node with the most free memory. Pass another `KUBE_CONTEXT` to pick a different node, or `NAMESPACE` to pick a different namespace. It refuses the production namespace and any provider other than `alternate` or `fixture`.

**Alpaca market data (TS-DEP-970).** The Alpaca paper key pair is in OpenBao at `stoke/applications/supertrends`, under the properties `ALPACA_PAPER_API_KEY` and `ALPACA_PAPER_API_SECRET`. The chart value `providers.alternateSecret` renders an ExternalSecret against the `openbao` ClusterSecretStore. That ExternalSecret joins the two properties into `SUPERTRENDS_ALTERNATE_API_KEY` (`KEY_ID:SECRET`) in the Secret `supertrends-alternate`, which every app pod loads. Pods wait for that Secret, so if the store refuses the key the rollout fails instead of starting unconfigured. The adapter calls the Market Data host, `https://data.alpaca.markets`. A paper trading key pair authenticates there. The trading hosts (`paper-api.`, `api.`) serve no bars, so the secret's `ALPACA_PAPER_API_ENDPOINT` is not used. Paper trading (ADR-136, section 7) stays off on staging; if the owner turns it on, it uses its own paper key pair and a host fixed in code, never this endpoint value. The chart at `REF` must include `providers.alternateSecret`; the script stops in the resolve step if it does not. Use a newer `REF`, or `PROVIDER=fixture`. Reach the API with `kubectl --context stoke-bundle1-1 -n supertrends-stage port-forward svc/supertrends 18092:8080`, or publish it on the Stoke Gateway:

```bash
make stokeai-deploy-routes   # owner, cluster only; ci: tests/unit/test_deploy_spark_routes.py
```

`stokeai-deploy-routes` (`scripts/deploy-spark-routes.sh`) applies two objects with kubectl, outside the Helm release, so `stokeai-deploy-spark` leaves them in place: an HTTPRoute on `gateway/stoke-gw` for `ROUTE_HOST` (default `supertrends-stage.openstoke.com`, covered by the Gateway's wildcard certificate), and the NetworkPolicy `supertrends-api-from-gateway`, which lets the Envoy proxy namespace (`envoy-gateway-system`) reach the API on 8080. It waits for the Gateway to accept the route, then checks `/healthz` and `/api/v1/status` over HTTPS (`VERIFY=0` skips the checks). The `*.openstoke.com` names resolve to a tailnet address, so the host is reachable only from the tailnet. A 421 answer means the host is missing from `api.allowedHosts` in `deploy/spark/values.yaml`; add it and rerun `make stokeai-deploy-spark`. Remove it with `helm --kube-context stoke-bundle1-1 -n supertrends-stage uninstall supertrends`, then delete the namespace (which also removes the route and its NetworkPolicy), which also deletes the Postgres volume.

**Every gateway serves the host (TS-DEP-971).** The tailnet entry point spreads `*.openstoke.com` across the `stoke-gw` Gateways on bundle1-1, bundle2-1 and bundle3-1, so a route on bundle1-1 alone answers 404 `route_not_found` on the requests that land elsewhere. The clusters share services through Cilium ClusterMesh, so the target also:
- annotates `svc/supertrends` on bundle1-1 as a shared global service (`service.cilium.io/global: "true"`, `service.cilium.io/shared: "true"`). `deploy/spark/values.yaml` sets the same annotations through the chart's `service.annotations`, so a redeploy keeps them;
- applies, on each context in `MIRROR_CONTEXTS` (default `stoke-bundle2-1 stoke-bundle3-1`), the `supertrends-stage` namespace, a selector-less `supertrends` Service with `shared: "false"` (it only consumes the bundle1-1 endpoints), and the same HTTPRoute.
- lets the mirror gateways through the `supertrends-api-from-gateway` NetworkPolicy (TS-DEP-974). The clusters run Cilium with `policy-default-local-cluster`, so a bare `namespaceSelector` on `envoy-gateway-system` matches only bundle1-1's Envoy pods, and requests that land on bundle2-1 or bundle3-1 answer 503 (Hubble shows `Policy denied DROPPED`). A second peer adds a `podSelector` on the `io.cilium.k8s.policy.cluster` label (`operator: Exists`), so it matches the gateway pods of every mesh cluster.

This is the pattern the other single-node apps on the clusters use (for example `mr-audio-smith`, which has no NetworkPolicy and so needs no extra peer). `MIRROR_CONTEXTS=""` serves the host from the home node only. To remove a mirror, delete the `supertrends-stage` namespace on that context.

### Production on one Spark node, with Helm (ADR-135)

Until the GitOps path is unblocked, production is installed the same way as Spark staging, but only from the signed release:

```bash
make stokeai-deploy-spark CHART_VERSION=1.0.0   # first, the same signed release on staging; owner, cluster only; ci: tests/unit/test_deploy_spark.py
make stokeai-deploy-prod CHART_VERSION=1.0.0 CONFIRM_PRODUCTION=supertrends   # owner, cluster only; ci: tests/unit/test_deploy_spark.py
make stokeai-deploy-prod-routes CONFIRM_PRODUCTION=supertrends   # owner, cluster only; ci: tests/unit/test_deploy_spark_routes.py
```

The first command pulls `oci://ghcr.io/mohnishbasha/charts/stokeai-supertrends` at `CHART_VERSION` and resolves the digest of `ghcr.io/mohnishbasha/stokeai-supertrends:<CHART_VERSION>`. It checks both with `cosign verify` against the release workflows at tag `v<CHART_VERSION>`, and stops in the resolve step if either signature is missing. Then it installs into `supertrends` on `stoke-bundle1-1` (staging's values plus `deploy/spark/values-prod.yaml`) and runs `helm test` and the smoke suite. Market data is Alpaca from OpenBao, as on staging. The log is `private/deploy-prod.log`. The second command publishes `https://supertrends.openstoke.com` on every gateway (TS-DEP-971 pattern) and checks it.

Both refuse to run without `CONFIRM_PRODUCTION=supertrends`. `CHART_VERSION` must be a plain release (`1.0.0`, not `1.0.1-dev-sha-…`). To upgrade or roll back, run the first command again with the other version. After the first deploy, confirm that the first scheduled CronJob run reaches `published` on `/api/v1/runs`.

### LiteLLM: MCP gateway and narratives (ADR-137)

LiteLLM runs on the same cluster (`default` namespace, `litellm:4000`, `https://llm.openstoke.com`). Super Trends uses it two ways. Both are owner, cluster only, and off until you run them.

**1. Register the MCP server with LiteLLM.** The server is already enabled: Streamable HTTP at `/mcp` on the API with the bearer token, and stdio through `supertrends mcp`.

```bash
make stokeai-register-litellm DRY_RUN=1   # ci: tests/unit/test_litellm.py (prints the plan, calls nothing)
make stokeai-register-litellm             # owner, cluster only; ci: tests/unit/test_litellm.py
```

It reads the LiteLLM admin key (Secret `litellm-master-key` in `default`) and the Super Trends token (`supertrends-credentials`) at run time, sends them to curl on stdin only, creates or updates the server `supertrends_stage` (production: `NAMESPACE=supertrends CONFIRM_PRODUCTION=supertrends`, server `supertrends_prod`) with `POST` or `PUT /v1/mcp/server`, then lists the tools through `https://llm.openstoke.com/supertrends_stage/mcp` and expects seven. Rerun it after the API token changes. The admin key is read from the Secret's `master-key` field; if yours differs, pass `LITELLM_KEY_FIELD=<key name>` (`kubectl -n default describe secret litellm-master-key` lists key names, not values). The upstream URL is the in-cluster Service, `http://supertrends.supertrends-stage.svc.cluster.local:8080/mcp`; the chart already allows that Host, and the NetworkPolicy must admit the LiteLLM pods, which `deploy/spark/values-litellm.yaml` does. So install with `LITELLM=mcp` (MCP only: no model, no key Secret, narratives stay on templates) or `LITELLM=1` (below) before the check can pass:

```bash
make stokeai-deploy-spark LITELLM=mcp                  # owner, cluster only; ci: tests/unit/test_litellm.py
make stokeai-register-litellm                          # owner, cluster only
```

Keep passing `LITELLM=mcp` (or `LITELLM=1`) on later deploys; a deploy without it removes the peer.

**Connect a client through LiteLLM.** Create a LiteLLM virtual key for the client (LiteLLM UI or `/key/generate`; scope it to the `supertrends_stage` MCP server). Then point the client at `https://llm.openstoke.com/supertrends_stage/mcp` with the header `x-litellm-api-key: Bearer <virtual key>`. Tool names get the server alias as a prefix, for example `supertrends_stage-supertrends_recommend`. Snippets for Claude Code, Goose and OpenCode are in `integrations/*/README.md`. The direct entries (`supertrends-http`) keep working.

**2. Narratives through LiteLLM.** Without it, cards say "Template text (the language model was unavailable...)". To turn it on:

1. Find the model name LiteLLM serves, then create a virtual key limited to that model and store it in the Secret `supertrends-litellm`. The target reads the LiteLLM admin key from its Secret, proves the new key with a one-token chat call, and never prints either key. An existing Secret is kept unless `ROTATE=1`; then the old key is deleted in LiteLLM. Staging uses `qwen38-flash-next` (2026-12-12).

Prod adds `NAMESPACE=supertrends CONFIRM_PRODUCTION=supertrends`; `ROTATE=1` replaces the key; `DRY_RUN=1` prints the steps.

```bash
make stokeai-litellm-models MATCH=qwen                       # owner, cluster only; ci: tests/unit/test_litellm_key.py
make stokeai-litellm-key LLM_MODEL=qwen38-flash-next          # owner, cluster only; ci: tests/unit/test_litellm_key.py
```

2. Or by hand: create the key in the LiteLLM UI and store it without putting it in argv or shell history:

```bash
read -rs LLM_KEY && printf '%s' "$LLM_KEY" | kubectl --context stoke-bundle1-1 -n supertrends-stage create secret generic supertrends-litellm --from-file=SUPERTRENDS_LLM_API_KEY=/dev/stdin; unset LLM_KEY   # owner, cluster only
```

3. Install with the layer:

```bash
make stokeai-deploy-spark LITELLM=1 LLM_MODEL=<model>   # owner, cluster only; ci: tests/unit/test_litellm.py
```

`LITELLM=1` adds `deploy/spark/values-litellm.yaml` after the Alpaca layer: `llm.narrativeProvider=openai_compatible`, `llm.baseUrl=http://litellm.default.svc.cluster.local:4000/v1`, egress to the LiteLLM pods on 4000, ingress from them to the API, and the key from the Secret `supertrends-litellm` (`llm.apiKeySecret`). `LLM_MODEL` is required with `LITELLM=1` and is passed as `llm.model`. The install stops early if the Secret is missing. Omit `LITELLM=1` on the next deploy and narratives return to templates. A model failure never fails a run: the writer falls back to the template (section 11, "LLM gateway down"). The layer also sets `llm.review: true` (`SUPERTRENDS_MODEL_REVIEW`, ADR-138): after each publish the same model writes advisory pick and run reviews, and at most weekly suggested `config/scoring.yaml` changes, shown on the ticker, Runs and Track record pages. Reviews run after publish, never fail a run, and never change scores, picks or orders; nothing writes `config/scoring.yaml`. Set `llm.review: false` in a values override to keep LLM narratives without reviews. The layer also sets `llm.disableThinking: true` (`SUPERTRENDS_LLM_DISABLE_THINKING`): Qwen3 models such as `qwen38-flash-next` reason before answering and otherwise spend the whole narrative token cap doing so, which leaves an empty reply and a template narrative ("Template text" on the ticker page). Set it to `false` for a model that does not accept `chat_template_kwargs`.

## 7. Secrets

No secret value ever goes into git, values files, logs, or this repository. On kind, the chart generates the Postgres password and the API token (`supertrends-credentials`), so there is nothing to create.

On Stoke, the owner creates two Secrets once per namespace (`supertrends-stage`, then `supertrends`), or enables the External Secrets component (`externalSecrets.enabled`) if the cluster has a secret store:

```bash
kubectl -n supertrends-stage create secret generic supertrends-postgres --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 24)"   # owner, cluster only
kubectl -n supertrends-stage create secret generic supertrends-secrets --from-literal=SUPERTRENDS_API_TOKEN="$(openssl rand -hex 32)" --from-literal=SUPERTRENDS_MASSIVE_API_KEY="<key>" --from-literal=SUPERTRENDS_LLM_API_KEY="" --from-literal=SUPERTRENDS_DATABASE_URL="postgresql+psycopg://supertrends:<same password>@supertrends-postgres:5432/supertrends"   # owner, cluster only
```

**Verify** (prints key names, not values):

```bash
kubectl -n supertrends-stage get secret supertrends-secrets -o jsonpath='{.data}' --context <stoke-context> | jq 'keys'   # owner, cluster only
```

**API token from OpenBao on Spark (ADR-141).** `make stokeai-deploy-spark` layers `deploy/spark/values-api-token.yaml` by default (`API_TOKEN=openbao`). The chart's ExternalSecret syncs the property `SUPERTRENDS_API_TOKEN` at `stoke/applications/supertrends` (production: `SUPERTRENDS_PROD_API_TOKEN`) into the Secret `supertrends-api-token`, which app pods load after `supertrends-credentials`, so it replaces the generated token. Pods wait for that Secret, so a missing property fails the rollout. The smoke step, `make stokeai-register-litellm`, `stokeai-stage-verify` and `stokeai-perf-verify` read `supertrends-api-token` when it exists. `API_TOKEN=generated` keeps the chart's token (needed for a chart older than `secrets.apiTokenSecret`). Add the token without showing it, with `patch` so the Alpaca keys at the same path stay:

```bash
openssl rand -hex 32 | tr -d '\n' | bao kv patch -mount=stoke applications/supertrends SUPERTRENDS_API_TOKEN=-   # owner, cluster only
```

To rotate it, patch a new value, then force a sync and restart (the ExternalSecret refreshes hourly), and run `make stokeai-register-litellm` again so LiteLLM's MCP upstream gets the new token:

```bash
kubectl -n supertrends-stage annotate externalsecret supertrends-api-token force-sync="$(date +%s)" --overwrite   # owner, cluster only
kubectl -n supertrends-stage rollout restart deploy/supertrends deploy/supertrends-worker   # owner, cluster only
```

To rotate the API token otherwise, update the Secret and restart the API Deployment. To rotate the database password, change it in Postgres first, then update both Secrets.

### Paper trading on Alpaca (opt-in, ADR-136)

Paper trading is off in every profile. Turn it on only after reading `docs/RISK_AND_TRADING.md`. Orders go only to the Alpaca paper host `paper-api.alpaca.markets`, which is fixed in code; no value, env var or Secret can point them at a live account. The trades are simulated, and no real money is involved.

1. In the Alpaca dashboard, switch to the paper account and create a key pair for trading. Keep it separate from the market-data key (`SUPERTRENDS_ALTERNATE_API_KEY`), so either can be revoked alone.
2. Store the pair in its own Secret. The keys never go in values files, the UI or the database:

```bash
kubectl -n supertrends-stage create secret generic supertrends-paper-trading --from-literal=SUPERTRENDS_ALPACA_TRADING_KEY_ID="<paper key id>" --from-literal=SUPERTRENDS_ALPACA_TRADING_SECRET_KEY="<paper secret key>"   # owner, cluster only
```

3. Set `trading.enabled: true` and `trading.existingSecret: supertrends-paper-trading` in the environment's values, then upgrade the release. Instead of steps 1 to 3 the chart can sync the pair from a secret manager with `trading.externalSecret` (`remoteKey`, `keyIdProperty`, `secretProperty`).

On Spark, `make stokeai-deploy-spark TRADING=1` layers `deploy/spark/values-trading.yaml`: the paper pair already in OpenBao at `stoke/applications/supertrends` (`ALPACA_PAPER_API_KEY`, `ALPACA_PAPER_API_SECRET`, the same pair as market data) is synced into `supertrends-paper-trading`, so steps 1 and 2 are not needed. `TRADING_SECRET=<name>` uses a separate Secret made by hand instead, checked before install. Pass `TRADING=1` on every later deploy, or trading goes back off. The other `trading.*` values are the rules; their defaults match `docs/RISK_AND_TRADING.md`, and the values schema refuses a base URL or an inline key.
4. Check the gate. The Trades page and `GET /api/v1/trading/status` report `off`, `key_missing` or `on`:

```bash
kubectl -n supertrends-stage exec deploy/supertrends --context <stoke-context> -- supertrends trades status   # owner, cluster only
```

To stop new orders (the kill switch), set `trading.enabled: false` and upgrade (on Spark, deploy without `TRADING=1`). Open paper positions stay as they are; to close them, run `supertrends trades close --all --yes` with the key pair still set. After the drawdown breaker trips, `supertrends trades reset-breaker --yes` lets new entries through again. For local use, set the same variables in `.env` (see `.env.example`).

## 8. Upgrades

An upgrade runs the `migrate` pre-upgrade hook Job first, then rolls out the new pods. Migrations are backward compatible, so the previous release still runs on the new schema; this is what makes rollback safe.

On kind, CI upgrades from the previous git ref to the current one, runs smoke, rolls back, and runs smoke again (`kind-upgrade.yml`):

```bash
make helm-upgrade-test
```

`PREV_REF` picks the starting point (default: the newest `sprint-*-complete` tag).

On Stoke, an upgrade is a GitOps pull request that changes the chart version in `patch-ocirepository.yaml` and `image.digest` in `patch-helmrelease.yaml`. Rerunning `make stokeai-gitops-bundle` with the new values produces both files.

**Verify**

```bash
helm history supertrends -n supertrends-stage --kube-context <stoke-context>   # owner, cluster only
make stokeai-stage-verify KUBE_CONTEXT=<stoke-context> STAGE_URL=https://<stage-host>   # owner, cluster only
```

## 9. Rollback

The normal rollback is to revert the GitOps pull request and let Flux reconcile. For an emergency rollback, stop Flux first so it does not immediately reapply the bad version:

```bash
flux suspend helmrelease supertrends -n supertrends --context <stoke-context>   # owner, cluster only
helm rollback supertrends <revision> -n supertrends --wait --kube-context <stoke-context>   # owner, cluster only
flux resume helmrelease supertrends -n supertrends --context <stoke-context>   # owner, cluster only
```

Resume Flux only after the fix is in git. Rollback never downgrades the schema (section 8). The rolled-back pods report Ready on the newer schema (`/readyz` returns `"migrations": "ahead"` and the API logs `schema_ahead`), and reverting to an older chart with an upgrade skips its migrate step for the same reason (ARCHITECTURE ADR-133). Releases built before ADR-133 (sprint-8-complete and older) report `migrations_behind` on a newer schema: rolling back to one across a migration stalls the rollout with the newer pods still serving, so roll forward instead.

**Verify** (staging drill: needs two Helm revisions; suspend, roll back, smoke, resume):

```bash
make stokeai-stage-verify KUBE_CONTEXT=<stoke-context> STAGE_URL=https://<stage-host> ROLLBACK=1   # owner, cluster only
```

`make helm-upgrade-test` (section 8) runs the same rollback on kind in CI.

## 10. Backup and restore

`supertrends db backup` writes a custom-format `pg_dump` archive with file mode 0600. The connection comes from `SUPERTRENDS_DATABASE_URL` and is passed to `pg_dump` through the `PG*` environment variables, never on the command line. The image does not include `pg_dump`. Run the backup from a machine with PostgreSQL client 17 or newer, or from a `postgres:17` container.

On Stoke, first reach the database from your machine:

```bash
kubectl -n supertrends port-forward svc/supertrends-postgres 5432:5432 --context <stoke-context>   # owner, cluster only
```

Back up, then restore into a new database:

```bash
uv run supertrends db backup --out backup.dump   # ci: tests/integration/test_retention_backup.py
createdb -h localhost -U supertrends supertrends_restored   # ci: tests/integration/test_retention_backup.py
pg_restore --no-owner --exit-on-error -h localhost -U supertrends -d supertrends_restored backup.dump   # ci: tests/integration/test_retention_backup.py
```

To restore over a live database, first stop the API, the worker, and the CronJob (scale the Deployments to 0, suspend the CronJob), and add `--clean --if-exists`. The append-only triggers are part of the dump and come back with it.

**Verify:** point the CLI at the restored database. `supertrends db migrate` must report the head revision and apply nothing, and `supertrends today` must show the same picks as before.

```bash
uv run supertrends db migrate   # ci: tests/unit/test_cli_db.py
uv run supertrends db prune --dry-run   # ci: tests/unit/test_backup_retention.py
```

Retention runs after each daily run. It deletes intraday bars older than 90 days, but never rows a published pick's evidence depends on. `db prune --dry-run` shows what it would delete.

## 11. Troubleshooting

Start with `supertrends status`, which shows the version, the latest run, data freshness, and provider and LLM health. In a cluster, read the pod logs:

```bash
uv run supertrends status   # ci: tests/unit/test_cli_reads.py
kubectl -n supertrends logs deploy/supertrends-worker --context <stoke-context> --tail=200   # owner, cluster only
```

### Provider rate limits

- **Symptom:** runs are slow or fail on ingest, `supertrends_provider_rate_limited_total` rises, or the `SuperTrendsProviderErrorRate` alert fires.
- **Cause:** `SUPERTRENDS_PROVIDER_RATE_PER_MIN` is higher than the purchased market data plan allows. The client retries 429 and 5xx responses with exponential backoff and jitter, then records an ingest error for that ticker and moves on.
- **Fix:** set `SUPERTRENDS_PROVIDER_RATE_PER_MIN` (the `providers.ratePerMinute` value) to the plan's limit and let the next run catch up. A ticker whose daily bars still fail is recorded as an ingest error and, without a current bar, is excluded from scoring as `stale`, with the reason shown.

### Stale data

- **Symptom:** tickers are excluded with quality `stale`, the `SuperTrendsDataStale` alert fires, or `status` shows an old freshness date.
- **Cause:** the latest daily bar is older than the last completed XNYS session. Holidays and weekends never make data stale. The usual causes are a provider outage, an expired API key, or a CronJob that did not run (see "CronJob time zone").
- **Fix:** check the provider key Secret and the provider's status, then run `supertrends ingest` and `supertrends run daily --date <session>` for the missed session. A second run for a date that already has a published run supersedes it (the older run keeps its history, marked superseded).

### LLM gateway down

- **Symptom:** narratives show source `template` instead of `llm`, `supertrends_narrative_total{source="template"}` rises, or the `SuperTrendsNarrativeFallbackHigh` alert fires.
- **Effect:** none on the picks. Scoring, ranking, and selection never use LLM output. When the gateway fails, the writer falls back to the deterministic template narrative, and the run still publishes.
- **Fix:** with the LiteLLM layer (section 6), also check that the model named by `LLM_MODEL` exists in LiteLLM and that the key in `supertrends-litellm` may use it. Check `SUPERTRENDS_LLM_BASE_URL`, `SUPERTRENDS_LLM_MODEL`, and the `SUPERTRENDS_LLM_API_KEY` Secret, and confirm the gateway is reachable from the namespace (the NetworkPolicy egress rules). `make narrative-eval` checks a live gateway from a workstation.

### CronJob time zone

- **Symptom:** the daily run fires at the wrong hour, or not at all after a daylight saving change.
- **Cause:** the schedule is `dailyRun.schedule: "30 17 * * 1-5"` in `dailyRun.timeZone: America/New_York`, which is 17:30 New York time on weekdays, after the close. `spec.timeZone` needs Kubernetes 1.27 or newer; an older cluster ignores it and runs the schedule in UTC, so 17:30 UTC fires before the New York close and the run exits 3 with `session_not_complete`.
- **Fix:** keep the time zone set and the schedule in New York time. Do not convert the schedule to UTC, because UTC does not follow daylight saving. The schema rejects an invalid cron expression. The CronJob also fires on exchange holidays; that run ends as `market_closed` with exit 0 and publishes nothing.

```bash
kubectl -n supertrends get cronjob supertrends-daily-run -o jsonpath='{.spec.schedule} {.spec.timeZone}' --context <stoke-context>   # owner, cluster only
```
