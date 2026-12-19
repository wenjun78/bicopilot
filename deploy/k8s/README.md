# Kubernetes

The API as two replicas behind a Service, sharing one Redis answer cache. CI applies these manifests to a
[kind](https://kind.sigs.k8s.io/) cluster on every push and runs `check.sh` against it (job `k8s` in
`.github/workflows/ci.yml`). That is a test cluster on a CI runner, not a production deployment; the live demo
runs on Render.

## Run it

Any cluster works. With kind:

```bash
docker build -t bicopilot:local .
kind create cluster --name bicopilot
kind load docker-image bicopilot:local --name bicopilot
kubectl apply -k deploy/k8s
bash deploy/k8s/check.sh
kubectl -n bicopilot port-forward service/bicopilot 8080:80   # then open http://localhost:8080
```

As written it needs no key: the deterministic compiler answers. For a real model, create the Secret, then set
`LLM_PROVIDER: openai`, `EMBEDDING_PROVIDER: openai` and `RERANKER: llm` in `configmap.yaml` and apply again:

```bash
kubectl -n bicopilot create secret generic bicopilot-secrets --from-literal=LLM_API_KEY=<your key>
kubectl -n bicopilot rollout restart deployment/bicopilot
```

## What is here and why

| File | What it sets | Why |
|---|---|---|
| `deployment.yaml` | 2 replicas, rolling update with `maxUnavailable: 0` | One pod can be replaced or lost without an outage |
| | startup, readiness and liveness probes on `/healthz` | The API answers 503 while it loads the warehouse; no traffic reaches a pod until it answers 200 |
| | `preStop: sleep 5`, 30 s grace period | The Service stops routing to a pod before the server gets SIGTERM and finishes its requests |
| | an init container that waits for Redis | The API picks its cache once at start and falls back to an in-process one if Redis is not there yet |
| | non-root user, no privilege escalation, all capabilities dropped | The image runs as uid 10001; the pod says so and refuses anything else |
| | CPU and memory requests, a memory limit | The scheduler knows what a replica needs, and a leak cannot take the node |
| `service.yaml` | ClusterIP, port 80 to the pods' 8080 | One stable name, `bicopilot`, in front of the replicas |
| `redis.yaml` | one Redis, no persistence, 64 MB with LRU eviction | The cache holds only answers that can be recomputed |
| `configmap.yaml` | the non-secret settings | The key is the only secret, and it is optional |
| `pdb.yaml` | `minAvailable: 1` | A node drain cannot evict both replicas at once |
| `kustomization.yaml` | the namespace and the image tag | One place to point the manifests at a registry image |

## What the CI check proves

[`check.sh`](check.sh) verifies three things.

1. Both API replicas become ready.
2. Both report `"cache":"redis"`. The first replica answers a `/chat` request, and the second serves the same answer from the shared cache.
3. A [probe pod](checks/probe-pod.yaml) calls `/healthz` through the Service roughly ten times a second before, during and after a rolling restart. The probe requires at least 100 requests and fails on any non-200 response, timeout or connection error.

In the [17 December 2026 CI run](https://github.com/wenjun78/bicopilot/actions/runs/50082100533/job/154405357602),
all 558 health checks returned HTTP 200. The number of probes varies with rollout duration. The two `/chat`
requests run separately before the restart, so this test leaves chat performance during a rollout unmeasured.

## Limits

- Each replica keeps its own run log and rate-limit counters, because both live in the SQLite file inside the
  container. Point `DATABASE_URL` at Postgres to share them; the README's Run section covers that setup.
- Redis is a single pod. Losing it costs cache hits, not answers: the API treats a Redis error as a miss.
- There is no Ingress, TLS or autoscaler here; those belong to the cluster the manifests land in.
