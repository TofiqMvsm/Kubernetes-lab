# Electricity Price Calculator on Kubernetes

Course project for **Cloud Native Applications on Kubernetes (LTAT.06.025)**, University of Tartu.
Course materials: <https://k8s.cs.ut.ee/>
---

## 1. Purpose

The goal of the course is to learn how to build, ship and operate a cloud-native application by
running **our own Kubernetes cluster from scratch** (vanilla Kubernetes with `kubeadm`, not a
managed service). The cluster is the platform; a small microservice application is the workload
we use to practise on.

By the end of the course we want to be able to:

- containerize an application and publish its image
- install and administrate a multi-node Kubernetes cluster
- deploy stateless and stateful workloads, configuration and secrets
- expose services safely (Services, Gateway API, NetworkPolicies)
- run persistent, replicated storage
- keep workloads healthy and place them deliberately (probes, scheduling rules)
- package the application with Helm and deploy it automatically with CI/CD
- observe the cluster and the application with metrics, dashboards and central logs
- release new versions without downtime (Recreate, Ramped, Blue/Green, Canary)
- run complex software through operators (PostgreSQL with CloudNativePG)
- architecture patterns, cluster administration and security *(planned, later weeks)*

## 2. The problem we solve (use case)

Electricity on the Estonian market has a different price for every time slot, and next-day prices
are published in advance. The question the application answers:

> "I want to run a device for N hours (for example 3 h). When tomorrow is it cheapest to do so?"
> Example answer: `03:30 - 06:30`, total price `292.49`.

### Application components

| Component | Role | Status |
|---|---|---|
| **Price fetcher** | Kubernetes CronJob (daily, 13:00 UTC, after Elering has published the whole next day) that fetches tomorrow's Estonian (`ee`) prices from the Elering JSON API and POSTs them to the history server. Uses the `Europe/Tallinn` time zone, so it is correct in summer and winter time | Implemented |
| **History server** | HTTP API that stores price data in Garage and serves it as JSON (`GET/POST /api/prices?day=YYYY-MM-DD`, health check `/health`) | Implemented |
| **Garage** | Lightweight S3-compatible object storage, bucket `price-data`, data persisted on Longhorn volumes | Deployed, persistent |
| **Application server** | Finds the cheapest continuous period of N hours for a day (`GET /api/optimal-prices/?length=N&day=YYYY-MM-DD`, health check `/api/health`, Prometheus metrics on `/metrics`). Runs 3 replicas with a rolling update in `lab8`, and is reachable from outside through the Gateway API | Implemented |
| **PostgreSQL** | 2-instance cluster `cluster-postgresql` managed by the CloudNativePG operator; the application will move to it in a later lab | Deployed |
| **Front-end** | Web UI for users | *(planned)* |

Elering now publishes prices in **15-minute steps** (96 values per day). The application server
detects the step size from the timestamps, so a 3-hour request means 12 consecutive values, and
the cheapest window can start at a quarter hour (for example 11:45).

### Data flow

```
                        (daily CronJob)
Elering API --> price-fetcher --POST JSON--> history-server --S3 API--> Garage (bucket: price-data)
                                                   ^
                                                   | GET /api/prices
user --GET /api/optimal-prices--> application-server
         (Gateway: http://appserver.172.17.91.89.nip.io:31113,
          ClusterIP inside the cluster, NodePort 30080 in lab8)
```

## 3. Infrastructure and tooling

| Item | What we use |
|---|---|
| **Virtual machines** | ETAIS cloud (<https://minu.etais.ee>), the university-provided Estonian research/education cloud |
| **OS** | CentOS (image `centos10`), flavor `g5.r8c4`, 100 GB system volume |
| **Access** | SSH key-based login as user `centos`; VMs are reachable only from the University network / VPN |
| **Checking / scoring** | Automated scoring server (<https://scoring.k8s.cs.ut.ee>, Nagios-based). The VM registers itself through a `consul` agent, and a `scoring` user with SSH key + sudo lets it probe the environment |
| **Identity file** | `/etc/identity` links the VM name to the student number |
| **Container runtime** | `containerd`, with `nerdctl` as Docker-like CLI |
| **Image building** | `buildah` |
| **Cluster** | Kubernetes installed with `kubeadm`, 1 control-plane node `movsumov` (also schedulable) + 2 workers `movsumov-worker-a`, `movsumov-worker-b` |
| **CNI / networking** | Cilium (with Hubble UI on NodePort 31000), Gateway API in host-network mode: echoserver on port 31112, application server on port 31113 |
| **Storage** | **Longhorn** replicated block volumes (2 replicas); a local PersistentVolume was used first as a learning step |
| **Registry** | Docker Hub (`tofiqmovsumov/...`), pulled through the university mirror `registry.hpc.ut.ee/mirror/` |
| **Packaging** | **Helm 4**: the whole application is one chart, `electricity_calculator` |
| **CI/CD** | **GitLab** (<https://gitlab.cs.ut.ee>, private project `movsumov/electricity-calculator-chart`) with a GitLab runner running inside our own cluster |
| **Metrics** | node-exporter, kube-state-metrics and cAdvisor, collected by **Prometheus** (NodePort 30090) using Kubernetes service discovery |
| **Dashboards** | **Grafana** (NodePort 30000) with dashboards 1860 (nodes), 13332 (Kubernetes objects), 15398 (cluster and containers) and 13639 (logs) |
| **Logging** | **Promtail** on every node ships container logs to **Loki** (kept 7 days) |
| **Operators** | **CloudNativePG** 1.30 (namespace `cnpg-system`) manages PostgreSQL clusters through the `Cluster` custom resource |
| **Client tools** | `kubectl`, `helm`, `jq`, optionally `k9s` / Lens |

### Container images

| Image | Tag | Used by |
|---|---|---|
| `tofiqmovsumov/price-fetcher-script` | `1.0.1` | price-fetcher CronJob |
| `tofiqmovsumov/history-server` | `1.0.0` | history-server Deployment |
| `tofiqmovsumov/application-server` | `1.1.0` (with Prometheus metrics) | application-server Deployment in `production` (`1.0.0` in `lab8`) |
| `dxflrs/garage` | `v2.4.1` | Garage StatefulSet |

We always use fixed version tags, not `latest`. Changing code means building a **new tag** and
updating the manifest or `values.yaml`.

### Namespaces

| Namespace | Purpose |
|---|---|
| `production` | Hand-written manifests of the full application: price-fetcher, history-server, application-server, Garage. Checked by the scoring system |
| `lab8` | The same application installed as the Helm release `electricity-calculator`, updated by the GitLab pipeline. Has its own Garage |
| `gitlab-ci` | GitLab runner (Helm release `gitlab-runner`) |
| `monitoring` | node-exporter (DaemonSet) and Prometheus |
| `grafana` | Grafana |
| `loki` | Loki and Promtail (DaemonSet) |
| `cnpg-system` | CloudNativePG operator |
| `lab10` | PostgreSQL cluster `cluster-postgresql` (2 instances, Services `-rw`, `-ro`, `-r`) |
| `test` | Experiments: nginx, PostgreSQL headless-service test, Helm release `nginx-release` (sample chart) |
| `default` | echoserver Deployment (with probes and node affinity), `echoserver-2` (pod anti-affinity), Gateway test, `my-app` demo app for deployment strategies (NodePort 30111) |
| `longhorn-system` | Longhorn storage system (managers, UI, CSI) |
| `storage` | Longhorn test workload (`writer-pod` + `longhorn-pvc`) |

### Scheduling and health

- Worker `movsumov-worker-a` carries the label `custom-role=worker`. history-server and
  echoserver use **node affinity** to run only there.
- `echoserver-2` uses **pod anti-affinity**, so it never shares a node with echoserver.
- history-server and application-server have **liveness and readiness probes**: Kubernetes
  restarts them if they stop answering, and the Service only sends traffic to ready Pods.

## 4. Repository layout

The working copy lives on the control-plane VM. This repository holds the code and manifests,
without secrets or large archives.

```
.
├── README.md
├── .gitignore
├── kubeadm-config.yaml                  # cluster initialisation
├── pod.yaml                             # first echoserver Pod + ClusterIP Service
├── echoserver-deployment.yaml           # echoserver with probes and node affinity
├── echoserver-2-deployment.yaml         # echoserver with pod anti-affinity
├── echoserver-nodeport.yaml             # echoserver as NodePort
├── echoserver-gateway-route.yaml        # Gateway + HTTPRoute (Cilium Gateway API)
├── pod-nginx.yaml, deployment-nginx.yaml
├── deployment-price-fetcher.yaml        # earlier fetcher form (cron inside a Deployment)
├── configmap-cron-schedule.yaml         # cron schedule as a ConfigMap
├── cronjob-price-fetcher.yaml           # price-fetcher CronJob (production)
├── statefulset-garage.yaml              # Garage on a Longhorn volume
├── storage-class.yaml, pv-garage.yaml, pvc-garage.yaml   # local-volume step before Longhorn
├── writer-pod.yaml                      # Longhorn test Pod
├── postgres-statefulset.yaml, postgres-service.yaml      # headless Service experiment
├── network-policy.yaml                  # example NetworkPolicy
├── garage-network-policy.yaml           # only history-server may reach Garage
├── gitlab-runner-role.yaml              # RBAC for the CI service account (lab8 only)
├── price-fetcher/                       # fetch_prices.py, Dockerfile
├── history-server/                      # app.py, Dockerfile, requirements.txt, history-server.yaml, garage-svc.yaml
├── application-server/                  # app.py, Dockerfile, requirements.txt, application-server.yaml
├── monitoring/                          # node-exporter, prometheus (+ prometheus-config), grafana, loki, promtail
├── lab10/                               # deployment-strategy demos, appserver Gateway, PostgreSQL cluster, Grafana dashboard
└── helm/
    ├── sample/                          # practice chart (nginx-release)
    ├── electricity_calculator/          # Helm chart of the whole application
    └── gitlab-ci.yml                    # CI pipeline (named .gitlab-ci.yml in the GitLab repo)
```

### Secrets that are not in this repository

These are created on the VM only. Anyone reproducing the setup has to create their own:

| What | How to create it |
|---|---|
| `garage-secret` (Garage config with `rpc_secret`, `admin_token`) | Write `garage.toml` with secrets from `openssl rand -hex 32` and `openssl rand -base64 32`, then `kubectl create secret generic garage-secret --from-file=garage.toml -n production` |
| `history-server/price-data-secret.yaml` | Secret with `ACCESS_KEY` and `SECRET_KEY` from `kubectl exec -n production garage-0 -- /garage key info price-fetcher-key --show-secret` |
| Garage keys in `helm/electricity_calculator/values.yaml` | Stored here as `CHANGE_ME`. Replace with `openssl rand -hex 32` (secrets) and `GK$(openssl rand -hex 12)` (access key) before `helm install` |
| `gitlab-runner.kubeconfig` | Built from the `gitlab-runner-token` Secret in `lab8`; stored in GitLab as the File variable `KUBECONFIG` |
| `custom-values.yaml` (GitLab runner) | Contains the `glrt-` runner token from GitLab |
| Grafana admin password in `monitoring/grafana.yaml` | Stored here as `CHANGE_ME`. Set a real password before applying |

## 5. Essential files (on the CentOS VM, `~/`)

### Cluster setup
| File | Purpose |
|---|---|
| `kubeadm-config.yaml` | `kubeadm init` configuration (control-plane endpoint, pod/service subnets, containerd socket, systemd cgroup driver) |
| `cni-plugins-linux-amd64-v1.9.1.tgz` | CNI plugins needed by `nerdctl`/containerd networking |
| `nerdctl-2.3.5-linux-amd64.tar.gz` | `nerdctl` CLI binary archive |
| `get_helm.sh` | Helm 4 install script |
| `/etc/nerdctl/nerdctl.toml`, `/etc/nerdctl-cni/` | nerdctl network config kept outside Cilium's folder (see Known issues) |

### Containerization
| File / folder | Purpose |
|---|---|
| `dockerfile_lab/` (`Dockerfile`, `server.py`, `my.server.tar`) | Small Flask demo used to learn building images and exporting them as a tar |
| `price-fetcher/` (`fetch_prices.py`, `Dockerfile`) | **Current** price-fetcher source, image `price-fetcher-script:1.0.1` |
| `Dockerfile`, `fetch_prices.py` (in `~`) | Older price-fetcher version, kept for history only |
| `cronjobs`, `price-fetcher.tar` | Cron-in-container version and its exported image (Lab 2 registry check) |

### Kubernetes manifests (`production` and test namespaces)
| File | Purpose |
|---|---|
| `pod.yaml` | First echoserver Pod + ClusterIP Service (only the Service is still used; do not re-apply the Pod) |
| `echoserver-deployment.yaml` | echoserver as a Deployment with liveness/readiness probes and node affinity |
| `echoserver-2-deployment.yaml` | Second echoserver with pod anti-affinity |
| `echoserver-nodeport.yaml` | echoserver exposed as NodePort |
| `echoserver-gateway-route.yaml` | Gateway + HTTPRoute exposing echoserver via Cilium Gateway API |
| `pod-nginx.yaml`, `deployment-nginx.yaml` | nginx as bare Pod vs. managed Deployment |
| `deployment-price-fetcher.yaml`, `configmap-cron-schedule.yaml` | Earlier price-fetcher forms (cron inside a Deployment) |
| `cronjob-price-fetcher.yaml` | price-fetcher CronJob (final form, image `1.0.1`, env `HISTORY_SERVER_URI`) |
| `garage.toml`, `statefulset-garage.yaml` | Garage config (stored in a Secret) and StatefulSet using a Longhorn `volumeClaimTemplates` volume |
| `storage-class.yaml`, `pv-garage.yaml`, `pvc-garage.yaml` | Local-volume step that preceded Longhorn; kept for reference |
| `writer-pod.yaml` | Longhorn test Pod in `storage`, pinned to the control-plane node and kept running |
| `postgres-statefulset.yaml`, `postgres-service.yaml` | PostgreSQL StatefulSet + headless Service (networking experiment) |
| `network-policy.yaml` | Example NetworkPolicy for echoserver |
| `garage-network-policy.yaml` | Only the history-server may talk to Garage |

### History server (`history-server/`)
| File | Purpose |
|---|---|
| `app.py`, `requirements.txt`, `Dockerfile` | HTTP API (Boto3 to Garage) and its image build |
| `history-server.yaml` | Deployment + Service. Probes on `/health` port 8080, node affinity `custom-role=worker` |
| `garage-svc.yaml` | ClusterIP Service for Garage |
| `price-data-secret.yaml` | Secret with the Garage access key / secret key |

### Application server (`application-server/`)
| File | Purpose |
|---|---|
| `app.py`, `requirements.txt`, `Dockerfile` | Flask API: health check and sliding-window search for the cheapest period |
| `application-server.yaml` | Deployment (labels `app`, `microservice`, `app-version: "1.0"`, `containerPort: 8080`, probes) + ClusterIP Service on port 80 |

### Monitoring and logging (`monitoring/`)
| File | Purpose |
|---|---|
| `node-exporter.yaml` | DaemonSet exporting node metrics on port 9100 |
| `prometheus.yaml` | ServiceAccount + read-only ClusterRole, Prometheus StatefulSet (2Gi Longhorn volume) and NodePort Service 30090 |
| `prometheus-config.yaml` | Scrape jobs: node-exporter (node names as `instance`), kube-state-metrics, cAdvisor (through the API server), application-server (`production` only) |
| `grafana.yaml` | Grafana Deployment, 1Gi volume, NodePort Service 30000 |
| `loki.yaml` | Loki StatefulSet (10Gi volume, 7-day retention) and ClusterIP Service `loki-svc` on port 80 |
| `promtail.yaml` | Promtail DaemonSet reading `/var/log/pods`, with Kubernetes labels (namespace, pod, container) |
| `kube-state-metrics/` | Clone of the upstream repo; `examples/standard` was applied to `kube-system` (not in this repository) |

### Deployment strategies, Gateway and operators (`lab10/`)
| File | Purpose |
|---|---|
| `app-v1.yaml`, `app-v2.yaml` | Demo app (`my-app`, NodePort 30111) with **Recreate**, then **RollingUpdate** (`maxSurge: 1`, `maxUnavailable: 0`, 10 replicas) |
| `bg-v1.yaml`, `bg-v2.yaml` | **Blue/Green**: two Deployments; the Service selector picks the version, switched with `kubectl patch` |
| `canary-v1.yaml`, `canary-v2.yaml` | **Canary**: Service selects both versions; 3× v1 + 1× v2 sends about 25% of traffic to v2 |
| `dashboard-fixed.json` | Grafana dashboard *k8s-deployment-strategies* (requests per version), pointed at the `prometheus` data source |
| `appserver-gateway.yaml` | Gateway (port 31113) and HTTPRoute `appserver.172.17.91.89.nip.io` → `application-server` in `production` |
| `postgres-cluster.yaml` | CloudNativePG `Cluster`: 2 instances, CPU 200m/500m, memory 250Mi/512Mi, 2Gi Longhorn volumes |

The CloudNativePG operator itself is installed from the upstream manifest
(`https://raw.githubusercontent.com/cloudnative-pg/cloudnative-pg/release-1.30/releases/cnpg-1.30.1.yaml`,
applied with `kubectl apply --server-side`); it is not stored in this repository.

The Prometheus config also has a generic `kubernetes-pods` job: any Pod with the annotations
`prometheus.io/scrape: "true"` and `prometheus.io/port` is scraped automatically.

### Helm and CI/CD
| File / folder | Purpose |
|---|---|
| `sample/` | Practice chart (`helm create`), installed as `nginx-release` in `test` |
| `electricity-calculator-chart/` | **Git repository** pushed to GitLab. Contains the `electricity_calculator/` chart and `.gitlab-ci.yml`. Edit the chart here |
| `electricity_calculator/` (in `~`) | First working copy of the chart, superseded by the git repository |
| `gitlab-runner-role.yaml` | Role `admin-role` and token Secret for the `gitlab-runner` service account (rights only in `lab8`) |
| `gitlab-runner.kubeconfig` | Kubeconfig for that service account, stored in GitLab as the File variable `KUBECONFIG` |
| `custom-values.yaml` | Values for the GitLab runner Helm chart (GitLab URL, runner token, GitLab address pinning) |

The chart `electricity_calculator/` contains:

| File | Purpose |
|---|---|
| `Chart.yaml` | Chart name and versions |
| `values.yaml` | All settings in one place: images and tags, ports, resources, cron schedule, Garage secrets, `nodePortNumber: 30080` |
| `templates/` | Garage (Secret, ConfigMap, StatefulSet, Service), history-server and application-server (Deployment + Service each), application-server NodePort Service, price-fetcher CronJob |

Garage in the chart starts with `--single-node --default-bucket`, so it creates its own layout,
bucket and access key at startup. No manual `garage layout` or `garage bucket` commands are needed.

> **Security note:** these files contain secrets and must never go into a public repository:
> `garage.toml`, `history-server/price-data-secret.yaml`, the chart's `values.yaml` (Garage keys;
> the GitLab project is private for this reason), `gitlab-runner.kubeconfig` and
> `custom-values.yaml` (runner token).

## 6. What we have achieved so far

- Personal VM created in ETAIS, reachable over SSH, registered with the scoring server
  (consul, firewall/security groups, `scoring` user, root password, `/etc/identity`).
- Application containerized with `buildah`, run with `containerd`/`nerdctl`, local registry tested.
- Working multi-node Kubernetes cluster (control plane + 2 workers) with Cilium networking
  and Hubble UI.
- Workloads in use: Pod, Deployment, ConfigMap, Secret, CronJob, StatefulSet.
- The full application works end to end: the fetcher stores tomorrow's prices daily, the history
  server keeps them in Garage, and the application server answers "when is it cheapest?".
- Networking: ClusterIP, NodePort and headless Services, Gateway API (Cilium) and
  NetworkPolicies (including isolating Garage).
- Storage: Garage data survives Pod restarts and is replicated across nodes on Longhorn.
- Reliability: liveness and readiness probes, and deliberate Pod placement with node selectors,
  node affinity and pod anti-affinity.
- Packaging: the whole application is a Helm chart that installs and works with one command.
- CI/CD: every push to `main` on GitLab runs a pipeline in our own cluster:
  **test** (`helm lint`) → **deploy** (`helm upgrade` into `lab8`) → **validate**
  (curl the application server on NodePort 30080, expect HTTP 200).
- Observability: Prometheus collects node, Kubernetes-object and per-container metrics, Grafana
  shows them as dashboards, and Loki keeps the logs of every container in one searchable place.
  The application server reports its own start time and request counts per status code.
- Releases without downtime: compared Recreate (downtime), Ramped, Blue/Green and Canary while
  watching requests per version in Grafana. The application server in the Helm chart runs
  3 replicas with a rolling update (at most 2 unavailable), and in `production` it is reachable
  from outside through the Gateway API.
- Operators: CloudNativePG runs a 2-instance PostgreSQL cluster with replication, anti-affinity,
  Services and credentials (`cluster-postgresql-app` Secret) created automatically.

## 7. Roadmap (course topics)

| Week | Topic | Status |
|---|---|---|
| 1 | Environment setup, price fetcher script | Done |
| 2 | Containerization | Done |
| 3 | Kubernetes architecture and cluster setup | Done |
| 4 | Workloads, configuration, secrets | Done |
| 5 | Services, Gateway API, networking | Done |
| 6 | Storage and database management (PV/PVC, Longhorn) | Done |
| 7 | Container lifecycle (probes, scheduling), application server | Done |
| 8 | CI/CD with Helm and GitLab | Done |
| 9 | Monitoring and logging (Prometheus, Grafana, Loki) | Done |
| 10 | Deployment strategies and operators (CloudNativePG) | Done |
| 11-14 | Architecture patterns, cluster administration, security, summary | *(planned)* |

## 8. Known issues and lessons learned

**nerdctl containers stopped starting (Lab 2 checks red).**
Cilium owns `/etc/cni/net.d/` and renames other CNI configs to `*.cilium_bak`. nerdctl then failed
with `subnet 10.4.0.0/24 overlaps`. Fix: nerdctl's config lives in `/etc/nerdctl-cni/`, set via
`cni_netconfpath` in `/etc/nerdctl/nerdctl.toml`. The `registry` container (holding
`price-fetcher-service:latest`) must stay running for the Lab 2 checks.

**Garage stored nothing after the Longhorn migration.**
A new volume means an empty Garage. `garage layout assign` needs the **node ID** from
`garage status` (for example `3fd2e610aacf0de1`), not the Pod name. Without a layout, every
request fails with `Layout not ready` and the history server returns `null`. After a new key is
created, `price-data-secret` must be updated and history-server restarted.

**The fetcher ran but saved nothing.**
The CronJob was still using an old image without the POST code. What runs in the cluster is the
image tag, not the file on disk: new code needs a new tag (`1.0.1`). The fetcher now exits with an
error if Elering has no data or the POST fails, so failures are visible.

**Time zones.**
Hard-coded `21:00 UTC` is Estonian midnight only in summer. Use `ZoneInfo("Europe/Tallinn")`.

**A Lab 6 check turned red days later.**
`writer-pod` was a bare Pod: once deleted, nothing recreated it. It is now recreated from
`writer-pod.yaml`, pinned to the control-plane node, with an endless sleep loop.

**GitLab pipeline stuck in "pending".**
The runner logged `no route to host` for `172.17.66.72`: cluster DNS sometimes returned an
unreachable internal address for `gitlab.cs.ut.ee`. Fix in `custom-values.yaml`: pin the public
address `193.40.155.34` with `hostAliases` (runner Pod) and `runners.kubernetes.host_aliases`
(job Pods).

**Promtail crashed on the control-plane node (`too many open files`).**
The Linux inotify limit (`fs.inotify.max_user_instances = 128`) was too low for the busiest node.
Raised to 512 (and `max_user_watches` to 524288) in `/etc/sysctl.d/99-inotify.conf`. Apply the same
on a worker if its Promtail shows the error.

**Loki rejected logs on first start.**
`timestamp too old` and `429 rate limit` errors are Promtail sending the old log backlog. Lines older
than 7 days are refused by design; the errors stop once the backlog is sent.

**Only 4 prices stored for the next day.**
At 12:00 UTC Elering had not yet published the whole next day. The CronJob now runs at 13:00 UTC.
If a day is incomplete, run the job again by hand; the history server overwrites that day.

**Prometheus volume size cannot be changed later.**
`volumeClaimTemplates` of a StatefulSet are immutable, so choose the size before the first apply.

**Gateways stuck at `PROGRAMMED False` (`Address not ready yet`).**
The Cilium setting `gateway-api-hostnetwork-enabled` had been reset to `false`, so every Gateway got a
`LoadBalancer` Service waiting forever for an external IP. Fixed with
`cilium config set gateway-api-hostnetwork-enabled true` and restarting `cilium-operator` and the `cilium`
DaemonSet. A later `cilium upgrade` or `cilium hubble enable` can reset it again: check it afterwards, and
check that `hubble-ui` is still NodePort 31000.

**Hubble Relay restarting for weeks.**
Its log showed `connection refused` to `hubble-peer`, although Hubble was enabled on all agents. The Pod
never recovered by itself; `kubectl rollout restart deployment hubble-relay -n kube-system` (with Cilium
healthy) fixed it.

**Large operator manifests.**
The CloudNativePG manifest (over 20,000 lines, 11 CRDs) needs `kubectl apply --server-side`; some CRDs are
too large for a normal client-side apply.

**General rules.**
- Read the real error (`kubectl logs`, `kubectl describe`, `journalctl`) before changing anything.
- Check the scoring page after every lab: later labs can break earlier checks.
- A green check does not always mean the system works end to end; test the data flow.

## 9. Useful commands

```bash
# Cluster state
kubectl get nodes --show-labels
kubectl get pods -A -o wide
kubectl get all -n production

# Application (production)
kubectl create job --from=cronjob/price-fetcher pf-manual -n production
kubectl logs -l job-name=pf-manual -n production
HS_IP=$(kubectl get svc history-server -n production -o jsonpath='{.spec.clusterIP}')
curl "http://$HS_IP/api/prices?day=$(date -d tomorrow +%F)"
AS_IP=$(kubectl get svc application-server -n production -o jsonpath='{.spec.clusterIP}')
curl "http://$AS_IP/api/optimal-prices/?length=3&day=$(date -d tomorrow +%F)"

# Garage
kubectl exec -n production garage-0 -- /garage status
kubectl exec -n production garage-0 -- /garage bucket info price-data

# Storage
kubectl get storageclass
kubectl get pvc -A

# Helm
helm list -A
helm history electricity-calculator -n lab8
helm rollback electricity-calculator <revision> -n lab8

# CI/CD
kubectl logs -n gitlab-ci deploy/gitlab-runner --tail=30
curl http://172.17.91.89:30080/api/health

# Gateway and operators
kubectl get gateway,httproute -A
curl http://appserver.172.17.91.89.nip.io:31113/api/health
kubectl get cluster -n lab10                       # CloudNativePG: READY 2, healthy
kubectl describe secret cluster-postgresql-app -n lab10

# Monitoring
curl -s http://172.17.91.89:30090/api/v1/targets | jq -r '.data.activeTargets[] | "\(.labels.job)  \(.labels.instance)  \(.health)"'
curl -X POST http://172.17.91.89:30090/-/reload        # after changing prometheus-config.yaml
curl -s http://$AS_IP/metrics | grep ^application_server
for ns in monitoring grafana loki; do kubectl get pods -n $ns; done

# Network / health
cilium status
sudo nerdctl ps
```
