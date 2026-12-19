# Flagged — Stage 1 Setup: Two Ubuntu VMs (VMware + Nginx)

> **CET 322:** Stage 1 — *Virtual Machine* (Week 10 · 2 marks · Lecture 3, Labs 1–2)
> **Related:** [`docs/SETUP.md`](./SETUP.md) · [`Stage 2`](./SETUP_STAGE2_CONTAINERS.md) · [`Stage 3`](./SETUP_STAGE3_KUBERNETES.md) · [`Stage 4`](./SETUP_STAGE4_HYBRID.md)

Deploy **Flagged** across **two Ubuntu Server 24.04 LTS VMs on VMware** (`flagged-db-vm`, reused in [Stage 4](./SETUP_STAGE4_HYBRID.md), and `flagged-app-vm` served via Nginx). Base app/DB steps are extracted from [`docs/SETUP.md`](./SETUP.md).

> [!IMPORTANT]
> Replace placeholder passwords, generate a fresh `JWT_SECRET`, and never commit `.env` (PDF Section 9).

```mermaid
flowchart LR
    Browser["Host Browser"] -->|"HTTP :80"| Nginx["Nginx (flagged-app-vm: <APP_VM_IP>)"]
    Nginx -->|"127.0.0.1:8000"| App["FastAPI + Uvicorn (1 worker)"]
    App -->|"TCP :5432"| DB["PostgreSQL 16 (flagged-db-vm: <DB_VM_IP>)"]
```

**Prerequisites:** VMware Workstation/Player/Fusion, Ubuntu Server 24.04 LTS ISO *(ships Python 3.12 + PostgreSQL 16)*, OpenSSH enabled on both VMs (`2 vCPU, 2 GB RAM, 20 GB disk` each).

---

## 1. VMware Setup & Networking

1. On **both** VMs (**VM → Settings → Network Adapter**): keep **Adapter 1: NAT** *(internet)* and add **Adapter 2: Bridged** *(check **Replicate physical network connection state** on laptops)*.
2. Install Ubuntu Server 24.04 LTS on both VMs and set hostnames:
   ```bash
   sudo hostnamectl set-hostname flagged-db-vm   # on DB VM
   sudo hostnamectl set-hostname flagged-app-vm  # on App VM
   ```
3. Run `ip -brief address` on each VM to note `<DB_VM_IP>`, `<APP_VM_IP>`, and your LAN subnet `<LAN_SUBNET>` *(e.g., `192.168.1.0/24`)*.
4. Confirm connectivity:
   ```bash
   ping -c 2 <DB_VM_IP>   # from flagged-app-vm
   ping <APP_VM_IP>       # from host machine
   ```

> *If Bridged gets no IP or picks the wrong NIC:* open **Edit → Virtual Network Editor → `VMnet0`** and choose your active Wi-Fi/Ethernet adapter. *(If campus Wi-Fi blocks bridging, use `VMnet8` NAT port forwarding instead.)*

---

## 2. Database VM Setup (`flagged-db-vm`)

```bash
# Install PostgreSQL 16 (extracted from docs/SETUP.md)
sudo apt update && sudo apt install -y postgresql-16
sudo systemctl enable --now postgresql && psql --version

# Create user + dev & pytest databases
sudo -u postgres psql -c "CREATE USER flagged_user WITH PASSWORD 'flagged_dev_pass';" \
  -c "CREATE DATABASE flagged OWNER flagged_user;" \
  -c "CREATE DATABASE flagged_test OWNER flagged_user;"
```
*(If a DB already existed without `OWNER flagged_user`, run `GRANT ALL ON SCHEMA public TO flagged_user;` in both DBs. Avoid unencoded URL characters like `@ : / # ? %` in passwords.)*

Allow remote connections (for `flagged-app-vm` and [Stage 4](./SETUP_STAGE4_HYBRID.md)):
1. In `/etc/postgresql/16/main/postgresql.conf`, set `listen_addresses = '*'` *(optional: `max_connections = 200` if keeping large pools at 4 replicas)*.
2. Append to `/etc/postgresql/16/main/pg_hba.conf`:
   ```text
   host    flagged         flagged_user    <LAN_SUBNET>    scram-sha-256
   host    flagged_test    flagged_user    <LAN_SUBNET>    scram-sha-256
   ```
3. Restart and open port `5432` in `ufw` *(allow SSH first!)*:
   ```bash
   sudo systemctl restart postgresql && ss -tlnp | grep 5432
   sudo ufw allow OpenSSH
   sudo ufw allow from <LAN_SUBNET> to any port 5432 proto tcp
   sudo ufw --force enable
   ```

> **Tip:** Snapshot `flagged-db-vm` once Stage 1 works — Stage 4 connects directly to it.

---

## 3. Application VM Setup (`flagged-app-vm`)

```bash
# Install runtime tools & verify remote DB connectivity
sudo apt update && sudo apt install -y python3.12 python3.12-venv python3-pip git nginx postgresql-client curl
psql -U flagged_user -h <DB_VM_IP> -p 5432 -d flagged -c "SELECT current_user, current_database(), inet_server_addr();"

# Clone repo, create venv, install deps (omit -r requirements-dev.txt if skipping pytest)
git clone <YOUR_REPO_URL> ~/Flagged && cd ~/Flagged
python3.12 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip && pip install -r requirements.txt -r requirements-dev.txt
```
*(Or use `uv venv --python 3.12 && source .venv/bin/activate && uv pip install -r requirements.txt -r requirements-dev.txt`. Runtime packages include `scikit-learn==1.8.0` and `joblib` for department suggestions.)*

### Configure `.env`

Copy `.env.example` → `.env`, generate a secret with `python -c "import secrets; print(secrets.token_hex(32))"`, and set *(full variable reference in [`docs/SETUP.md`](./SETUP.md))*:

```env
DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@<DB_VM_IP>:5432/flagged
TEST_DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@<DB_VM_IP>:5432/flagged_test
JWT_SECRET=<PASTE_64_CHAR_HEX>
JWT_EXPIRE_MINUTES=120
DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20
BCRYPT_ROUNDS=10
MAX_UPLOAD_MB=5
APP_PORT=8000
AUTO_INIT_DB=true
SHOW_DEMO_CREDENTIALS=true
```

### Initialize & Seed the Remote DB

```bash
python scripts/init_db.py           # Expect: Database schema initialized successfully.
python scripts/seed.py --reset   # 50 curated posts with cached real photos (skips any failed URL)
```
**Demo logins:** `amina.saleh@campus.edu` (28 students) / **`DemoStudent!2026`** · `nadia.mansour@campus.edu` (`IT`), `tariq.haddad@campus.edu` (`Facilities`), `layla.darwish@campus.edu` (`Student Affairs`), `karim.nasser@campus.edu` (`Academic Affairs`), `omar.khalil@campus.edu` (`Campus Services`) / **`DemoOfficial!2026`**.

---

## 4. Run Uvicorn + Nginx Reverse Proxy

Run Uvicorn in a terminal *(keep it open; bind to `127.0.0.1` so external traffic goes through Nginx)*:
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Create `/etc/nginx/sites-available/flagged`:
```nginx
server {
    listen 80;
    server_name _;
    client_max_body_size 10M;   # Prevents 413 on MAX_UPLOAD_MB=5 photo uploads

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }
}
```
```bash
sudo rm -f /etc/nginx/sites-enabled/default
sudo ln -sf /etc/nginx/sites-available/flagged /etc/nginx/sites-enabled/flagged
sudo nginx -t && sudo systemctl enable --now nginx && sudo systemctl reload nginx
sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw --force enable
```

---

## 5. Verify & Optional Tests

Open from your **host browser**: `http://<APP_VM_IP>/health` (expect `{"status":"ok","db":"connected","host":"flagged-app-vm"}`), `/` (feed), `/auth`, `/official`, and `/docs`.

Confirm data lives on `flagged-db-vm`: `sudo -u postgres psql -d flagged -c "SELECT count(*) FROM posts;"`

Optional automated tests on `flagged-app-vm`: `source ~/Flagged/.venv/bin/activate && pytest -v` *(requires `flagged_test` DB; exit venv with `deactivate`)*.

---

## 6. Measurements, Checkpoint & Troubleshooting

- **Table 7 metrics:** boot + start `uvicorn` → `/health` time · `df -h /` + `.vmdk` disk size · `free -h` idle RAM on both VMs · stop `uvicorn` (`Ctrl+C`) → Nginx returns **`502 Bad Gateway`** · effort to clone/configure 3 more app VMs.
- **TA questions (Table 10):** *Hypervisor role?* Virtualizes hardware so each VM runs an isolated OS kernel. *Why separate DB VM?* Isolates state from the web tier and lets Stage 4 reuse it.

| Symptom | Fix |
| :--- | :--- |
| `connection refused` / timeout to `:5432` | Set `listen_addresses = '*'`, restart PostgreSQL, check `ss -tlnp \| grep 5432` and `ufw status`. |
| `no pg_hba.conf entry for host ...` | Add the App VM subnet (`scram-sha-256`) to `pg_hba.conf` and restart PostgreSQL. |
| Nginx `502 Bad Gateway` | Confirm `uvicorn` is running and `curl http://127.0.0.1:8000/health` works on `flagged-app-vm`. |
| Photo upload `413` | Add `client_max_body_size 10M;` in Nginx and reload. |
| `ValueError: DATABASE_URL` / `JWT_SECRET` | Copy `.env.example` → `.env` and fill required values. |
| VMware Bridged has no IP / unreachable | Select your active NIC in Virtual Network Editor (`VMnet0`) or fall back to `VMnet8` NAT port forwarding. |
