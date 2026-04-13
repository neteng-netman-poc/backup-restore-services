# Backup & Restore Service

A Flask REST API for managing network router configuration backups. It stores versioned configs in MongoDB across multiple lifecycle stages (beta, golden running, golden, nightly) and exposes endpoints for Jenkins pipelines and a frontend to push, promote, rollback, and query configurations.

## Architecture

```
Jenkins Pipeline / Frontend
        |
        v
  Flask API (:5555)
        |
        v
  MongoDB (:27017)
    └── network_backups
         ├── beta_configs
         ├── golden_running_configs
         ├── golden_configs
         └── nightly_build_configs
```

### Config Lifecycle

Configs move through four collections representing their validation stage:

| Collection | Purpose | Trigger |
|---|---|---|
| `beta_configs` | Staging area for new/changed configs awaiting test results | Jenkins pipeline on config change |
| `golden_running_configs` | Verified configs that passed all tests | Jenkins pipeline after tests pass |
| `golden_configs` | Manually promoted long-term reference configs | Engineer-triggered via Jenkins |
| `nightly_build_configs` | Automated nightly snapshots of running configs | Jenkins nightly cron job |

**Promotion flow:**

```
New config --> beta_configs --[tests pass]--> golden_running_configs --[manual]--> golden_configs
                             |
                             |--[tests fail]--> rollback to latest golden_running_configs
```

## Prerequisites

- Docker and Docker Compose **or**
- Python 3.11+ and a running MongoDB instance

## Quick Start

### With Docker Compose (recommended)

```bash
docker-compose up -d
```

This starts both the API server and MongoDB. The API is available at `http://localhost:5555`.

### Without Docker

1. Start a MongoDB instance on `localhost:27017` (or set `MONGO_URI`).

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Run the server:
   ```bash
   python app.py
   ```

4. (Optional) Seed sample data for routers R1-R5:
   ```bash
   python test_init.py
   ```

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `MONGO_URI` | `mongodb://127.0.0.1:27017` | MongoDB connection string |

## API Endpoints

Interactive Swagger UI is available at `http://localhost:5555/swagger`.

### POST `/api/config/push-beta`

Push a new router config to the beta staging collection.

**Request body:**
```json
{
  "router_hostname": "nyc-core-rtr-01",
  "router_management_ip": "192.168.100.10",
  "backed_up_config": "<full show running-config output>"
}
```

**Response (201):**
```json
{
  "status": "success",
  "message": "Config pushed to beta collection",
  "beta_id": "<mongo _id>"
}
```

---

### POST `/api/config/promote-beta`

Promote the latest beta config to golden running config. Called after all tests pass. Deletes all beta configs for the router.

**Request body:**
```json
{
  "router_hostname": "nyc-core-rtr-01"
}
```

**Response (200):**
```json
{
  "status": "success",
  "message": "Beta config promoted to golden running config",
  "golden_running_id": "<mongo _id>"
}
```

---

### GET `/api/config/rollback?router_hostname=nyc-core-rtr-01`

Retrieve the latest golden running config for rollback when beta tests fail. Also cleans up all failed beta configs for the router.

**Response (200):**
```json
{
  "status": "success",
  "router_hostname": "nyc-core-rtr-01",
  "router_management_ip": "192.168.100.10",
  "backup_timestamp": "2026-04-11T23:00:00",
  "backed_up_config": "<full show running-config output>"
}
```

---

### POST `/api/config/nightly-backup`

Save a nightly backup of a router's running config.

**Request body:**
```json
{
  "router_hostname": "nyc-core-rtr-01",
  "router_management_ip": "192.168.100.10",
  "backed_up_config": "<full show running-config output>"
}
```

**Response (201):**
```json
{
  "status": "success",
  "message": "Nightly backup saved",
  "nightly_id": "<mongo _id>"
}
```

---

### POST `/api/config/promote-golden`

Promote the latest golden running config to the permanent golden config collection. Manually triggered by an engineer.

**Request body:**
```json
{
  "router_hostname": "nyc-core-rtr-01"
}
```

**Response (200):**
```json
{
  "status": "success",
  "message": "Golden running config promoted to golden config",
  "golden_id": "<mongo _id>"
}
```

---

### GET `/api/config/all?router_hostname=nyc-core-rtr-01`

Get the latest config from every collection for a given router. Used by the frontend.

**Response (200):**
```json
{
  "status": "success",
  "router_hostname": "nyc-core-rtr-01",
  "configs": {
    "beta_configs": { "router_hostname": "...", "router_management_ip": "...", "backup_timestamp": "...", "backed_up_config": "..." },
    "golden_running_configs": { "..." },
    "golden_configs": null,
    "nightly_build_configs": { "..." }
  }
}
```

All endpoints return `400` for missing required fields and `404` when no matching config exists.

## Project Structure

```
.
├── app.py              # Flask application and route definitions
├── db_ops.py           # MongoDB operations (DBops class)
├── models.py           # RouterBackupModel dataclass
├── static/
│   └── swagger.json    # OpenAPI 3.0 spec
├── test_init.py        # Database seed script (routers R1-R5)
├── test.py             # Test suite
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```
