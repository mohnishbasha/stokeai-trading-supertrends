# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
#
# Shape and targets from ARCHITECTURE section 10.2. Targets that need a later sprint
# print "not available until Sprint N" and exit 0; each sprint restores its recipe verbatim.

SHELL := /bin/bash
GH_OWNER ?= mohnishbasha
VERSION  := $(shell tr -d '[:space:]' < VERSION)
COMMIT   := $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)
CREATED  := $(shell date -u +%Y-%m-%dT%H:%M:%SZ)
REGISTRY ?= ghcr.io
IMAGE    ?= $(REGISTRY)/$(GH_OWNER)/stokeai-supertrends
# Tag pushed by image-push. Never "latest" (ARCHITECTURE section 10.5).
TAG      ?= sha-$(COMMIT)
CHART    := deploy/helm/stokeai-supertrends
CHART_REPO ?= oci://$(REGISTRY)/$(GH_OWNER)/charts
# Chart and app version for helm-package and helm-push; default to Chart.yaml (ADR-113).
CHART_VERSION ?= $(shell sed -n 's/^version: *//p' $(CHART)/Chart.yaml | tr -d '"')
# CHART_VERSION only when the caller set it (command line or environment), never the Chart.yaml
# default: deploy-spark.sh treats any value as release mode (TS-DEP-978).
GIVEN_CHART_VERSION = $(if $(filter command line environment environment override,$(origin CHART_VERSION)),$(CHART_VERSION))
APP_VERSION   ?=
DIST     ?= dist
# Reference to scan or verify (tag or, preferably, digest), and the workflow that signed it.
IMAGE_REF ?=
SIGNER_WORKFLOW ?= release-images.yml
SCAN_PLATFORM ?=
KIND_CLUSTER ?= supertrends
RELEASE  ?= supertrends
NAMESPACE ?= supertrends
PROFILE  ?= kind
# Host port that reaches the API: Compose publishes it, and kind maps NodePort 30080 to it
# (deploy/kind/cluster.yaml). 8080 is the Compose default; the kind default is 18080.
KIND_HOST_PORT := $(or $(SUPERTRENDS_HOST_PORT),18080)
# Optional: override the pinned node image (for a local kind older than the pinned image needs).
KIND_NODE_IMAGE ?=
# helm and kubectl must never act on a cluster other than the one kind-up created.
KUBE_CONTEXT ?= $(if $(filter kind,$(PROFILE)),kind-$(KIND_CLUSTER))
HELM_CTX := $(if $(KUBE_CONTEXT),--kube-context $(KUBE_CONTEXT))
# StokeAI targets take KUBE_CONTEXT and NAMESPACE only from the command line or the environment,
# never the kind and production defaults above.
STOKE_CONTEXT = $(if $(filter command environment,$(origin KUBE_CONTEXT)),$(KUBE_CONTEXT))
STOKE_NAMESPACE = $(if $(filter command environment,$(origin NAMESPACE)),$(NAMESPACE))
SMOKE_BASE_URL ?= http://localhost:$(or $(SUPERTRENDS_HOST_PORT),8080)
# Host port of the demo API (make demo); separate from make up, so both can run at once.
DEMO_PORT ?= 8090
DEMO_COMPOSE := docker compose -f deploy/compose/docker-compose.demo.yml
PLATFORMS ?= linux/amd64,linux/arm64
BUILD_ARGS := --build-arg VERSION=$(VERSION) --build-arg COMMIT=$(COMMIT) --build-arg CREATED=$(CREATED)

# Compose files reference ${IMAGE}:${VERSION} and ${DEMO_PORT}.
export IMAGE VERSION DEMO_PORT

.DEFAULT_GOAL := help
.PHONY: help setup build build-release check test coverage narrative-eval dev dev-down up down smoke e2e demo demo-verify demo-down run-daily openapi harness-validate harness-smoke \
        version-sync image image-multiarch image-push image-scan image-verify \
        obs-check helm-lint flux-validate helm-package helm-push kind-up kind-load helm-install helm-test helm-uninstall kind-down helm-upgrade-test airgap-test \
        stokeai-deploy stokeai-deploy-spark stokeai-deploy-routes stokeai-deploy-prod stokeai-deploy-prod-routes stokeai-register-litellm stokeai-litellm-models stokeai-litellm-key stokeai-gitops-bundle stokeai-stage-verify stokeai-perf-verify \
        deploy-stoke deploy-spark stoke-gitops-bundle stoke-stage-verify stoke-perf-verify

help: ## Show this help
	@echo "Usage: make <target> [VAR=value]"
	@awk -F':.*## ' '/^##@ /{printf "\n%s\n", substr($$0, 5); next} /^[a-z][a-z0-9-]*:.*## /{printf "  %-22s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

##@ Build and check
setup: ## Check prerequisites and install dependencies
	@./scripts/check-prereqs.sh
	uv sync --locked
	npm --prefix ui ci
	npm --prefix integrations/pi ci

build: ## Build the UI and the Python wheel
	npm --prefix ui run build
	npm --prefix integrations/pi run build
	uv build --wheel

build-release: ## Reproducible release build (locked, clean)
	rm -rf dist ui/dist integrations/pi/dist
	npm --prefix ui ci && npm --prefix ui run build
	npm --prefix integrations/pi ci && npm --prefix integrations/pi run build
	uv sync --locked --no-dev && uv build --wheel

check: ## Lint, format check, type-check (Python and TypeScript)
	uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src
	npm --prefix ui run lint && npm --prefix ui run type-check
	npm --prefix integrations/pi run lint && npm --prefix integrations/pi run type-check
	./ui/scripts/generate-api-client.sh --check
	./scripts/check-versions.sh

test: ## Unit tests
	uv run pytest tests/unit tests/golden tests/narrative_eval -q
	npm --prefix ui run test -- --run
	npm --prefix integrations/pi run test -- --run

coverage: ## Coverage with thresholds
	uv run pytest tests/unit tests/golden tests/narrative_eval tests/integration --cov=src/supertrends --cov-report=term --cov-report=xml
	npm --prefix ui run test -- --run --coverage
	npm --prefix integrations/pi run test -- --run --coverage
	uv run python scripts/check_coverage.py .coverage-thresholds.toml

narrative-eval: ## Live narrative evaluation against SUPERTRENDS_LLM_BASE_URL and SUPERTRENDS_LLM_MODEL
	uv run python -m supertrends.narrative.evaluation $(NARRATIVE_EVAL_ARGS)

##@ Run locally
dev: ## Native dev: Postgres in Compose, LLM mock, API (reload) and UI on the host
	./scripts/dev.sh

dev-down: ## Stop the make dev Postgres and remove its volume
	docker compose -f deploy/compose/docker-compose.dev.yml down -v

up: ## Run the built image with Compose
	docker compose -f deploy/compose/docker-compose.local.yml up -d --wait

down: ## Stop Compose and remove volumes
	docker compose -f deploy/compose/docker-compose.local.yml down -v

# The write token reaches pytest through the environment only. When SMOKE_BASE_URL points at the
# kind host port, the token is read from the Secret the chart generated (scripts/smoke-token.sh).
SMOKE_KIND_ENV := $(if $(filter $(KIND_HOST_PORT),$(lastword $(subst :, ,$(SMOKE_BASE_URL)))),KIND_CLUSTER=$(KIND_CLUSTER) NAMESPACE=$(NAMESPACE) RELEASE=$(RELEASE))

smoke: ## Smoke suite against SMOKE_BASE_URL (Compose, kind, Stoke)
	SMOKE_BASE_URL=$(SMOKE_BASE_URL) SUPERTRENDS_API_TOKEN="$$($(SMOKE_KIND_ENV) scripts/smoke-token.sh)" \
	  uv run pytest tests/smoke -q

# Playwright stories against the running stack (S4-T08). The global setup publishes a run for the
# end date of the fixture provider: SUPERTRENDS_FIXTURE_END_DATE when set (CI pins it, GD-045), else
# the last completed session. Needs `npx playwright install`.
# E2E_ARGS passes Playwright arguments, for example E2E_ARGS=perf.spec.ts.
e2e: ## Playwright e2e stories against SMOKE_BASE_URL (make up first)
	SMOKE_BASE_URL=$(SMOKE_BASE_URL) SUPERTRENDS_API_TOKEN="$$($(SMOKE_KIND_ENV) scripts/smoke-token.sh)" \
	  E2E_RUN_DATE="$${SUPERTRENDS_FIXTURE_END_DATE:-$$(uv run python -c 'from supertrends.data.calendar import last_completed_session; print(last_completed_session())')}" \
	  npm --prefix ui run e2e -- $(E2E_ARGS)

demo: image ## Local demo: full product on synthetic data, no keys needed
	$(DEMO_COMPOSE) up -d --wait
	@echo "demo ready: http://localhost:$(DEMO_PORT) (DEMO DATA: synthetic prices, not real markets)"

demo-verify: ## Check every product function against the running demo, write demo-report/
	uv run python scripts/demo_verify.py --base-url http://localhost:$(DEMO_PORT) --report demo-report

demo-down: ## Stop the demo and remove its data
	$(DEMO_COMPOSE) down -v

# Local daily run (FR-905). With SUPERTRENDS_DATABASE_URL set it runs in this environment
# ("make dev"); otherwise in the Compose app image against the Compose Postgres ("make up").
# DATE=YYYY-MM-DD picks the trade date; without it, a holiday prints "market closed" and exits 0.
run-daily: ## Run the daily pipeline locally (DATE=YYYY-MM-DD optional)
ifdef SUPERTRENDS_DATABASE_URL
	uv run supertrends run daily $(if $(DATE),--date $(DATE))
else
	docker compose -f deploy/compose/docker-compose.local.yml run --rm app run daily $(if $(DATE),--date $(DATE))
endif

##@ Generate and harnesses
openapi: ## Regenerate docs/openapi.json and the UI client
	uv run supertrends config export-openapi --output docs/openapi.json
	uv run supertrends config export-schema --mcp --output docs/schemas/mcp-tools.json
	@if [ -f ui/scripts/generate-api-client.sh ]; then ./ui/scripts/generate-api-client.sh; \
	else echo "make openapi: UI client generator not present, skipped"; fi

harness-validate: ## Start each Goose, OpenCode, and Claude Code stdio config and list the MCP tools
	uv run python scripts/validate_harness_configs.py

harness-smoke: ## MCP client through every read tool against the running demo (make demo first)
	uv run python scripts/harness_smoke.py --base-url http://localhost:$(DEMO_PORT)

version-sync: ## Write VERSION into the checked files
	./scripts/version-sync.sh

##@ Image
image: ## Build the image for the local architecture
	docker buildx build $(BUILD_ARGS) -t $(IMAGE):$(VERSION) -t $(IMAGE):sha-$(COMMIT) --load .

image-multiarch: ## Build for linux/amd64 and linux/arm64 (no push)
	docker buildx build $(BUILD_ARGS) --platform $(PLATFORMS) -t $(IMAGE):$(VERSION) .

image-push: ## Build multi-arch, push, sign, attach SBOM and provenance (REGISTRY, IMAGE, TAG override)
	@mkdir -p $(DIST)
	docker buildx build $(BUILD_ARGS) --platform $(PLATFORMS) -t $(IMAGE):$(TAG) \
	  --sbom=true --provenance=mode=max --metadata-file $(DIST)/image-metadata.json --push .
	@digest=$$(sed -n 's/.*"containerimage.digest": *"\(sha256:[0-9a-f]*\)".*/\1/p' $(DIST)/image-metadata.json); \
	  test -n "$$digest" || { echo "no image digest in $(DIST)/image-metadata.json"; exit 1; }; \
	  echo "digest: $$digest"; \
	  cosign sign --yes $(IMAGE)@$$digest

image-scan: ## Vulnerability scan of IMAGE_REF, fails on HIGH or CRITICAL (fixed only)
	@test -n "$(IMAGE_REF)" || { echo "usage: make image-scan IMAGE_REF=<image tag or digest>"; exit 2; }
	trivy image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 \
	  $(if $(SCAN_PLATFORM),--platform $(SCAN_PLATFORM)) $(IMAGE_REF)

image-verify: ## Verify the signature of IMAGE_REF (chart: SIGNER_WORKFLOW=release-chart.yml)
	@test -n "$(IMAGE_REF)" || { echo "usage: make image-verify IMAGE_REF=<image or chart ref>"; exit 2; }
	cosign verify $(IMAGE_REF) \
	  --certificate-identity-regexp '^https://github.com/$(GH_OWNER)/stokeai-trading-supertrends/.github/workflows/$(SIGNER_WORKFLOW)@.*$$' \
	  --certificate-oidc-issuer https://token.actions.githubusercontent.com

##@ Chart and manifests
obs-check: ## Validate alert rules (promtool) and the Grafana dashboard import, via Docker
	./scripts/check-observability.sh

# kubeconform has no schema for the Prometheus Operator and External Secrets CRDs by default, so
# the datree CRDs-catalog is the second schema location and a CRD missing from both is ignored.
KUBECONFORM := kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version 1.34.0 \
  -schema-location default \
  -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'
ZERO_DIGEST := sha256:0000000000000000000000000000000000000000000000000000000000000000

helm-lint: ## Lint, template, and kubeconform every profile; run the values schema negative tests
	helm lint $(CHART)
	helm template $(RELEASE) $(CHART) | $(KUBECONFORM) -
	@for f in $(CHART)/values-*.yaml; do \
	  echo "== $$f"; \
	  helm lint $(CHART) -f $$f || exit 1; \
	  helm template $(RELEASE) $(CHART) -f $$f | $(KUBECONFORM) - || exit 1; \
	  helm template $(RELEASE) $(CHART) -f $$f --set image.digest=$(ZERO_DIGEST) > /dev/null || exit 1; \
	done
	@# Each of these values must be rejected by values.schema.json.
	@for bad in postgres.password=x secrets.token=x 'dailyRun.schedule=not a cron' unknown.key=1 \
	  llm.narrativeProvider=nope image.digest=sha256:short; do \
	  if helm template $(RELEASE) $(CHART) --set "$$bad" > /dev/null 2>&1; then \
	    echo "schema negative test: '$$bad' was accepted"; exit 1; fi; \
	done
	@echo "schema negative tests ok"

flux-validate: ## Build the Flux overlays with kustomize and validate them with kubeconform -strict (needs network for schemas)
	./scripts/flux-validate.sh

helm-package: ## Package the chart into dist/ (CHART_VERSION and APP_VERSION override Chart.yaml)
	@mkdir -p $(DIST)
	helm package $(CHART) --destination $(DIST) --version $(CHART_VERSION) \
	  $(if $(APP_VERSION),--app-version $(APP_VERSION))

helm-push: ## Push the dist/ chart package to CHART_REPO (OCI); the log keeps the digest
	@test -f $(DIST)/stokeai-supertrends-$(CHART_VERSION).tgz || { echo "run make helm-package first"; exit 1; }
	set -o pipefail; helm push $(DIST)/stokeai-supertrends-$(CHART_VERSION).tgz $(CHART_REPO) 2>&1 | tee $(DIST)/helm-push.log

##@ kind loop
kind-up: ## Create the local kind cluster (host port from SUPERTRENDS_HOST_PORT, default 18080)
	sed -e "s/hostPort: 18080/hostPort: $(KIND_HOST_PORT)/" \
	  $(if $(KIND_NODE_IMAGE),-e "s#image: kindest/node:.*#image: $(KIND_NODE_IMAGE)#") deploy/kind/cluster.yaml \
	  | kind create cluster --name $(KIND_CLUSTER) --config -

kind-load: ## Load the local image into kind
	kind load docker-image $(IMAGE):$(VERSION) --name $(KIND_CLUSTER)

helm-install: ## Install or upgrade the chart with PROFILE (default kind)
	helm upgrade --install $(RELEASE) $(CHART) -n $(NAMESPACE) --create-namespace $(HELM_CTX) \
	  -f $(CHART)/values-$(PROFILE).yaml \
	  --set image.repository=$(IMAGE) --set image.tag=$(VERSION) \
	  --wait --timeout 5m

helm-test: ## Run Helm tests
	helm test $(RELEASE) -n $(NAMESPACE) $(HELM_CTX) --logs

helm-uninstall: ## Uninstall the release (the bundled Postgres PVC stays until the namespace or cluster is deleted)
	helm uninstall $(RELEASE) -n $(NAMESPACE) $(HELM_CTX) --wait --ignore-not-found

kind-down: ## Delete the kind cluster
	kind delete cluster --name $(KIND_CLUSTER)

helm-upgrade-test: image ## Upgrade and rollback test on kind: previous git ref (PREV_REF) to current, smoke each step
	@kind get clusters | grep -qx '$(KIND_CLUSTER)' || $(MAKE) kind-up
	KUBE_CONTEXT=kind-$(KIND_CLUSTER) IMAGE=$(IMAGE) VERSION=$(VERSION) SMOKE_BASE_URL=http://localhost:$(KIND_HOST_PORT) \
	  scripts/upgrade-rollback-test.sh

airgap-test: image ## Air-gap install test on kind: local registry, mirrored images and chart, global.imageRegistry
	IMAGE=$(IMAGE) VERSION=$(VERSION) SMOKE_BASE_URL=http://localhost:$(KIND_HOST_PORT) \
	  KIND_NODE_IMAGE=$(KIND_NODE_IMAGE) scripts/airgap-install-test.sh

##@ StokeAI (owner)
# Every target that acts on StokeAI is named stokeai-*. Stoke staging through GitOps (S8-T05,
# ADR-118): the bundle is written under git-ignored private/ for the owner to copy into the Stoke
# GitOps repository; the verification runs only where the Stoke context exists.
stokeai-deploy: ## Stoke staging through GitOps: inventory, Secrets, bundle, GitOps PR (waits for merge), verify (KUBE_CONTEXT, STAGE_URL, GITOPS_DIR)
	KUBE_CONTEXT="$(STOKE_CONTEXT)" STAGE_URL="$(STAGE_URL)" GITOPS_DIR="$(GITOPS_DIR)" \
	  GITOPS_PATH="$(or $(GITOPS_PATH),supertrends-stage)" CHART_VERSION="$(CHART_VERSION)" IMAGE_DIGEST="$(IMAGE_DIGEST)" \
	  PROVIDER=$(or $(PROVIDER),fixture) IMAGE=$(IMAGE) RUN=$(or $(RUN),1) ROLLBACK=$(or $(ROLLBACK),0) \
	  scripts/deploy-stoke.sh

stokeai-deploy-spark: ## Staging on one Spark node with Helm, no GitOps: resolve, install, helm test, smoke ([KUBE_CONTEXT=stoke-bundle1-1] [NAMESPACE=supertrends-stage] [REF=origin/staging] [CHART_VERSION=<x.y.z> stages the signed release] [SMOKE=0] [LITELLM=1 LLM_MODEL=<model> narratives through LiteLLM] [LITELLM=mcp only admits LiteLLM to /mcp] [TRADING=1 Alpaca paper trading on])
	KUBE_CONTEXT="$(or $(STOKE_CONTEXT),stoke-bundle1-1)" NAMESPACE="$(or $(STOKE_NAMESPACE),supertrends-stage)" \
	  REF="$(or $(REF),origin/staging)" CHART_VERSION="$(GIVEN_CHART_VERSION)" IMAGE_DIGEST="$(IMAGE_DIGEST)" SMOKE=$(or $(SMOKE),1) \
	  LITELLM=$(or $(LITELLM),0) LLM_MODEL="$(LLM_MODEL)" \
	  TRADING=$(or $(TRADING),0) TRADING_SECRET="$(TRADING_SECRET)" \
	  scripts/deploy-spark.sh

stokeai-deploy-routes: ## Publish Spark staging on every Stoke Gateway: HTTPRoute, Gateway NetworkPolicy, ClusterMesh mirrors, then check the host ([KUBE_CONTEXT=stoke-bundle1-1] [NAMESPACE=supertrends-stage] [ROUTE_HOST=supertrends-stage.openstoke.com] [MIRROR_CONTEXTS="stoke-bundle2-1 stoke-bundle3-1"] [VERIFY=0])
	KUBE_CONTEXT="$(or $(STOKE_CONTEXT),stoke-bundle1-1)" NAMESPACE="$(or $(STOKE_NAMESPACE),supertrends-stage)" \
	  ROUTE_HOST="$(or $(ROUTE_HOST),supertrends-stage.openstoke.com)" VERIFY=$(or $(VERIFY),1) \
	  scripts/deploy-spark-routes.sh

stokeai-deploy-prod: ## Production on one Spark node with Helm from the signed release (cosign-checked): CHART_VERSION=<x.y.z> CONFIRM_PRODUCTION=supertrends [KUBE_CONTEXT=stoke-bundle1-1] [SMOKE=0]
	KUBE_CONTEXT="$(or $(STOKE_CONTEXT),stoke-bundle1-1)" NAMESPACE=supertrends \
	  CHART_VERSION="$(GIVEN_CHART_VERSION)" CONFIRM_PRODUCTION="$(CONFIRM_PRODUCTION)" \
	  IMAGE_DIGEST="$(IMAGE_DIGEST)" SMOKE=$(or $(SMOKE),1) LOG_FILE="$(CURDIR)/private/deploy-prod.log" \
	  scripts/deploy-spark.sh

stokeai-deploy-prod-routes: ## Publish production on every Stoke Gateway at supertrends.openstoke.com: CONFIRM_PRODUCTION=supertrends [KUBE_CONTEXT=stoke-bundle1-1] [VERIFY=0]
	KUBE_CONTEXT="$(or $(STOKE_CONTEXT),stoke-bundle1-1)" NAMESPACE=supertrends \
	  ROUTE_HOST="$(or $(ROUTE_HOST),supertrends.openstoke.com)" CONFIRM_PRODUCTION="$(CONFIRM_PRODUCTION)" \
	  VERIFY=$(or $(VERIFY),1) scripts/deploy-spark-routes.sh

stokeai-register-litellm: ## Register the Super Trends MCP server with LiteLLM (create or update) and list its tools through LiteLLM ([KUBE_CONTEXT=stoke-bundle1-1] [NAMESPACE=supertrends-stage] [LITELLM_URL=https://llm.openstoke.com] [DRY_RUN=1])
	KUBE_CONTEXT="$(or $(STOKE_CONTEXT),stoke-bundle1-1)" NAMESPACE="$(or $(STOKE_NAMESPACE),supertrends-stage)" \
	  LITELLM_URL="$(or $(LITELLM_URL),https://llm.openstoke.com)" DRY_RUN=$(or $(DRY_RUN),0) \
	  CONFIRM_PRODUCTION="$(CONFIRM_PRODUCTION)" scripts/register-litellm.sh

stokeai-litellm-models: ## List the models the LiteLLM proxy serves ([MATCH=qwen] [LITELLM_URL=https://llm.openstoke.com] [DRY_RUN=1])
	MODE=models KUBE_CONTEXT="$(or $(STOKE_CONTEXT),stoke-bundle1-1)" MATCH="$(MATCH)" \
	  LITELLM_URL="$(or $(LITELLM_URL),https://llm.openstoke.com)" DRY_RUN=$(or $(DRY_RUN),0) scripts/litellm-key.sh

stokeai-litellm-key: ## Create a LiteLLM virtual key for one model and store it in the Secret supertrends-litellm: LLM_MODEL=<model> [NAMESPACE=supertrends-stage] [ROTATE=1] [DRY_RUN=1]
	MODE=key KUBE_CONTEXT="$(or $(STOKE_CONTEXT),stoke-bundle1-1)" NAMESPACE="$(or $(STOKE_NAMESPACE),supertrends-stage)" \
	  LLM_MODEL="$(LLM_MODEL)" LITELLM_URL="$(or $(LITELLM_URL),https://llm.openstoke.com)" ROTATE=$(or $(ROTATE),0) \
	  VERIFY=$(or $(VERIFY),1) DRY_RUN=$(or $(DRY_RUN),0) CONFIRM_PRODUCTION="$(CONFIRM_PRODUCTION)" scripts/litellm-key.sh

stokeai-gitops-bundle: ## Write the stage overlay for the Stoke GitOps repo, no cluster: CHART_VERSION=<x.y.z-sha-...> IMAGE_DIGEST=<sha256:...> [PROVIDER=fixture|massive]
	uv run python scripts/stoke_gitops_bundle.py --chart-version "$(CHART_VERSION)" --digest "$(IMAGE_DIGEST)" \
	  --provider $(or $(PROVIDER),fixture) $(BUNDLE_ARGS)

stokeai-stage-verify: ## Health, helm test, smoke, run, [ROLLBACK=1] on Stoke staging (KUBE_CONTEXT, STAGE_URL)
	KUBE_CONTEXT="$(STOKE_CONTEXT)" SMOKE_BASE_URL="$(STAGE_URL)" NAMESPACE=supertrends-stage \
	  RUN=$(or $(RUN),1) ROLLBACK=$(or $(ROLLBACK),0) scripts/stoke-stage-verify.sh

stokeai-perf-verify: ## NFR-001/004/010 on Stoke staging (KUBE_CONTEXT, STAGE_URL); ADR-119
	KUBE_CONTEXT="$(STOKE_CONTEXT)" SMOKE_BASE_URL="$(STAGE_URL)" NAMESPACE=supertrends-stage \
	  scripts/stoke-perf-verify.sh

# Renamed targets (S9-T09): fail with the new name instead of running.
RENAMED_deploy-stoke        := stokeai-deploy
RENAMED_deploy-spark        := stokeai-deploy-spark
RENAMED_stoke-gitops-bundle := stokeai-gitops-bundle
RENAMED_stoke-stage-verify  := stokeai-stage-verify
RENAMED_stoke-perf-verify   := stokeai-perf-verify
deploy-stoke deploy-spark stoke-gitops-bundle stoke-stage-verify stoke-perf-verify:
	@echo "make $@ was renamed: run make $(RENAMED_$@)" >&2; exit 1
