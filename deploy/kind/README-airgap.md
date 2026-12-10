# Air-gapped install on kind (S8-T06, ADR-117)

`make airgap-test` runs these steps and asserts the result. Replace `$REG_HOST` with the registry as
your machine sees it (for kind, `localhost:5001`) and `$REG_NODE` with the registry as the cluster
nodes see it (here `supertrends-registry:5000`). Images keep their repository paths in the mirror.

```bash
# 1. Registry (pinned by digest) on the kind network
docker run -d --name supertrends-registry -p 127.0.0.1:5001:5000 --network kind \
  registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373

# 2. Each node reads certs.d (cluster-airgap.yaml) and reaches the registry over HTTP
docker exec NODE mkdir -p /etc/containerd/certs.d/$REG_NODE
printf '[host."http://%s"]\n  capabilities = ["pull", "resolve"]\n' $REG_NODE \
  | docker exec -i NODE tee /etc/containerd/certs.d/$REG_NODE/hosts.toml

# 3. Mirror the images. Copy the manifest for your node platform (the full index is several GB) and
#    install with --set postgres.image.digest=<that manifest digest>. To keep the index digest, use
#    oras copy --recursive or skopeo copy --all instead.
oras copy --to-plain-http docker.io/library/postgres@sha256:<platform-digest> $REG_HOST/postgres:17-bookworm
docker tag IMAGE:VERSION $REG_HOST/IMAGE:VERSION && docker push $REG_HOST/IMAGE:VERSION
# With skopeo instead: skopeo copy --all --dest-tls-verify=false docker://SRC docker://$REG_HOST/PATH

# 4. Mirror the chart
helm package deploy/helm/stokeai-supertrends
helm push stokeai-supertrends-<version>.tgz oci://$REG_HOST/charts --plain-http

# 5. Install from the mirror
helm install supertrends oci://$REG_HOST/charts/stokeai-supertrends --version <version> --plain-http \
  -n supertrends --create-namespace -f values-selfhost.yaml --set global.imageRegistry=$REG_NODE \
  --set postgres.image.digest=sha256:<platform-digest>
```

Production registries use TLS; drop `--plain-http`, the `hosts.toml` step, and `--to-plain-http`.
