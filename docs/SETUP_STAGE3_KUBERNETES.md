# Flagged — Stage 3 Setup: Kubernetes (`minikube`)

> **CET 322:** Stage 3 — *Kubernetes* (Week 11 · 4 marks · Lecture 5 & K8s lab)
> **Related:** [`docs/SETUP.md`](./SETUP.md) · [`Stage 1`](./SETUP_STAGE1_VM.md) · [`Stage 2`](./SETUP_STAGE2_CONTAINERS.md) · [`Stage 4`](./SETUP_STAGE4_HYBRID.md)

Deploy **Flagged** on **`minikube`** with **2 replicas** behind a **Service**, PostgreSQL 16 on a PVC, self-healing, and one-command scaling (`2 → 4`). Save the YAML below in `k8s/` (keep secrets out of Git by creating `flagged-secrets` imperatively).

```mermaid
flowchart LR
    Browser["Host Browser"] --> Svc["Service: flagged-app-svc (NodePort :30080 -> :8000)"]
    subgraph Minikube["minikube Cluster"]
        Svc --> P1["Pod: flagged-app (Replica 1)"]
        Svc --> P2["Pod: flagged-app (Replica 2)"]
        P1 -->|"flagged-db:5432"| DBSvc["Service: flagged-db (ClusterIP :5432)"]
        P2 -->|"flagged-db:5432"| DBSvc
        DBSvc --> DBPod["Pod: flagged-db (postgres:16)"]
        DBPod --- PVC[("PVC: flagged-pgdata-pvc (2Gi)")]
    end
```

**Prerequisites:** Docker Desktop/Engine, `minikube`, `kubectl`, and local image `flagged-app:1.0` *(from [Stage 2](./SETUP_STAGE2_CONTAINERS.md); else `docker build -t flagged-app:1.0 .`)*.

---

## 1. Start `minikube`, Load Image & Create Secret

```bash
minikube start --driver=docker --cpus=2 --memory=4096   # --memory=3072 min for 4 replicas
minikube image load flagged-app:1.0
```
*(Optional for `kubectl top pods`: `minikube addons enable metrics-server`.)*

Create the Secret imperatively (Bash/Zsh — PowerShell: set `$JWT_SECRET` and replace `\` with `` ` ``):
```bash
JWT_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
kubectl create secret generic flagged-secrets \
  --from-literal=POSTGRES_USER=flagged_user \
  --from-literal=POSTGRES_PASSWORD=flagged_dev_pass \
  --from-literal=POSTGRES_DB=flagged \
  --from-literal=DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@flagged-db:5432/flagged \
  --from-literal=JWT_SECRET="$JWT_SECRET"
```

---

## 2. YAML Manifests (`k8s/`)

### `k8s/01-postgres.yaml`
```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: flagged-pgdata-pvc
spec:
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: 2Gi
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: flagged-db
spec:
  replicas: 1
  strategy:
    type: Recreate   # Avoid two Postgres Pods locking one RWO PVC
  selector:
    matchLabels:
      app: flagged-db
  template:
    metadata:
      labels:
        app: flagged-db
    spec:
      containers:
        - name: postgres
          image: postgres:16
          ports: [{containerPort: 5432}]
          env:
            - name: POSTGRES_USER
              valueFrom: {secretKeyRef: {name: flagged-secrets, key: POSTGRES_USER}}
            - name: POSTGRES_PASSWORD
              valueFrom: {secretKeyRef: {name: flagged-secrets, key: POSTGRES_PASSWORD}}
            - name: POSTGRES_DB
              valueFrom: {secretKeyRef: {name: flagged-secrets, key: POSTGRES_DB}}
          volumeMounts:
            - {name: pgdata, mountPath: /var/lib/postgresql/data, subPath: postgres}
          readinessProbe:
            exec: {command: ["sh", "-c", "pg_isready -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\""]}
            initialDelaySeconds: 5
            periodSeconds: 5
          resources:
            requests: {cpu: 100m, memory: 256Mi}
            limits: {cpu: 500m, memory: 512Mi}
      volumes:
        - name: pgdata
          persistentVolumeClaim: {claimName: flagged-pgdata-pvc}
---
apiVersion: v1
kind: Service
metadata:
  name: flagged-db
spec:
  type: ClusterIP
  selector: {app: flagged-db}
  ports: [{port: 5432, targetPort: 5432}]
```

### `k8s/02-configmap.yaml`
```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: flagged-config
data:
  JWT_EXPIRE_MINUTES: "120"
  DB_POOL_SIZE: "5"        # 4 replicas * (5 + 10) = 60 < Postgres max_connections (100)
  DB_MAX_OVERFLOW: "10"
  BCRYPT_ROUNDS: "10"
  MAX_UPLOAD_MB: "5"
  APP_PORT: "8000"
  AUTO_INIT_DB: "true"     # Safe across replicas via pg_advisory_xact_lock(322001)
  SHOW_DEMO_CREDENTIALS: "true"
```

### `k8s/03-flagged-app.yaml`
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: flagged-app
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
            - configMapRef: {name: flagged-config}
          env:
            - name: DATABASE_URL
              valueFrom: {secretKeyRef: {name: flagged-secrets, key: DATABASE_URL}}
            - name: JWT_SECRET
              valueFrom: {secretKeyRef: {name: flagged-secrets, key: JWT_SECRET}}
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
spec:
  type: NodePort
  selector: {app: flagged-app}
  ports: [{port: 8000, targetPort: 8000, nodePort: 30080}]
```

---

## 3. Deploy, Seed & Access

```bash
kubectl apply -f k8s/01-postgres.yaml && kubectl rollout status deployment/flagged-db
kubectl apply -f k8s/02-configmap.yaml -f k8s/03-flagged-app.yaml
kubectl rollout status deployment/flagged-app
kubectl get deployments,replicasets,pods,svc,pvc

# Seed once (all replicas share flagged-db)
kubectl exec deploy/flagged-app -- python scripts/seed.py --reset

# Expose on Windows/macOS Docker driver (keep terminal open)
minikube service flagged-app-svc --url
# Alternative: kubectl port-forward svc/flagged-app-svc 8000:8000
```

Verify load-balancing across Pod hostnames *(replace `<SERVICE_URL>` with the URL printed by `minikube service`, or `http://127.0.0.1:8000` if using `port-forward`)*:
```bash
# Bash: for i in $(seq 1 10); do curl -s -H "Connection: close" <SERVICE_URL>/health; echo; done
# PowerShell: 1..10 | ForEach-Object { (Invoke-RestMethod <SERVICE_URL>/health).host }
```

---

## 4. Self-Healing & Scaling

- **Self-healing:** delete one Pod and watch the **ReplicaSet** replace it automatically:
  ```bash
  kubectl get pods -l app=flagged-app
  kubectl delete pod <flagged-app-pod-name>
  kubectl get pods -l app=flagged-app -w
  ```
- **Scale `2 → 4` in one command:**
  ```bash
  kubectl scale deployment/flagged-app --replicas=4
  kubectl rollout status deployment/flagged-app
  ```
  Re-run the `/health` loop to see **4 distinct Pod hostnames** (`X-Served-By`). Scale back with `--replicas=2`.

---

## 5. Measurements, Fallback & Troubleshooting

- **Table 7 metrics:** rollout time to 2/2 Ready · `minikube image ls` / `docker system df` · `kubectl top pods` *(needs `metrics-server`)* · Pod deletion stays up via surviving replica · 1 command to run 4 copies.
- **TA questions (Table 10):** *What replaced the Pod?* The `ReplicaSet` controlled by the `Deployment`. *What does the Service do?* Stable IP/DNS + load balancing across healthy Pods passing `readinessProbe`.
- **Hardware fallback (PDF p.4):** request a lab machine first; otherwise submit these YAML files + short design explanation.
- **Cleanup (optional; Stage 4 uses a separate namespace):** `kubectl delete -f k8s/ && kubectl delete secret flagged-secrets`

| Symptom | Fix |
| :--- | :--- |
| `ImagePullBackOff` / `ErrImagePull` | Run `minikube image load flagged-app:1.0` with `imagePullPolicy: IfNotPresent`. |
| Pods `0/1` or `CrashLoopBackOff` | Check `kubectl describe pod` / `kubectl logs`; verify `flagged-db` Ready & `flagged-secrets` exists. |
| `Pending` (`Insufficient memory`) | Start `minikube` with `--memory=4096` (or lower memory requests). |
| Cannot open `<minikube-ip>:30080` | Use `minikube service flagged-app-svc --url` or `kubectl port-forward`. |
| `too many clients already` at 4 replicas | Keep `DB_POOL_SIZE: "5"` and `DB_MAX_OVERFLOW: "10"` in `02-configmap.yaml`. |
