# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright 2026 Serverless Ventures LLC
"""Complete Helm chart tests (ARCHITECTURE section 10.6, S8-T01): schema, templates, profiles.

Renders deploy/helm/stokeai-supertrends with `helm template` (no cluster, no network).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from supertrends.scoring.config import parse_scoring_config
from tests.unit.test_chart import CHART, REPO, Doc, of_kind, one, pod_specs

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None and not os.environ.get("CI"),
    reason="helm is not installed; install helm 3.16+ to run chart tests (CI always has it)",
)

PROFILES = ["kind", "stoke", "selfhost", "hosted"]
DIGEST = "sha256:" + "ab12" * 16


def helm(
    profile: str | None, *sets: str, values: dict[str, Any] | None = None, tmp: Path | None = None
) -> subprocess.CompletedProcess[str]:
    cmd = ["helm", "template", "supertrends", str(CHART), "-n", "supertrends"]
    if profile:
        cmd += ["-f", str(CHART / f"values-{profile}.yaml")]
    if values is not None:
        assert tmp is not None
        f = tmp / "extra.yaml"
        f.write_text(yaml.safe_dump(values))
        cmd += ["-f", str(f)]
    for item in sets:
        cmd += ["--set", item]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def render(profile: str | None, *sets: str, **kw: Any) -> list[Doc]:
    out = helm(profile, *sets, **kw)
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def containers(docs: list[Doc]) -> list[tuple[str, Doc]]:
    found = []
    for name, spec in pod_specs(docs):
        for c in spec["containers"] + spec.get("initContainers", []):
            found.append((name, c))
    return found


def full_render(profile: str) -> list[Doc]:
    """Every optional template on, so hook and test pods are all present."""
    return render(profile, "seed.enabled=false")


# TS-DEP-010
@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_chart_every_profile_lints_and_templates(profile: str | None) -> None:
    """TS-DEP-010: helm lint and template pass for the defaults and every profile."""
    cmd = ["helm", "lint", str(CHART)]
    if profile:
        cmd += ["-f", str(CHART / f"values-{profile}.yaml")]
    lint = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert lint.returncode == 0, lint.stdout + lint.stderr
    assert render(profile)


# TS-DEP-011
@pytest.mark.parametrize(
    "setting",
    [
        "postgres.password=hunter2",
        "secrets.token=abc",
        "llm.apiKey=sk-123",
        "scoring.config.nested.apiKey=sk-123",
        "ingress.annotations.token=abc",
    ],
)
def test_chart_values_schema_rejects_secret_value_in_values(setting: str) -> None:
    """TS-DEP-011: a literal in a key named password, token, or apiKey is rejected."""
    out = helm(None, setting)
    assert out.returncode != 0
    assert "values don't meet the specifications of the schema" in out.stderr
    key = setting.split("=", maxsplit=1)[0].rsplit(".", maxsplit=1)[-1].lower()
    assert key in out.stderr.lower()


def test_chart_values_schema_allows_empty_secret_looking_key(tmp_path: Path) -> None:
    """TS-DEP-011: the same keys are fine when they are empty (nothing literal)."""
    values = scoring_values()
    values["scoring"]["config"]["password"] = ""
    assert helm(None, values=values, tmp=tmp_path).returncode == 0


# TS-DEP-012
@pytest.mark.parametrize("cron", ["every day", "99", "1 2 3", "*/5 * * *", "@sometimes"])
def test_chart_values_schema_rejects_invalid_cron_expression(cron: str) -> None:
    """TS-DEP-012: dailyRun.schedule must be a five-field cron expression or a macro."""
    out = helm(None, f"dailyRun.schedule={cron}")
    assert out.returncode != 0
    assert "/dailyRun/schedule" in out.stderr


@pytest.mark.parametrize("cron", ["30 17 * * 1-5", "*/15 9-16 * * mon-fri", "0 0 1 1 *", "@daily"])
def test_chart_values_schema_accepts_valid_cron_expression(cron: str) -> None:
    """TS-DEP-012: valid expressions render."""
    docs = render(None, f"dailyRun.schedule={cron}".replace(",", "\\,"))
    assert one(docs, "CronJob")["spec"]["schedule"] == cron


def scoring_values() -> dict[str, Any]:
    cfg = yaml.safe_load((REPO / "config" / "scoring.yaml").read_text())
    return {"scoring": {"config": cfg}}


# TS-DEP-013
def test_chart_values_schema_rejects_weights_not_summing_to_100_in_override(tmp_path: Path) -> None:
    """TS-DEP-013: an override whose factor weights do not total 100 fails the render."""
    values = scoring_values()
    values["scoring"]["config"]["weights"]["supertrend"] += 1
    out = helm("kind", values=values, tmp=tmp_path)
    assert out.returncode != 0
    assert "scoring.config.weights must sum to 100" in out.stderr
    ok = helm("kind", values=scoring_values(), tmp=tmp_path)
    assert ok.returncode == 0, ok.stderr


def test_chart_scoring_override_rendered_and_mounted_everywhere(tmp_path: Path) -> None:
    """TS-DEP-166: scoring.config is a ConfigMap the app accepts, mounted in api, worker, cron."""
    docs = render("kind", values=scoring_values(), tmp=tmp_path)
    cm = one(docs, "ConfigMap", "scoring")
    parse_scoring_config(yaml.safe_load(cm["data"]["scoring.yaml"]))
    specs = dict(pod_specs(docs))
    for name in (
        "Deployment/supertrends",
        "Deployment/supertrends-worker",
        "CronJob/supertrends-daily-run",
    ):
        spec = specs[name]
        assert {"name": "scoring", "configMap": {"name": "supertrends-scoring"}} in spec[
            "volumes"
        ], name
        main = spec["containers"][0]
        assert any(m["name"] == "scoring" and m["readOnly"] for m in main["volumeMounts"]), name
        env = {e["name"]: e.get("value") for e in main["env"]}
        assert env["SUPERTRENDS_SCORING_CONFIG"] == "/etc/supertrends/scoring.yaml", name
    assert of_kind(render("kind"), "ConfigMap") == []


# TS-DEP-160
@pytest.mark.parametrize(
    "setting",
    ["bogus=1", "api.bogus=1", "llm.narrativeProvider=other", "providers.market=yahoo",
     "service.type=ExternalName", "image.pullPolicy=Sometimes", "autoscaling.maxReplicas=zero",
     "externalDatabase.cidrs[0]=not-a-cidr", "secrets.existingSecret=Bad_Name"],
)  # fmt: skip
def test_chart_values_schema_rejects_unknown_keys_bad_types_and_enums(setting: str) -> None:
    """TS-DEP-160: unknown keys, wrong types, and values outside an enum fail the schema."""
    out = helm(None, setting)
    assert out.returncode != 0
    assert "values don't meet the specifications of the schema" in out.stderr


def test_chart_values_schema_closes_every_object() -> None:
    """TS-DEP-160: additionalProperties is false on every object that lists properties."""
    schema = json.loads((CHART / "values.schema.json").read_text())
    open_objects: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if "properties" in node and node.get("additionalProperties") is not False:
                open_objects.append(path)
            for k, v in node.items():
                walk(v, f"{path}/{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}/{i}")

    walk(schema, "")
    assert open_objects == []


# TS-DEP-161
@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_chart_every_profile_renders_with_an_image_digest(profile: str | None) -> None:
    """TS-DEP-161: image.digest wins over the tag everywhere the application image is used."""
    docs = render(profile, f"image.digest={DIGEST}")
    app = [c["image"] for _, c in containers(docs) if "supertrends" in c["image"]]
    assert app
    assert all(i.endswith(f"@{DIGEST}") for i in app), app
    assert helm(profile, "image.digest=sha256:short").returncode != 0
    assert (
        helm(profile, f"image.digest={DIGEST.upper().replace('SHA256', 'sha256')}").returncode != 0
    )


# TS-DEP-162
@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_chart_global_image_registry_prefixes_every_image(profile: str | None) -> None:
    """TS-DEP-162: global.imageRegistry is honoured by the app, Postgres, and every hook pod."""
    docs = render(
        profile, "global.imageRegistry=registry.internal:5000/mirror", "seed.enabled=false"
    )
    imgs = [c["image"] for _, c in containers(docs)]
    assert imgs
    assert all(i.startswith("registry.internal:5000/mirror/") for i in imgs), imgs


def _without_secret_values(doc: dict[str, Any]) -> dict[str, Any]:
    """The document with the values of a Secret's `data` and `stringData` blanked (keys kept)."""
    if doc.get("kind") != "Secret":
        return doc
    out = dict(doc)
    for field in ("data", "stringData"):
        if isinstance(out.get(field), dict):
            out[field] = dict.fromkeys(out[field], "")
    return out


def test_unit_chart_secret_values_are_ignored_by_the_gpu_scan() -> None:
    """TS-DEP-902: a generated value that happens to contain "gpu" cannot fail TS-DEP-009."""
    secret = {"kind": "Secret", "data": {"password": "eGPUz"}, "stringData": {"p": "agpu"}}
    cleaned = _without_secret_values(secret)
    assert "gpu" not in json.dumps(cleaned).lower()
    assert set(cleaned["data"]) == {"password"}
    other = {"kind": "Deployment", "spec": {"x": "gpu"}}
    assert _without_secret_values(other) is other


# TS-DEP-009
@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_chart_no_gpu_in_any_profile(profile: str | None) -> None:
    """TS-DEP-009: no profile asks for a GPU resource, node label, or runtime class.

    TS-DEP-902: Secret values are dropped first. The chart generates random passwords, and one
    once contained "gpu" by chance, so the check must not depend on them.
    """
    docs = [_without_secret_values(d) for d in render(profile)]
    text = json.dumps(docs).lower()
    for word in ("nvidia", "gpu", "amd.com", "runtimeclass"):
        assert word not in text, word
    raw = (CHART / f"values-{profile}.yaml").read_text().lower() if profile else ""
    assert "gpu" not in raw


# TS-DEP-016
def test_chart_hardening_probes_pdb_networkpolicy_hpa_present_when_enabled() -> None:
    """TS-DEP-016: the hosted profile renders probes, security contexts, PDB, HPA, NetworkPolicy."""
    docs = render("hosted")
    api = next(
        d for d in of_kind(docs, "Deployment")
        if d["metadata"]["labels"]["app.kubernetes.io/component"] == "api"
    )  # fmt: skip
    c = api["spec"]["template"]["spec"]["containers"][0]
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        assert probe in c, probe
    assert "replicas" not in api["spec"], "the HPA owns the replica count"
    assert api["spec"]["template"]["spec"]["serviceAccountName"] == "supertrends"
    hpa = one(docs, "HorizontalPodAutoscaler")
    assert (hpa["spec"]["minReplicas"], hpa["spec"]["maxReplicas"]) == (2, 3)
    assert hpa["spec"]["scaleTargetRef"]["name"] == api["metadata"]["name"]
    pdb = one(docs, "PodDisruptionBudget")
    assert pdb["spec"]["minAvailable"] == 1
    assert len(of_kind(docs, "NetworkPolicy")) >= 4
    ing = one(docs, "Ingress")
    assert ing["spec"]["rules"][0]["host"] == "supertrends.example.com"
    for name, spec in pod_specs(docs):
        assert spec["securityContext"]["runAsNonRoot"] is True, name
        for ctr in spec["containers"]:
            assert ctr["securityContext"]["allowPrivilegeEscalation"] is False, name
    base = render(None)
    for kind in ("HorizontalPodAutoscaler", "PodDisruptionBudget", "Ingress", "ExternalSecret"):
        assert of_kind(base, kind) == [], f"{kind} must be off by default"


def test_chart_hosted_profile_external_database_and_external_secret() -> None:
    """TS-DEP-164: hosted uses an external database, External Secrets, HPA, PDB, and no Postgres."""
    docs = render("hosted")
    assert of_kind(docs, "StatefulSet") == []
    assert of_kind(docs, "Secret") == []
    es = one(docs, "ExternalSecret")
    assert es["spec"]["target"]["name"] == "supertrends-secrets"
    assert es["spec"]["dataFrom"][0]["extract"]["key"] == "supertrends/prod"
    assert es["metadata"]["annotations"]["helm.sh/hook"] == "pre-install"
    egress = [
        p for p in of_kind(docs, "NetworkPolicy") if p["metadata"]["name"].endswith("app-egress")
    ]
    flat = json.dumps(egress)
    assert "10.0.0.0/16" in flat
    assert "5432" in flat
    assert helm("hosted", "externalSecrets.remoteKey=").returncode != 0
    assert helm("hosted", "postgres.enabled=true").returncode != 0
    assert helm("hosted", "ingress.host=").returncode != 0


# TS-DEP-017
@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_chart_every_container_has_requests_and_limits(profile: str | None) -> None:
    """TS-DEP-017: every container, including hook and test pods, sets requests and limits."""
    docs = render(
        profile, "seed.enabled=true", "providers.market=fixture", "providers.fundamentals=fixture"
    )
    names = {n for n, _ in containers(docs)}
    assert any("test-api" in n for n in names)
    assert any("migrate" in n for n in names)
    assert any("-seed" in n for n in names)
    for name, c in containers(docs):
        res = c.get("resources", {})
        for side in ("requests", "limits"):
            assert res.get(side, {}).get("cpu"), (name, c["name"])
            assert res[side].get("memory"), (name, c["name"])


# TS-DEP-018
@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_chart_automount_service_account_token_false(profile: str | None) -> None:
    """TS-DEP-018: no pod mounts a token, and the chart ServiceAccount does not either."""
    docs = render(
        profile, "seed.enabled=true", "providers.market=fixture", "providers.fundamentals=fixture"
    )
    for name, spec in pod_specs(docs):
        assert spec["automountServiceAccountToken"] is False, name
    sa = one(docs, "ServiceAccount")
    assert sa["automountServiceAccountToken"] is False
    assert of_kind(docs, "Role") == []
    assert of_kind(docs, "ClusterRole") == []


# TS-DEP-020
@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_chart_migrate_job_is_pre_hook_with_lowest_job_weight(profile: str | None) -> None:
    """TS-DEP-020: the migrate Job is a pre-install,pre-upgrade hook ordered before other Jobs."""
    docs = render(
        profile, "seed.enabled=true", "providers.market=fixture", "providers.fundamentals=fixture"
    )
    jobs = of_kind(docs, "Job")
    weights = {
        j["metadata"]["name"]: int(j["metadata"]["annotations"]["helm.sh/hook-weight"])
        for j in jobs
    }
    mig = one(docs, "Job", "migrate")
    assert mig["metadata"]["annotations"]["helm.sh/hook"] == "pre-install,pre-upgrade"
    assert weights[mig["metadata"]["name"]] == min(weights.values())
    assert [
        w
        for n, w in weights.items()
        if n != mig["metadata"]["name"] and w <= weights[mig["metadata"]["name"]]
    ] == []
    seed = one(docs, "Job", "seed")
    assert seed["metadata"]["annotations"]["helm.sh/hook"] == "post-install"


# TS-DEP-163
def test_chart_networkpolicy_default_deny_and_allowances() -> None:
    """TS-DEP-163: default deny plus DNS, Postgres, API, provider and LLM egress, metrics."""
    docs = render(
        "kind",
        "networkPolicy.metricsFrom[0].namespaceSelector.matchLabels.team=obs",
        "networkPolicy.llmEgress[0].namespaceSelector.matchLabels.team=llm",
        "networkPolicy.providerEgressCIDRs={203.0.113.0/24}",
    )
    pols = {
        p["metadata"]["name"].removeprefix("supertrends-"): p["spec"]
        for p in of_kind(docs, "NetworkPolicy")
    }
    deny = pols["default-deny"]
    assert deny["policyTypes"] == ["Ingress", "Egress"]
    assert "ingress" not in deny
    assert "egress" not in deny
    dns = pols["allow-dns"]["egress"][0]["ports"]
    assert {(p["protocol"], p["port"]) for p in dns} == {("UDP", 53), ("TCP", 53)}
    egress = pols["app-egress"]["egress"]
    ports = {r["ports"][0]["port"] for r in egress}
    assert {5432, 8080, 443} <= ports
    assert any(r["to"][0].get("ipBlock", {}).get("cidr") == "203.0.113.0/24" for r in egress)
    assert any("llm" in json.dumps(r["to"]) for r in egress)
    assert pols["api-ingress"]["ingress"] == [{"ports": [{"protocol": "TCP", "port": 8080}]}], (
        "kind NodePort"
    )
    assert pols["postgres-ingress"]["ingress"][0]["ports"][0]["port"] == 5432
    closed = {
        p["metadata"]["name"].removeprefix("supertrends-"): p["spec"]
        for p in of_kind(
            render(
                "selfhost", "networkPolicy.metricsFrom[0].namespaceSelector.matchLabels.team=obs"
            ),
            "NetworkPolicy",
        )
    }
    src = closed["api-ingress"]["ingress"][0]["from"]
    assert any("obs" in json.dumps(s) for s in src)
    assert list(of_kind(render("kind", "networkPolicy.enabled=false"), "NetworkPolicy")) == []


# TS-DEP-165
def test_chart_stoke_profile_is_generic_arm64_with_observability_and_placeholders() -> None:
    """TS-DEP-165: the generic Stoke profile: arm64, metrics on, placeholders, no hostnames."""
    raw = (CHART / "values-stoke.yaml").read_text()
    docs = render("stoke")
    for _, spec in pod_specs(docs):
        assert spec["nodeSelector"] == {"kubernetes.io/arch": "arm64"}
    for kind in ("ServiceMonitor", "PrometheusRule"):
        assert len(of_kind(docs, kind)) == 1
    assert any(d["metadata"]["name"].endswith("dashboard") for d in of_kind(docs, "ConfigMap"))
    values = yaml.safe_load(raw)
    assert values["llm"]["narrativeProvider"] == "openai_compatible"
    assert "REPLACE_FROM_STOKE_INVENTORY" in values["llm"]["baseUrl"]
    assert "REPLACE_FROM_STOKE_INVENTORY" in values["llm"]["model"]
    assert not re.search(r"openstoke|\.local\b|\.ts\.net|\b\d{1,3}(\.\d{1,3}){3}\b", raw)
    assert of_kind(docs, "Ingress") == []


def test_chart_selfhost_profile_air_gap_friendly_and_ingress_off() -> None:
    """TS-DEP-164: self-host is bundled Postgres, template narratives, ingress off."""
    values = yaml.safe_load((CHART / "values-selfhost.yaml").read_text())
    assert values["llm"]["narrativeProvider"] == "template"
    docs = render("selfhost")
    assert of_kind(docs, "Ingress") == []
    assert len(of_kind(docs, "StatefulSet")) == 1


# TS-DEP-167
def test_chart_notes_carry_the_disclaimer_and_api_test_checks_latest() -> None:
    """TS-DEP-167: NOTES.txt says it is not investment advice; test-api calls the latest read."""
    # Read the template: `helm install --dry-run` needs a reachable cluster in Helm 4.
    notes = (CHART / "templates" / "NOTES.txt").read_text()
    assert "not investment advice" in notes.lower()
    pod = one(render("kind"), "Pod", "test-api")
    assert pod["metadata"]["annotations"]["helm.sh/hook"] == "test"
    script = " ".join(pod["spec"]["containers"][0]["args"])
    assert "/api/v1/recommendations/latest" in script
    assert "404" in script
    assert "no-published-run" in script


def test_chart_seed_job_only_with_fixture_providers() -> None:
    """TS-DEP-169: job-seed renders only when enabled and refuses vendor providers."""
    assert of_kind(
        render("kind", "seed.enabled=false"),
        "Job",
    )
    assert not any(
        "seed" in j["metadata"]["name"]
        for j in of_kind(render("kind", "seed.enabled=false"), "Job")
    )
    seed = one(render("kind", "seed.enabled=true"), "Job", "seed")
    env = {
        e["name"]: e.get("value") for e in seed["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    assert env["SUPERTRENDS_DEMO"] == "1"
    out = helm("selfhost", "seed.enabled=true")
    assert out.returncode != 0
    assert "fixture providers" in out.stderr


# TS-DEP-168
def test_make_helm_lint_runs_kubeconform_schema_negatives_and_uninstall_is_real() -> None:
    """TS-DEP-168: `make helm-lint` checks every profile with kubeconform; helm-uninstall works."""
    out = subprocess.run(
        ["make", "-n", "helm-lint", "helm-uninstall"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    text = out.stdout
    assert "kubeconform -strict -summary" in text
    assert "values-*.yaml" in text
    assert "schema negative tests ok" in text
    assert "helm uninstall supertrends -n supertrends" in text
    assert "not available" not in text


def test_ci_installs_a_pinned_checksummed_kubeconform_before_helm_lint() -> None:
    """TS-DEP-169: CI installs kubeconform pinned by version and sha256 before `make helm-lint`."""
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text()
    install = ci.index("Install kubeconform")
    lint = ci.index("run: make helm-lint")
    assert install < lint
    block = ci[install:lint]
    assert re.search(r"kubeconform/releases/download/v\d+\.\d+\.\d+/", block)
    assert re.search(r"[0-9a-f]{64}  /tmp/kubeconform.tgz", block)
    assert "sha256sum -c" in block
