# Flagged — Stage 4 Setup: Hybrid (VM Database + Image + Kubernetes)

> **CET 322:** Stage 4 — *Hybrid* (Week 12 · 3 marks · reuses Stages 1–3, zero code changes)
> **Related:** [`Stage 1`](./SETUP_STAGE1_VM.md) · [`Stage 2`](./SETUP_STAGE2_CONTAINERS.md) · [`Stage 3`](./SETUP_STAGE3_KUBERNETES.md)

Combine all three models: **PostgreSQL 16** on the separate Stage 1 VM (`flagged-db-vm`, `<DB_VM_IP>`), the Stage 2 **`flagged-app:1.0`** image, and a **2-replica (scalable to 4)** Kubernetes Deployment in namespace **`flagged-hybrid`** (no DB Pod in-cluster).

```mermaid
flowchart LR
    Browser["Host Browser"] --> Svc["Service: flagged-app-svc (NodePort :30081 -> :8000)"]
    subgraph K8s["minikube (namespace: flagged-hybrid)"]
        Svc --> P1["Pod: flagged-app (flagged-app:1.0)"]
        Svc --> P2["Pod: flagged-app (flagged-app:1.0)"]
    end
    subgraph VM["Separate VM: flagged-db-vm (<DB_VM_IP>)"]
        DB["PostgreSQL 16 (flagged DB + BYTEA photos)"]
    end
    P1 -->|"TCP <DB_VM_IP>:5432"| DB
    P2 -->|"TCP <DB_VM_IP>:5432"| DB
```

- **Why DB on a VM?** Decouples persistent state from disposable Pods for predictable storage, backups, and OS firewalling (like managed cloud DBs).
- **Why container image?** Same immutable Python 3.12 + `static/` + `model/department_model.joblib` runtime on every replica.
- **Why app on Kubernetes?** Flagged is 100% stateless (JWT auth, photos in `BYTEA`, RAM exports), so Kubernetes can freely scale and self-heal Pods with zero data loss.

**Prerequisites:** `flagged-db-vm` running on VMware (`listen_addresses = '*'`, `pg_hba.conf` + `ufw` allowing `<LAN_SUBNET>` on `5432/tcp`), `flagged-app:1.0` loaded in `minikube`, and `minikube` running. *(Use `<DB_VM_IP>` from `ip -brief address` on `flagged-db-vm`, and power off `flagged-app-vm` during demos so only Kubernetes serves traffic.)*

---

## 1. Verify Cluster → DB VM Connectivity

```bash
# Host check (PowerShell: Test-NetConnection <DB_VM_IP> -Port 5432)
nc -zv <DB_VM_IP> 5432

# Real check from inside minikube (expect inet_server_addr = <DB_VM_IP>)
kubectl run db-vm-check --rm -it --restart=Never --image=postgres:16 -- \
  psql "postgresql://flagged_user:flagged_dev_pass@<DB_VM_IP>:5432/flagged" \
  -c "SELECT current_user, current_database(), inet_server_addr();"
```
> *If the Pod times out:* inspect `ufw` and `/var/log/postgresql/postgresql-16-main.log` for the NATed source IP that `minikube` uses, and allow that IP/subnet in `pg_hba.conf` + `ufw`. *(PDF p.3 accepted alternative: run `minikube` inside a VM with TA agreement in Week 11.)*

---

## 2. Namespace & Secret (`flagged-hybrid`)

```bash
kubectl create namespace flagged-hybrid
minikube image load flagged-app:1.0

JWT_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
kubectl -n flagged-hybrid create secret generic flagged-hybrid-secrets \
  --from-literal=DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@<DB_VM_IP>:5432/flagged \
  --from-literal=JWT_SECRET="$JWT_SECRET"
```
*(PowerShell: set `$JWT_SECRET` and replace `\` with `` ` ``.)*

---

## 3. Hybrid YAML Manifests (`k8s-hybrid/`)

### `k8s-hybrid/01-configmap.yaml`
```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: flagged-hybrid-config
  namespace: flagged-hybrid
data:
  JWT_EXPIRE_MINUTES: "120"
  DB_POOL_SIZE: "5"        # 4 replicas * (5 + 10) = 60 < Postgres max_connections (100)
  DB_MAX_OVERFLOW: "10"
  BCRYPT_ROUNDS: "10"
  MAX_UPLOAD_MB: "5"
  APP_PORT: "8000"
  AUTO_INIT_DB: "true"     # Idempotent (IF NOT EXISTS) + advisory lock 322001
  SHOW_DEMO_CREDENTIALS: "true"
```

### `k8s-hybrid/02-flagged-app.yaml`
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: flagged-app
  namespace: flagged-hybrid
spec:
  replicas: 2
  selector:
    matchLabels:
      app: flagged-app
  template:
    metadata:
      labels:
        app: flagged-app
    spec:
      containers:
        - name: flagged-app
          image: flagged-app:1.0
          imagePullPolicy: IfNotPresent
          ports: [{containerPort: 8000}]
          envFrom:
            - configMapRef: {name: flagged-hybrid-config}
          env:
            - name: DATABASE_URL
              valueFrom: {secretKeyRef: {name: flagged-hybrid-secrets, key: DATABASE_URL}}
            - name: JWT_SECRET
              valueFrom: {secretKeyRef: {name: flagged-hybrid-secrets, key: JWT_SECRET}}
          readinessProbe:
            httpGet: {path: /health, port: 8000}
            initialDelaySeconds: 10
            periodSeconds: 5
            failureThreshold: 6
          livenessProbe:
            tcpSocket: {port: 8000}
            initialDelaySeconds: 20
            periodSeconds: 10
            failureThreshold: 3
          resources:
            requests: {cpu: 100m, memory: 256Mi}
            limits: {cpu: 500m, memory: 512Mi}
---
apiVersion: v1
kind: Service
metadata:
  name: flagged-app-svc
  namespace: flagged-hybrid
spec:
  type: NodePort          # Uses 30081 so it doesn't collide with Stage 3 (30080)
  selector: {app: flagged-app}
  ports: [{port: 8000, targetPort: 8000, nodePort: 30081}]
```

---

## 4. Deploy, Verify & Prove Persistence

```bash
kubectl apply -f k8s-hybrid/01-configmap.yaml -f k8s-hybrid/02-flagged-app.yaml
kubectl -n flagged-hybrid rollout status deployment/flagged-app
kubectl get all -n flagged-hybrid     # Confirms NO Postgres Pod in flagged-hybrid

# Expose (keep terminal open; alternative: kubectl -n flagged-hybrid port-forward svc/flagged-app-svc 8001:8000)
minikube service flagged-app-svc -n flagged-hybrid --url
```

Stage 1's seeded data appears immediately (no re-seed needed unless empty: `kubectl -n flagged-hybrid exec deploy/flagged-app -- python scripts/seed.py --reset`). Confirm active connections on `flagged-db-vm`:
```bash
sudo -u postgres psql -d flagged -c "SELECT client_addr, state, count(*) FROM pg_stat_activity WHERE datname = 'flagged' GROUP BY client_addr, state;"
```

**Final demo / Checkpoint 3 sequence:**
1. Scale `2 → 4`: `kubectl -n flagged-hybrid scale deployment/flagged-app --replicas=4`
2. In the browser, create a post with a photo (e.g., `"Hybrid persistence check"`).
3. Delete a TA-chosen Pod (`kubectl -n flagged-hybrid delete pod <name>`) — service stays up and ReplicaSet replaces it.
4. Stronger proof — delete **all** app Pods and verify data remains on `flagged-db-vm`:
   ```bash
   kubectl -n flagged-hybrid delete pods -l app=flagged-app
   kubectl -n flagged-hybrid rollout status deployment/flagged-app
   # On flagged-db-vm:
   sudo -u postgres psql -d flagged -c "SELECT id, title FROM posts WHERE title = 'Hybrid persistence check';"
   ```

---

## 5. Measurements, Cleanup & Troubleshooting

- **Table 7 metrics:** rollout time to 2/2 Ready · `flagged-app:1.0` image + DB VM disk · `kubectl -n flagged-hybrid top pods` + `free -h` on `flagged-db-vm` · Pod deletion = zero data loss · 1 command to run 4 copies.
- **TA questions (Table 10):** *Why DB on VM?* Stateful data stays outside disposable Pods with direct OS/backup control. *How does the app find it?* `DATABASE_URL` in `flagged-hybrid-secrets` points to `<DB_VM_IP>:5432`.
- **Cleanup (keeps DB VM data intact):** `kubectl delete namespace flagged-hybrid`

| Symptom | Fix |
| :--- | :--- |
| `/health` returns `503` or hangs | Run `db-vm-check` Pod (Section 1); check `ufw`, `listen_addresses`, and `pg_hba.conf`. |
| `no pg_hba.conf entry for host "<ip>"` | Add the logged IP/subnet to `pg_hba.conf` + `ufw` and reload PostgreSQL. |
| `ImagePullBackOff` | Run `minikube image load flagged-app:1.0`. |
| `too many clients already` at 4 replicas | Keep `DB_POOL_SIZE: "5"` and `DB_MAX_OVERFLOW: "10"`. |
| Stage 1 data missing | Verify `DATABASE_URL` points to `flagged-db-vm`'s IP and `/flagged`. |
