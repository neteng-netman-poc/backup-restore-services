"""
Backup & Restore Service — Flask API
=====================================
All endpoints are designed to be triggered by a Jenkins pipeline.
Every endpoint documents its expected INPUT (request body) and OUTPUT (response).
"""

import os

from flask import Flask, request, jsonify
from flask_swagger_ui import get_swaggerui_blueprint
from flask_cors import CORS
from datetime import datetime

from db_ops import DBops
from models import RouterBackupModel


app = Flask(__name__, static_folder="static")
app.url_map.strict_slashes = False
CORS(app)

# ------------------------------------------------------------------ #
#  Swagger UI                                                         #
# ------------------------------------------------------------------ #
SWAGGER_URL = "/swagger"
API_URL = "/static/swagger.json"

swaggerui_blueprint = get_swaggerui_blueprint(
    SWAGGER_URL,
    API_URL,
    config={"app_name": "Backup & Restore Service"},
)
app.register_blueprint(swaggerui_blueprint, url_prefix=SWAGGER_URL)

# ------------------------------------------------------------------ #
#  Database connection                                                #
# ------------------------------------------------------------------ #
db = DBops(
    connection_string=os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017"),
    db_name="network_backups",
)


def set_db(new_db: DBops):
    """Helper to allow tests to swap in a test database instance."""
    global db
    db = new_db


# ------------------------------------------------------------------ #
#  ENDPOINT 1 — Push a new config to Beta                            #
#  Trigger : Jenkins pipeline (on config change)                     #
# ------------------------------------------------------------------ #
#
#  INPUT  (JSON body):
#  {
#      "router_hostname": "nyc-core-rtr-01",
#      "router_management_ip": "192.168.100.10",
#      "backed_up_config": "<full show running-config output>"
#  }
#
#  OUTPUT (JSON):
#  {
#      "status": "success",
#      "message": "Config pushed to beta collection",
#      "beta_id": "<mongo _id>"
#  }
#
@app.route("/api/config/push-beta", methods=["POST"])
def push_beta_config():
    data = request.get_json(silent=True)

    if not data:
        return jsonify({"status": "error", "message": "Request body is required"}), 400

    required_fields = ["router_hostname", "router_management_ip", "backed_up_config"]
    for field in required_fields:
        if field not in data:
            return jsonify({"status": "error", "message": f"Missing required field: {field}"}), 400

    backup = RouterBackupModel(
        router_hostname=data["router_hostname"],
        router_management_ip=data["router_management_ip"],
        backup_timestamp=datetime.now(),
        backed_up_config=data["backed_up_config"],
    )

    beta_id = db.save_beta_config(backup)

    return jsonify({
        "status": "success",
        "message": "Config pushed to beta collection",
        "beta_id": str(beta_id),
    }), 201


# ------------------------------------------------------------------ #
#  ENDPOINT 2 — Promote Beta → Golden Running Config                 #
#  Trigger : Jenkins pipeline (after ALL tests pass)                 #
# ------------------------------------------------------------------ #
#
#  INPUT  (JSON body):
#  {
#      "router_hostname": "nyc-core-rtr-01"
#  }
#
#  OUTPUT (JSON):
#  {
#      "status": "success",
#      "message": "Beta config promoted to golden running config",
#      "golden_running_id": "<mongo _id>"
#  }
#
@app.route("/api/config/promote-beta", methods=["POST"])
def promote_beta_to_golden_running():
    data = request.get_json(silent=True)

    if not data or "router_hostname" not in data:
        return jsonify({"status": "error", "message": "Missing required field: router_hostname"}), 400

    promoted_id = db.promote_beta_to_golden_running(data["router_hostname"])

    if promoted_id is None:
        return jsonify({
            "status": "error",
            "message": f"No beta config found for router: {data['router_hostname']}",
        }), 404

    return jsonify({
        "status": "success",
        "message": "Beta config promoted to golden running config",
        "golden_running_id": str(promoted_id),
    }), 200


# ------------------------------------------------------------------ #
#  ENDPOINT 3 — Get Rollback Config (latest Golden Running)          #
#  Trigger : Jenkins pipeline (when tests FAIL on beta config)       #
# ------------------------------------------------------------------ #
#
#  INPUT  (query parameter):
#      ?router_hostname=nyc-core-rtr-01
#
#  OUTPUT (JSON):
#  {
#      "status": "success",
#      "router_hostname": "nyc-core-rtr-01",
#      "router_management_ip": "192.168.100.10",
#      "backup_timestamp": "2026-04-11T23:00:00",
#      "backed_up_config": "<full show running-config output>"
#  }
#
@app.route("/api/config/rollback", methods=["GET"])
def get_rollback_config():
    router_hostname = request.args.get("router_hostname")

    if not router_hostname:
        return jsonify({"status": "error", "message": "Missing required query param: router_hostname"}), 400

    rollback = db.get_rollback_config(router_hostname)

    if rollback is None:
        return jsonify({
            "status": "error",
            "message": f"No golden running config found for router: {router_hostname}",
        }), 404

    # Also clean up the failed beta configs for this router
    db.delete_all_beta_configs(router_hostname)

    return jsonify({
        "status": "success",
        "router_hostname": rollback["router_hostname"],
        "router_management_ip": rollback["router_management_ip"],
        "backup_timestamp": rollback["backup_timestamp"].isoformat(),
        "backed_up_config": rollback["backed_up_config"],
    }), 200


# ------------------------------------------------------------------ #
#  ENDPOINT 4 — Nightly Backup                                       #
#  Trigger : Jenkins nightly cron job                                #
# ------------------------------------------------------------------ #
#
#  INPUT  (JSON body):
#  {
#      "router_hostname": "nyc-core-rtr-01",
#      "router_management_ip": "192.168.100.10",
#      "backed_up_config": "<full show running-config output>"
#  }
#
#  OUTPUT (JSON):
#  {
#      "status": "success",
#      "message": "Nightly backup saved",
#      "nightly_id": "<mongo _id>"
#  }
#
@app.route("/api/config/nightly-backup", methods=["POST"])
def nightly_backup():
    data = request.get_json(silent=True)

    if not data:
        return jsonify({"status": "error", "message": "Request body is required"}), 400

    required_fields = ["router_hostname", "router_management_ip", "backed_up_config"]
    for field in required_fields:
        if field not in data:
            return jsonify({"status": "error", "message": f"Missing required field: {field}"}), 400

    backup = RouterBackupModel(
        router_hostname=data["router_hostname"],
        router_management_ip=data["router_management_ip"],
        backup_timestamp=datetime.now(),
        backed_up_config=data["backed_up_config"],
    )

    nightly_id = db.save_nightly_build_config(backup)

    return jsonify({
        "status": "success",
        "message": "Nightly backup saved",
        "nightly_id": str(nightly_id),
    }), 201


# ------------------------------------------------------------------ #
#  ENDPOINT 5 — Promote Golden Running → Golden Config               #
#  Trigger : Jenkins (manually triggered by engineer)                #
# ------------------------------------------------------------------ #
#
#  INPUT  (JSON body):
#  {
#      "router_hostname": "nyc-core-rtr-01"
#  }
#
#  OUTPUT (JSON):
#  {
#      "status": "success",
#      "message": "Golden running config promoted to golden config",
#      "golden_id": "<mongo _id>"
#  }
#
@app.route("/api/config/promote-golden", methods=["POST"])
def promote_golden_running_to_golden():
    data = request.get_json(silent=True)

    if not data or "router_hostname" not in data:
        return jsonify({"status": "error", "message": "Missing required field: router_hostname"}), 400

    latest_running = db.get_latest_golden_running_config(data["router_hostname"])

    if latest_running is None:
        return jsonify({
            "status": "error",
            "message": f"No golden running config found for router: {data['router_hostname']}",
        }), 404

    golden = RouterBackupModel(
        router_hostname=latest_running["router_hostname"],
        router_management_ip=latest_running["router_management_ip"],
        backup_timestamp=datetime.now(),
        backed_up_config=latest_running["backed_up_config"],
    )

    golden_id = db.save_golden_config(golden)

    return jsonify({
        "status": "success",
        "message": "Golden running config promoted to golden config",
        "golden_id": str(golden_id),
    }), 200


# ------------------------------------------------------------------ #
#  ENDPOINT 6 — Get all configs for a router (Frontend)              #
#  Trigger : Frontend button click                                   #
# ------------------------------------------------------------------ #
#
#  INPUT  (query parameter):
#      ?router_hostname=nyc-core-rtr-01
#
#  OUTPUT (JSON):
#  {
#      "status": "success",
#      "router_hostname": "nyc-core-rtr-01",
#      "configs": {
#          "beta_configs": { "backed_up_config": "...", "backup_timestamp": "...", ... } | null,
#          "golden_running_configs": { ... } | null,
#          "golden_configs": { ... } | null,
#          "nightly_build_configs": { ... } | null
#      }
#  }
#
@app.route("/api/config/all", methods=["GET"])
def get_all_configs():
    router_hostname = request.args.get("router_hostname")

    if not router_hostname:
        return jsonify({"status": "error", "message": "Missing required query param: router_hostname"}), 400

    all_configs = db.get_all_configs_for_router(router_hostname)

    # Check if any config exists at all
    if not any(all_configs.values()):
        return jsonify({
            "status": "error",
            "message": f"No configs found for router: {router_hostname}",
        }), 404

    # Format each config for the response
    configs = {}
    for collection_name, doc in all_configs.items():
        if doc is None:
            configs[collection_name] = None
        else:
            configs[collection_name] = {
                "router_hostname": doc["router_hostname"],
                "router_management_ip": doc["router_management_ip"],
                "backup_timestamp": doc["backup_timestamp"].isoformat(),
                "backed_up_config": doc["backed_up_config"],
            }

    return jsonify({
        "status": "success",
        "router_hostname": router_hostname,
        "configs": configs,
    }), 200


# ------------------------------------------------------------------ #
#  Run the Flask app                                                  #
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5555, debug=True)
