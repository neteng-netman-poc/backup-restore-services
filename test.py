"""
Comprehensive API + Database tests for the Backup & Restore Service.
Requires a running MongoDB instance on localhost:27017.
Uses a throwaway test database that is dropped after each test function.

Starts a real Flask server on port 5556 and tests all endpoints via HTTP
using the requests library.

Run with:  python test.py
"""

import time
import threading
from datetime import datetime

import requests

from db_ops import DBops, GOLDEN_CONFIGS, NIGHTLY_BUILD_CONFIGS, GOLDEN_RUNNING_CONFIGS, BETA_CONFIGS
from models import RouterBackupModel
from app import app, set_db


# ------------------------------------------------------------------ #
#  Constants                                                          #
# ------------------------------------------------------------------ #

CONNECTION_STRING = "mongodb://127.0.0.1:27017"
TEST_DB_NAME = "test_network_backups"

TEST_PORT = 5556
BASE_URL = f"http://127.0.0.1:{TEST_PORT}"

ROUTER_HOSTNAME = "nyc-core-rtr-01"
ROUTER_MGMT_IP = "192.168.100.10"

ROUTER_HOSTNAME_2 = "chi-edge-rtr-02"
ROUTER_MGMT_IP_2 = "192.168.200.20"

SAMPLE_CONFIG = """!
hostname nyc-core-rtr-01
!
interface GigabitEthernet0/0
 ip address 10.0.0.1 255.255.255.0
 no shutdown
!
router ospf 1
 network 10.0.0.0 0.0.0.255 area 0
!
end"""

SAMPLE_CONFIG_V2 = """!
hostname nyc-core-rtr-01
!
interface GigabitEthernet0/0
 ip address 10.0.0.1 255.255.255.0
 no shutdown
!
router ospf 1
 network 10.0.0.0 0.0.0.255 area 0
!
router bgp 65001
 neighbor 10.0.0.2 remote-as 65002
!
end"""

SAMPLE_CONFIG_BAD = """!
hostname nyc-core-rtr-01
!
interface GigabitEthernet0/0
 shutdown
!
end"""

SAMPLE_CONFIG_ROUTER2 = """!
hostname chi-edge-rtr-02
!
interface GigabitEthernet0/0
 ip address 10.1.0.1 255.255.255.0
 no shutdown
!
end"""


# ------------------------------------------------------------------ #
#  Helpers                                                            #
# ------------------------------------------------------------------ #

passed = 0
failed = 0


def setup():
    """Create a fresh test DB and point the Flask app at it."""
    test_db = DBops(CONNECTION_STRING, TEST_DB_NAME)
    set_db(test_db)
    # Drop the test DB to start clean
    test_db.client.drop_database(TEST_DB_NAME)
    return test_db


def teardown(test_db):
    """Drop the test database after a test."""
    test_db.client.drop_database(TEST_DB_NAME)


def check(condition, description):
    """Simple assertion helper with pass/fail tracking."""
    global passed, failed
    if condition:
        passed += 1
        print(f"    ✅  PASS: {description}")
    else:
        failed += 1
        print(f"    ❌  FAIL: {description}")


def separator(title):
    print(f"\n{'='*70}")
    print(f"  {title}")
    print(f"{'='*70}")


def start_flask_server():
    """Start the Flask server in a background daemon thread."""
    thread = threading.Thread(
        target=lambda: app.run(host="127.0.0.1", port=TEST_PORT, debug=False, use_reloader=False),
        daemon=True,
    )
    thread.start()

    # Wait for the server to be ready
    for _ in range(50):
        try:
            requests.get(f"{BASE_URL}/api/config/rollback", timeout=1)
            break
        except requests.ConnectionError:
            time.sleep(0.1)


# ================================================================== #
#                                                                      #
#   ENDPOINT 1 TESTS  —  POST /api/config/push-beta                   #
#                                                                      #
# ================================================================== #

def test_push_beta_success():
    """Push a valid config to beta and verify it lands in the database."""
    separator("TEST: push-beta — success")
    test_db = setup()

    payload = {
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    }

    # Call the API
    resp = requests.post(f"{BASE_URL}/api/config/push-beta", json=payload)
    data = resp.json()

    check(resp.status_code == 201, f"Status code is 201 (got {resp.status_code})")
    check(data["status"] == "success", "Response status is 'success'")
    check("beta_id" in data, "Response contains 'beta_id'")

    # Verify in database
    docs = list(test_db.db[BETA_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(docs) == 1, f"Exactly 1 document in beta_configs (found {len(docs)})")
    check(docs[0]["router_hostname"] == ROUTER_HOSTNAME, "Hostname matches in DB")
    check(docs[0]["router_management_ip"] == ROUTER_MGMT_IP, "Management IP matches in DB")
    check(docs[0]["backed_up_config"] == SAMPLE_CONFIG, "Config content matches in DB")
    check(isinstance(docs[0]["backup_timestamp"], datetime), "Timestamp is a datetime object in DB")

    teardown(test_db)


def test_push_beta_missing_body():
    """Push with no JSON body — should return 400."""
    separator("TEST: push-beta — missing body")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/push-beta", headers={"Content-Type": "application/json"})
    data = resp.json()

    check(resp.status_code == 400, f"Status code is 400 (got {resp.status_code})")
    check(data["status"] == "error", "Response status is 'error'")

    # Verify nothing was inserted
    docs = list(test_db.db[BETA_CONFIGS].find())
    check(len(docs) == 0, "No documents inserted into beta_configs")

    teardown(test_db)


def test_push_beta_missing_fields():
    """Push with missing required fields — should return 400 for each."""
    separator("TEST: push-beta — missing individual fields")
    test_db = setup()

    # Missing router_hostname
    resp = requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    check(resp.status_code == 400, "Missing router_hostname → 400")

    # Missing router_management_ip
    resp = requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "backed_up_config": SAMPLE_CONFIG,
    })
    check(resp.status_code == 400, "Missing router_management_ip → 400")

    # Missing backed_up_config
    resp = requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
    })
    check(resp.status_code == 400, "Missing backed_up_config → 400")

    # Verify nothing was inserted
    docs = list(test_db.db[BETA_CONFIGS].find())
    check(len(docs) == 0, "No documents inserted for any invalid request")

    teardown(test_db)


def test_push_beta_multiple_configs():
    """Push multiple configs and verify all land in beta_configs."""
    separator("TEST: push-beta — multiple configs for same router")
    test_db = setup()

    for i in range(3):
        resp = requests.post(f"{BASE_URL}/api/config/push-beta", json={
            "router_hostname": ROUTER_HOSTNAME,
            "router_management_ip": ROUTER_MGMT_IP,
            "backed_up_config": f"config version {i}",
        })
        check(resp.status_code == 201, f"Push #{i+1} returns 201")

    docs = list(test_db.db[BETA_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(docs) == 3, f"3 documents in beta_configs (found {len(docs)})")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ENDPOINT 2 TESTS  —  POST /api/config/promote-beta                #
#                                                                      #
# ================================================================== #

def test_promote_beta_success():
    """Push to beta, then promote — verify it moves to golden_running and beta is cleaned up."""
    separator("TEST: promote-beta — success")
    test_db = setup()

    # Step 1: Push config to beta
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })

    # Verify it's in beta
    beta_docs = list(test_db.db[BETA_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(beta_docs) == 1, "Config exists in beta_configs before promotion")

    # Step 2: Promote
    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 200, f"Status code is 200 (got {resp.status_code})")
    check(data["status"] == "success", "Response status is 'success'")
    check("golden_running_id" in data, "Response contains 'golden_running_id'")

    # Verify beta is now empty
    beta_docs = list(test_db.db[BETA_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(beta_docs) == 0, f"Beta configs cleaned up after promotion (found {len(beta_docs)})")

    # Verify config is now in golden_running_configs
    gr_docs = list(test_db.db[GOLDEN_RUNNING_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(gr_docs) == 1, f"1 document in golden_running_configs (found {len(gr_docs)})")
    check("router bgp 65001" in gr_docs[0]["backed_up_config"], "Promoted config contains BGP config")

    teardown(test_db)


def test_promote_beta_no_beta_exists():
    """Promote when there's no beta config — should return 404."""
    separator("TEST: promote-beta — no beta config exists")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 404, f"Status code is 404 (got {resp.status_code})")
    check(data["status"] == "error", "Response status is 'error'")

    # Verify golden_running is still empty
    gr_docs = list(test_db.db[GOLDEN_RUNNING_CONFIGS].find())
    check(len(gr_docs) == 0, "No documents created in golden_running_configs")

    teardown(test_db)


def test_promote_beta_missing_hostname():
    """Promote without router_hostname — should return 400."""
    separator("TEST: promote-beta — missing router_hostname")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={})
    check(resp.status_code == 400, f"Status code is 400 (got {resp.status_code})")

    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", headers={"Content-Type": "application/json"})
    check(resp.status_code == 400, "No body at all → 400")

    teardown(test_db)


def test_promote_beta_preserves_existing_golden_running():
    """Promote beta — existing golden running configs should NOT be deleted."""
    separator("TEST: promote-beta — preserves existing golden running configs")
    test_db = setup()

    # Seed an existing golden running config directly in DB
    existing = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(existing)

    # Push and promote a new beta
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})

    # Both golden running configs should exist (old + promoted)
    gr_docs = list(test_db.db[GOLDEN_RUNNING_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(gr_docs) == 2, f"2 golden running configs exist (old + promoted), found {len(gr_docs)}")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ENDPOINT 3 TESTS  —  GET /api/config/rollback                     #
#                                                                      #
# ================================================================== #

def test_rollback_success():
    """Rollback returns the latest golden running config and cleans up beta."""
    separator("TEST: rollback — success")
    test_db = setup()

    # Seed a golden running config
    golden_running = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(golden_running)

    # Push a bad beta config
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })

    # Verify beta has the bad config
    beta_docs = list(test_db.db[BETA_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(beta_docs) == 1, "Bad config exists in beta before rollback")

    # Call rollback
    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 200, f"Status code is 200 (got {resp.status_code})")
    check(data["status"] == "success", "Response status is 'success'")
    check(data["router_hostname"] == ROUTER_HOSTNAME, "Returned correct hostname")
    check(data["router_management_ip"] == ROUTER_MGMT_IP, "Returned correct management IP")
    check("no shutdown" in data["backed_up_config"], "Returned config has 'no shutdown' (good config)")
    check("backup_timestamp" in data, "Response includes backup_timestamp")

    # Verify beta is cleaned up after rollback
    beta_docs = list(test_db.db[BETA_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(beta_docs) == 0, f"Beta configs cleaned up after rollback (found {len(beta_docs)})")

    # Verify golden running is NOT affected
    gr_docs = list(test_db.db[GOLDEN_RUNNING_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(gr_docs) == 1, "Golden running config is untouched after rollback")

    teardown(test_db)


def test_rollback_no_golden_running():
    """Rollback when no golden running config exists — should return 404."""
    separator("TEST: rollback — no golden running config")
    test_db = setup()

    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 404, f"Status code is 404 (got {resp.status_code})")
    check(data["status"] == "error", "Response status is 'error'")

    teardown(test_db)


def test_rollback_missing_query_param():
    """Rollback without router_hostname query param — should return 400."""
    separator("TEST: rollback — missing query param")
    test_db = setup()

    resp = requests.get(f"{BASE_URL}/api/config/rollback")
    check(resp.status_code == 400, f"Status code is 400 (got {resp.status_code})")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ENDPOINT 4 TESTS  —  POST /api/config/nightly-backup              #
#                                                                      #
# ================================================================== #

def test_nightly_backup_success():
    """Save a nightly backup and verify it's in the database."""
    separator("TEST: nightly-backup — success")
    test_db = setup()

    payload = {
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    }

    resp = requests.post(f"{BASE_URL}/api/config/nightly-backup", json=payload)
    data = resp.json()

    check(resp.status_code == 201, f"Status code is 201 (got {resp.status_code})")
    check(data["status"] == "success", "Response status is 'success'")
    check("nightly_id" in data, "Response contains 'nightly_id'")

    # Verify in database
    docs = list(test_db.db[NIGHTLY_BUILD_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(docs) == 1, f"1 document in nightly_build_configs (found {len(docs)})")
    check(docs[0]["backed_up_config"] == SAMPLE_CONFIG, "Config content matches in DB")

    teardown(test_db)


def test_nightly_backup_missing_body():
    """Nightly backup with no body — should return 400."""
    separator("TEST: nightly-backup — missing body")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/nightly-backup", headers={"Content-Type": "application/json"})
    check(resp.status_code == 400, f"Status code is 400 (got {resp.status_code})")

    docs = list(test_db.db[NIGHTLY_BUILD_CONFIGS].find())
    check(len(docs) == 0, "No documents inserted")

    teardown(test_db)


def test_nightly_backup_missing_fields():
    """Nightly backup with missing fields — should return 400."""
    separator("TEST: nightly-backup — missing fields")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME,
    })
    check(resp.status_code == 400, "Missing management_ip and config → 400")

    docs = list(test_db.db[NIGHTLY_BUILD_CONFIGS].find())
    check(len(docs) == 0, "No documents inserted for invalid request")

    teardown(test_db)


def test_nightly_backup_multiple_nights():
    """Multiple nightly backups accumulate in the collection."""
    separator("TEST: nightly-backup — multiple nights accumulate")
    test_db = setup()

    for i in range(5):
        requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
            "router_hostname": ROUTER_HOSTNAME,
            "router_management_ip": ROUTER_MGMT_IP,
            "backed_up_config": f"nightly config night {i+1}",
        })

    docs = list(test_db.db[NIGHTLY_BUILD_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(docs) == 5, f"5 nightly backups accumulated (found {len(docs)})")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ENDPOINT 5 TESTS  —  POST /api/config/promote-golden              #
#                                                                      #
# ================================================================== #

def test_promote_golden_success():
    """Promote golden running → golden config and verify in DB."""
    separator("TEST: promote-golden — success")
    test_db = setup()

    # Seed a golden running config
    gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(gr)

    # Promote
    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 200, f"Status code is 200 (got {resp.status_code})")
    check(data["status"] == "success", "Response status is 'success'")
    check("golden_id" in data, "Response contains 'golden_id'")

    # Verify in golden_configs collection
    golden_docs = list(test_db.db[GOLDEN_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(golden_docs) == 1, f"1 document in golden_configs (found {len(golden_docs)})")
    check(golden_docs[0]["backed_up_config"] == SAMPLE_CONFIG, "Golden config content matches")

    # Verify golden_running is NOT deleted (it's a copy, not a move)
    gr_docs = list(test_db.db[GOLDEN_RUNNING_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    check(len(gr_docs) == 1, "Golden running config still exists after promotion")

    teardown(test_db)


def test_promote_golden_no_golden_running():
    """Promote when no golden running config exists — should return 404."""
    separator("TEST: promote-golden — no golden running config")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 404, f"Status code is 404 (got {resp.status_code})")
    check(data["status"] == "error", "Response status is 'error'")

    golden_docs = list(test_db.db[GOLDEN_CONFIGS].find())
    check(len(golden_docs) == 0, "No golden config created")

    teardown(test_db)


def test_promote_golden_missing_hostname():
    """Promote without router_hostname — should return 400."""
    separator("TEST: promote-golden — missing hostname")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", json={})
    check(resp.status_code == 400, f"Status code is 400 (got {resp.status_code})")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   FULL PIPELINE SCENARIOS (end-to-end via API)                       #
#                                                                      #
# ================================================================== #

def test_full_pipeline_success():
    """
    Full happy-path pipeline via API:
      push-beta → promote-beta → promote-golden
    Verify every collection has the right data at each step.
    """
    separator("TEST: Full pipeline — happy path (push → promote → golden)")
    test_db = setup()

    # Step 1: Push config to beta
    resp = requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })
    check(resp.status_code == 201, "Step 1: Config pushed to beta (201)")

    # DB check: only beta has data
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 1, "DB: 1 in beta_configs")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 0, "DB: 0 in golden_running_configs")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "DB: 0 in golden_configs")

    # Step 2: Promote beta → golden running
    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "Step 2: Beta promoted to golden running (200)")

    # DB check: beta empty, golden_running has data
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "DB: beta_configs is empty after promotion")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "DB: 1 in golden_running_configs")

    # Verify the config content moved correctly
    gr_doc = test_db.db[GOLDEN_RUNNING_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check("router bgp 65001" in gr_doc["backed_up_config"], "DB: golden running config has BGP content")

    # Step 3: Promote golden running → golden
    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "Step 3: Golden running promoted to golden (200)")

    # DB check: golden has data, golden_running still has data
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 1, "DB: 1 in golden_configs")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "DB: golden_running still exists")

    golden_doc = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check("router bgp 65001" in golden_doc["backed_up_config"], "DB: golden config has BGP content")

    teardown(test_db)


def test_full_pipeline_failure_rollback():
    """
    Full failure pipeline via API:
      seed golden_running → push bad beta → rollback
    Verify rollback returns good config and cleans up beta.
    """
    separator("TEST: Full pipeline — failure + rollback")
    test_db = setup()

    # Seed: push a good config through the full path first
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})

    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Seed: golden running config exists")

    # Now push a BAD config to beta
    resp = requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })
    check(resp.status_code == 201, "Bad config pushed to beta (201)")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 1, "DB: bad config is in beta")

    # Tests fail → Jenkins calls rollback
    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 200, "Rollback returns 200")
    check("no shutdown" in data["backed_up_config"], "Rollback config has 'no shutdown' (good config)")
    check("shutdown" not in data["backed_up_config"] or "no shutdown" in data["backed_up_config"],
          "Rollback config is NOT the bad config")

    # Verify beta is cleaned up
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "DB: beta cleaned up after rollback")

    # Verify golden running is untouched
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "DB: golden running untouched")

    teardown(test_db)


def test_multi_router_isolation():
    """
    Push configs for 2 different routers.
    Promote one, rollback the other.
    Verify they don't interfere with each other.
    """
    separator("TEST: Multi-router isolation")
    test_db = setup()

    # Push beta for Router 1
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })

    # Push beta for Router 2
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME_2,
        "router_management_ip": ROUTER_MGMT_IP_2,
        "backed_up_config": SAMPLE_CONFIG_ROUTER2,
    })

    check(test_db.db[BETA_CONFIGS].count_documents({}) == 2, "DB: 2 beta configs (one per router)")

    # Promote Router 1 only
    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "Router 1 promoted successfully")

    # Router 1: beta gone, golden_running has data
    r1_beta = test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME})
    r1_gr = test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME})
    check(r1_beta == 0, "Router 1: beta cleaned up")
    check(r1_gr == 1, "Router 1: golden running config created")

    # Router 2: beta still exists, golden_running empty
    r2_beta = test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2})
    r2_gr = test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2})
    check(r2_beta == 1, "Router 2: beta still exists (not affected by Router 1)")
    check(r2_gr == 0, "Router 2: no golden running config (not promoted)")

    teardown(test_db)


def test_nightly_does_not_affect_other_collections():
    """Nightly backup should only write to nightly_build_configs, nothing else."""
    separator("TEST: nightly-backup — isolation from other collections")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })

    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 1, "DB: 1 in nightly_build_configs")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "DB: 0 in beta_configs")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 0, "DB: 0 in golden_running_configs")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "DB: 0 in golden_configs")

    teardown(test_db)


def test_rollback_does_not_delete_golden_running():
    """Rollback should return the config but NOT delete it from golden_running."""
    separator("TEST: rollback — does not delete golden running config")
    test_db = setup()

    # Seed golden running
    gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(gr)

    # Push bad beta
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })

    # Rollback once
    requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})

    # Golden running should still exist
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1,
          "Golden running config survives rollback")

    # Push another bad beta and rollback again — golden running should STILL exist
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })
    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "Second rollback still returns 200")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1,
          "Golden running config survives second rollback")

    teardown(test_db)


def test_promote_beta_takes_latest():
    """When multiple betas exist, promotion should use the latest one."""
    separator("TEST: promote-beta — takes latest config when multiple exist")
    test_db = setup()

    # Push 3 configs to beta
    for i in range(3):
        requests.post(f"{BASE_URL}/api/config/push-beta", json={
            "router_hostname": ROUTER_HOSTNAME,
            "router_management_ip": ROUTER_MGMT_IP,
            "backed_up_config": f"config version {i}",
        })
        time.sleep(0.1)  # ensure distinct timestamps

    check(test_db.db[BETA_CONFIGS].count_documents({}) == 3, "3 beta configs exist")

    # Promote — should take the latest (version 2)
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})

    gr_doc = test_db.db[GOLDEN_RUNNING_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(gr_doc is not None, "Golden running config created")
    check("config version 2" in gr_doc["backed_up_config"],
          f"Promoted the LATEST config (got: '{gr_doc['backed_up_config']}')")

    # All betas should be cleaned up
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "ALL beta configs cleaned up")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ADDITIONAL PUSH-BETA EDGE CASES                                   #
#                                                                      #
# ================================================================== #

def test_push_beta_different_routers_db_isolation():
    """Push configs for 2 different routers — verify each is isolated in DB."""
    separator("TEST: push-beta — different routers DB isolation")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME_2,
        "router_management_ip": ROUTER_MGMT_IP_2,
        "backed_up_config": SAMPLE_CONFIG_ROUTER2,
    })

    r1 = list(test_db.db[BETA_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    r2 = list(test_db.db[BETA_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME_2}))

    check(len(r1) == 1, f"Router 1 has 1 beta doc (found {len(r1)})")
    check(len(r2) == 1, f"Router 2 has 1 beta doc (found {len(r2)})")
    check(r1[0]["backed_up_config"] == SAMPLE_CONFIG, "Router 1 config content correct")
    check(r2[0]["backed_up_config"] == SAMPLE_CONFIG_ROUTER2, "Router 2 config content correct")
    check(r1[0]["router_management_ip"] == ROUTER_MGMT_IP, "Router 1 mgmt IP correct")
    check(r2[0]["router_management_ip"] == ROUTER_MGMT_IP_2, "Router 2 mgmt IP correct")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 2, "Total beta_configs is 2")

    # No leaks to other collections
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 0, "golden_running empty")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "golden_configs empty")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 0, "nightly empty")

    teardown(test_db)


def test_push_beta_db_document_structure():
    """Verify stored beta document has all required fields with correct types."""
    separator("TEST: push-beta — DB document structure")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })

    doc = test_db.db[BETA_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(doc is not None, "Document found in DB")
    check(doc["router_hostname"] == ROUTER_HOSTNAME, "router_hostname correct")
    check(doc["router_management_ip"] == ROUTER_MGMT_IP, "router_management_ip correct")
    check(doc["backed_up_config"] == SAMPLE_CONFIG, "backed_up_config correct")
    check(isinstance(doc["backup_timestamp"], datetime), "backup_timestamp is datetime")
    check("_id" in doc, "Document has _id field")

    teardown(test_db)


def test_push_beta_response_body_structure():
    """Verify response body has all expected fields."""
    separator("TEST: push-beta — response body structure")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    data = resp.json()

    check("status" in data, "Has 'status' field")
    check("message" in data, "Has 'message' field")
    check("beta_id" in data, "Has 'beta_id' field")
    check(data["status"] == "success", "status == 'success'")
    check(len(data["beta_id"]) > 0, "beta_id is non-empty")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ADDITIONAL PROMOTE-BETA EDGE CASES                                #
#                                                                      #
# ================================================================== #

def test_promote_beta_double_promote():
    """Promote once → success. Promote same router again → 404 (beta already cleaned up)."""
    separator("TEST: promote-beta — double promote")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })

    # First promote — success
    resp1 = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp1.status_code == 200, "First promote → 200")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "1 golden_running after first promote")

    # Second promote — should 404 (no more beta)
    resp2 = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    data2 = resp2.json()
    check(resp2.status_code == 404, f"Second promote → 404 (got {resp2.status_code})")
    check(data2["status"] == "error", "Second promote returns error status")

    # Golden running unchanged
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1,
          "Still only 1 golden_running after failed second promote")

    teardown(test_db)


def test_promote_beta_verifies_golden_running_content():
    """After promote, verify ALL fields in golden_running doc match the source beta."""
    separator("TEST: promote-beta — verify golden_running content")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })

    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})

    gr_doc = test_db.db[GOLDEN_RUNNING_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(gr_doc is not None, "Golden running doc exists")
    check(gr_doc["router_hostname"] == ROUTER_HOSTNAME, "Hostname preserved")
    check(gr_doc["router_management_ip"] == ROUTER_MGMT_IP, "Management IP preserved")
    check(gr_doc["backed_up_config"] == SAMPLE_CONFIG_V2, "Config content preserved exactly")
    check(isinstance(gr_doc["backup_timestamp"], datetime), "Timestamp is datetime")

    teardown(test_db)


def test_promote_beta_only_cleans_target_router():
    """Two routers in beta. Promote one. The other's beta must be untouched."""
    separator("TEST: promote-beta — only cleans target router's beta")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME_2,
        "router_management_ip": ROUTER_MGMT_IP_2,
        "backed_up_config": SAMPLE_CONFIG_ROUTER2,
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 2, "2 beta configs before promote")

    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})

    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 0,
          "Router 1 beta cleaned up")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 1,
          "Router 1 in golden_running")
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2}) == 1,
          "Router 2 beta untouched")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2}) == 0,
          "Router 2 NOT in golden_running")

    teardown(test_db)


def test_promote_beta_response_fields():
    """Verify promote-beta response has all expected fields."""
    separator("TEST: promote-beta — response body fields")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })

    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check("status" in data, "Has 'status'")
    check("message" in data, "Has 'message'")
    check("golden_running_id" in data, "Has 'golden_running_id'")
    check(data["status"] == "success", "status == 'success'")
    check(len(data["golden_running_id"]) > 0, "golden_running_id is non-empty")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ADDITIONAL ROLLBACK EDGE CASES                                    #
#                                                                      #
# ================================================================== #

def test_rollback_no_beta_but_golden_running_exists():
    """Golden running exists, no beta → rollback should succeed."""
    separator("TEST: rollback — no beta, golden running exists")
    test_db = setup()

    gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(gr)

    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "No beta exists")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Golden running exists")

    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 200, f"Rollback succeeds (got {resp.status_code})")
    check(data["status"] == "success", "Status is success")
    check(data["backed_up_config"] == SAMPLE_CONFIG, "Returns correct config")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Golden running untouched")

    teardown(test_db)


def test_rollback_returns_latest_golden_running():
    """Multiple golden_running for same router → returns the most recent."""
    separator("TEST: rollback — returns latest golden running")
    test_db = setup()

    old_gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime(2025, 1, 1),
        backed_up_config="old config version",
    )
    test_db.save_golden_running_config(old_gr)

    new_gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime(2026, 6, 1),
        backed_up_config="new config version",
    )
    test_db.save_golden_running_config(new_gr)

    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 2, "2 golden running configs exist")

    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check(resp.status_code == 200, "Rollback succeeds")
    check("new config version" in data["backed_up_config"],
          f"Returns the LATEST golden running (got: '{data['backed_up_config']}')")

    teardown(test_db)


def test_rollback_double_rollback():
    """Two rollbacks in a row — both succeed, golden running survives both."""
    separator("TEST: rollback — double rollback")
    test_db = setup()

    gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(gr)

    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })

    # First rollback
    resp1 = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    check(resp1.status_code == 200, "First rollback → 200")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Beta cleaned up after first rollback")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Golden running survives first rollback")

    # Second rollback (no beta to clean up, but golden running still exists)
    resp2 = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    check(resp2.status_code == 200, "Second rollback → 200")
    data2 = resp2.json()
    check(data2["backed_up_config"] == SAMPLE_CONFIG, "Second rollback returns same config")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Golden running survives second rollback")

    teardown(test_db)


def test_rollback_response_fields():
    """Verify all expected fields in the rollback response."""
    separator("TEST: rollback — response body fields")
    test_db = setup()

    gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(gr)

    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check("status" in data, "Has 'status'")
    check("router_hostname" in data, "Has 'router_hostname'")
    check("router_management_ip" in data, "Has 'router_management_ip'")
    check("backup_timestamp" in data, "Has 'backup_timestamp'")
    check("backed_up_config" in data, "Has 'backed_up_config'")
    check(data["status"] == "success", "status == 'success'")
    check(data["router_hostname"] == ROUTER_HOSTNAME, "Hostname correct")
    check(data["router_management_ip"] == ROUTER_MGMT_IP, "Mgmt IP correct")

    teardown(test_db)


def test_rollback_then_push_and_promote():
    """Recovery: rollback → push new beta → promote → verify correct state."""
    separator("TEST: rollback → push → promote (recovery)")
    test_db = setup()

    gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(gr)

    # Push bad beta and rollback
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })
    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "Rollback succeeds")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Beta cleaned up")

    # Push a GOOD new beta
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 1, "New beta pushed")

    # Promote the new beta
    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "Promote new beta succeeds")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Beta cleaned after promote")

    # Should now have 2 golden_running (old + newly promoted)
    gr_count = test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({})
    check(gr_count == 2, f"2 golden_running entries (old + new) (found {gr_count})")

    # Latest should be the V2 config
    latest = list(test_db.db[GOLDEN_RUNNING_CONFIGS].find(
        {"router_hostname": ROUTER_HOSTNAME}
    ).sort("backup_timestamp", -1).limit(1))[0]
    check(latest["backed_up_config"] == SAMPLE_CONFIG_V2, "Latest golden_running is the V2 config")

    teardown(test_db)


def test_rollback_only_cleans_target_router_beta():
    """Two routers have beta. Rollback one. The other's beta is untouched."""
    separator("TEST: rollback — only cleans target router's beta")
    test_db = setup()

    gr1 = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    gr2 = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME_2,
        router_management_ip=ROUTER_MGMT_IP_2,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG_ROUTER2,
    )
    test_db.save_golden_running_config(gr1)
    test_db.save_golden_running_config(gr2)

    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME_2,
        "router_management_ip": ROUTER_MGMT_IP_2,
        "backed_up_config": "bad config for router 2",
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 2, "2 betas before rollback")

    # Rollback only Router 1
    requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})

    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 0,
          "R1 beta cleaned")
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2}) == 1,
          "R2 beta untouched")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ADDITIONAL NIGHTLY-BACKUP EDGE CASES                              #
#                                                                      #
# ================================================================== #

def test_nightly_backup_multiple_routers_isolation():
    """Nightly backups for 2 routers — verify each is stored separately."""
    separator("TEST: nightly-backup — multiple routers isolation")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME_2,
        "router_management_ip": ROUTER_MGMT_IP_2,
        "backed_up_config": SAMPLE_CONFIG_ROUTER2,
    })

    r1 = list(test_db.db[NIGHTLY_BUILD_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME}))
    r2 = list(test_db.db[NIGHTLY_BUILD_CONFIGS].find({"router_hostname": ROUTER_HOSTNAME_2}))

    check(len(r1) == 1, "Router 1 has 1 nightly doc")
    check(len(r2) == 1, "Router 2 has 1 nightly doc")
    check(r1[0]["backed_up_config"] == SAMPLE_CONFIG, "Router 1 content correct")
    check(r2[0]["backed_up_config"] == SAMPLE_CONFIG_ROUTER2, "Router 2 content correct")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 2, "Total nightly docs is 2")

    teardown(test_db)


def test_nightly_backup_coexists_with_pipeline():
    """Nightly backup for a router that also has pipeline data. No interference."""
    separator("TEST: nightly-backup — coexists with pipeline data")
    test_db = setup()

    # Push beta and promote to golden_running
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Golden running exists before nightly")

    # Nightly backup for the same router
    resp = requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": "nightly snapshot of running config",
    })
    check(resp.status_code == 201, "Nightly backup succeeds")

    # Verify all collections
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Beta still empty")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Golden running untouched")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 1, "Nightly has 1 doc")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "Golden still empty")

    nightly_doc = test_db.db[NIGHTLY_BUILD_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(nightly_doc["backed_up_config"] == "nightly snapshot of running config", "Nightly content correct")

    teardown(test_db)


def test_nightly_backup_db_document_structure():
    """Verify nightly backup document has all required fields and types."""
    separator("TEST: nightly-backup — DB document structure")
    test_db = setup()

    requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })

    doc = test_db.db[NIGHTLY_BUILD_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(doc is not None, "Document found")
    check(doc["router_hostname"] == ROUTER_HOSTNAME, "hostname correct")
    check(doc["router_management_ip"] == ROUTER_MGMT_IP, "mgmt IP correct")
    check(doc["backed_up_config"] == SAMPLE_CONFIG, "config correct")
    check(isinstance(doc["backup_timestamp"], datetime), "timestamp is datetime")

    teardown(test_db)


def test_nightly_backup_response_fields():
    """Verify nightly backup response has all expected fields."""
    separator("TEST: nightly-backup — response body fields")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    data = resp.json()

    check("status" in data, "Has 'status'")
    check("message" in data, "Has 'message'")
    check("nightly_id" in data, "Has 'nightly_id'")
    check(data["status"] == "success", "status == 'success'")
    check(len(data["nightly_id"]) > 0, "nightly_id is non-empty")

    teardown(test_db)


def test_nightly_multiple_nights_different_configs():
    """Multiple nightly backups with different configs — all stored, latest is newest."""
    separator("TEST: nightly-backup — multiple nights with different configs")
    test_db = setup()

    configs = ["night 1 config", "night 2 config", "night 3 config"]
    for cfg in configs:
        requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
            "router_hostname": ROUTER_HOSTNAME,
            "router_management_ip": ROUTER_MGMT_IP,
            "backed_up_config": cfg,
        })
        time.sleep(0.1)

    docs = list(test_db.db[NIGHTLY_BUILD_CONFIGS].find(
        {"router_hostname": ROUTER_HOSTNAME}
    ).sort("backup_timestamp", -1))

    check(len(docs) == 3, "3 nightly backups stored")
    check(docs[0]["backed_up_config"] == "night 3 config", "Latest nightly is night 3")
    check(docs[2]["backed_up_config"] == "night 1 config", "Oldest nightly is night 1")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   ADDITIONAL PROMOTE-GOLDEN EDGE CASES                              #
#                                                                      #
# ================================================================== #

def test_promote_golden_multiple_accumulate():
    """Multiple promote-golden calls → golden_configs accumulates entries."""
    separator("TEST: promote-golden — multiple promotions accumulate")
    test_db = setup()

    # Push and promote beta to get golden_running
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})

    # Promote golden running → golden (first time)
    resp1 = requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp1.status_code == 200, "First promote-golden → 200")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 1, "1 golden config after first promote")

    time.sleep(0.1)

    # Promote again (same golden_running → new golden entry)
    resp2 = requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp2.status_code == 200, "Second promote-golden → 200")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 2, "2 golden configs after second promote")

    # Golden running should still exist
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Golden running still exists")

    teardown(test_db)


def test_promote_golden_picks_latest_golden_running():
    """Multiple golden_running for same router → promote-golden uses the latest one."""
    separator("TEST: promote-golden — picks latest golden_running")
    test_db = setup()

    old = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime(2025, 1, 1),
        backed_up_config="old running config",
    )
    test_db.save_golden_running_config(old)

    new = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime(2026, 6, 1),
        backed_up_config="new running config",
    )
    test_db.save_golden_running_config(new)

    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 2, "2 golden_running exist")

    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})

    golden_doc = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(golden_doc is not None, "Golden doc created")
    check(golden_doc["backed_up_config"] == "new running config",
          f"Promoted the LATEST golden_running (got: '{golden_doc['backed_up_config']}')")

    teardown(test_db)


def test_promote_golden_missing_body():
    """Promote-golden with no JSON body → 400."""
    separator("TEST: promote-golden — missing body (no JSON)")
    test_db = setup()

    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", headers={"Content-Type": "application/json"})
    check(resp.status_code == 400, f"No body → 400 (got {resp.status_code})")

    teardown(test_db)


def test_promote_golden_verifies_golden_content():
    """After promote-golden, verify ALL fields in golden_configs document."""
    separator("TEST: promote-golden — verify golden content")
    test_db = setup()

    gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG_V2,
    )
    test_db.save_golden_running_config(gr)

    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})

    doc = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(doc is not None, "Golden doc found")
    check(doc["router_hostname"] == ROUTER_HOSTNAME, "Hostname preserved")
    check(doc["router_management_ip"] == ROUTER_MGMT_IP, "Mgmt IP preserved")
    check(doc["backed_up_config"] == SAMPLE_CONFIG_V2, "Config preserved exactly")
    check(isinstance(doc["backup_timestamp"], datetime), "Timestamp is datetime")

    teardown(test_db)


def test_promote_golden_response_fields():
    """Verify promote-golden response has all expected fields."""
    separator("TEST: promote-golden — response body fields")
    test_db = setup()

    gr = RouterBackupModel(
        router_hostname=ROUTER_HOSTNAME,
        router_management_ip=ROUTER_MGMT_IP,
        backup_timestamp=datetime.now(),
        backed_up_config=SAMPLE_CONFIG,
    )
    test_db.save_golden_running_config(gr)

    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()

    check("status" in data, "Has 'status'")
    check("message" in data, "Has 'message'")
    check("golden_id" in data, "Has 'golden_id'")
    check(data["status"] == "success", "status == 'success'")
    check(len(data["golden_id"]) > 0, "golden_id is non-empty")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   COMPREHENSIVE WORKFLOW & DB-STATE TESTS                           #
#                                                                      #
# ================================================================== #

def test_all_collections_empty_initially():
    """Fresh DB has no documents in any collection."""
    separator("TEST: All collections empty in fresh DB")
    test_db = setup()

    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "beta_configs empty")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 0, "golden_running_configs empty")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "golden_configs empty")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 0, "nightly_build_configs empty")

    teardown(test_db)


def test_complete_lifecycle_all_four_collections():
    """
    Full lifecycle verifying ALL 4 collections at each step:
      push-beta → promote-beta → nightly-backup → promote-golden
    """
    separator("TEST: Complete lifecycle — all 4 collections verified at each step")
    test_db = setup()

    # Step 0: All empty
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Step 0: beta=0")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 0, "Step 0: golden_running=0")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "Step 0: golden=0")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 0, "Step 0: nightly=0")

    # Step 1: Push beta
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 1, "Step 1: beta=1")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 0, "Step 1: golden_running=0")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "Step 1: golden=0")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 0, "Step 1: nightly=0")

    # Step 2: Promote beta → golden_running
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Step 2: beta=0")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Step 2: golden_running=1")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "Step 2: golden=0")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 0, "Step 2: nightly=0")

    # Step 3: Nightly backup
    requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": "nightly snapshot",
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Step 3: beta=0")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Step 3: golden_running=1")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "Step 3: golden=0")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 1, "Step 3: nightly=1")

    # Step 4: Promote golden_running → golden
    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Step 4: beta=0")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Step 4: golden_running=1 (preserved)")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 1, "Step 4: golden=1")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 1, "Step 4: nightly=1")

    golden_doc = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(golden_doc["backed_up_config"] == SAMPLE_CONFIG_V2, "Golden has correct config content")

    teardown(test_db)


def test_recovery_workflow():
    """
    Recovery scenario:
      push → promote → push bad → rollback → push good → promote → verify
    """
    separator("TEST: Recovery workflow — rollback then re-push and re-promote")
    test_db = setup()

    # Initial: push good config and promote
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Initial golden_running exists")

    # Push bad config
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 1, "Bad beta pushed")

    # Rollback
    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    data = resp.json()
    check(resp.status_code == 200, "Rollback succeeds")
    check("no shutdown" in data["backed_up_config"], "Rollback returns good config")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Beta cleaned after rollback")

    # Push a FIXED config
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })

    # Promote the fixed config
    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "Re-promote succeeds")

    # Should have 2 golden_running (original + fixed)
    gr_count = test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({})
    check(gr_count == 2, f"2 golden_running entries (found {gr_count})")

    # Latest golden_running is the V2 config
    latest = list(test_db.db[GOLDEN_RUNNING_CONFIGS].find(
        {"router_hostname": ROUTER_HOSTNAME}
    ).sort("backup_timestamp", -1).limit(1))[0]
    check(latest["backed_up_config"] == SAMPLE_CONFIG_V2, "Latest golden_running is V2")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Beta clean after final promote")

    teardown(test_db)


def test_two_routers_full_pipelines():
    """Complete pipeline for 2 routers independently — no cross-contamination."""
    separator("TEST: Two routers — full independent pipelines")
    test_db = setup()

    # Push beta for both
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME_2,
        "router_management_ip": ROUTER_MGMT_IP_2,
        "backed_up_config": SAMPLE_CONFIG_ROUTER2,
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 2, "2 betas exist")

    # Promote Router 1
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 0, "R1 beta gone")
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2}) == 1, "R2 beta untouched")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 1,
          "R1 in golden_running")

    # Promote Router 2
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME_2})
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "All betas gone")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2}) == 1,
          "R2 in golden_running")

    # Promote both to golden
    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME_2})

    check(test_db.db[GOLDEN_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 1, "R1 in golden")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2}) == 1, "R2 in golden")

    # Verify content
    r1_golden = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    r2_golden = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME_2})
    check(r1_golden["backed_up_config"] == SAMPLE_CONFIG_V2, "R1 golden has correct config")
    check(r2_golden["backed_up_config"] == SAMPLE_CONFIG_ROUTER2, "R2 golden has correct config")

    # Golden running still exists for both
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 2, "Both golden_running preserved")

    teardown(test_db)


def test_double_promote_beta_accumulates():
    """Push → promote → push → promote → 2 entries in golden_running."""
    separator("TEST: Double promote-beta accumulates golden_running")
    test_db = setup()

    # First cycle
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "1 golden_running after first cycle")

    # Second cycle
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 2, "2 golden_running after second cycle")

    # Both configs should exist
    docs = list(test_db.db[GOLDEN_RUNNING_CONFIGS].find(
        {"router_hostname": ROUTER_HOSTNAME}
    ).sort("backup_timestamp", -1))
    check(len(docs) == 2, "2 documents found")
    check(docs[0]["backed_up_config"] == SAMPLE_CONFIG_V2, "Latest is V2")
    check(docs[1]["backed_up_config"] == SAMPLE_CONFIG, "Older is original")

    teardown(test_db)


def test_promote_golden_after_rollback():
    """Rollback doesn't prevent promote-golden — golden_running survives rollback."""
    separator("TEST: promote-golden after rollback")
    test_db = setup()

    # Push and promote to golden_running
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})

    # Push bad beta and rollback
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })
    requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})

    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "Golden running survives rollback")

    # Now promote to golden — should work
    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "Promote-golden after rollback succeeds")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 1, "Golden config created")

    golden = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    check(golden["backed_up_config"] == SAMPLE_CONFIG, "Golden has the correct (good) config")

    teardown(test_db)


def test_push_beta_after_full_golden_cycle():
    """Full cycle then restart: push → promote-beta → promote-golden → repeat → verify accumulation."""
    separator("TEST: Push new beta after complete golden cycle")
    test_db = setup()

    # Full cycle with first config
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})

    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 1, "1 golden after first cycle")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "1 golden_running after first cycle")

    # Start new cycle with V2
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_V2,
    })
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})

    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 2, "2 golden configs (accumulated)")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 2, "2 golden_running configs (accumulated)")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "Beta clean")

    teardown(test_db)


def test_error_responses_have_status_and_message():
    """All error responses (400/404) include 'status' and 'message' fields."""
    separator("TEST: All error responses have status and message")
    test_db = setup()

    # 400: push-beta missing body
    resp = requests.post(f"{BASE_URL}/api/config/push-beta", headers={"Content-Type": "application/json"})
    data = resp.json()
    check(data is not None, "push-beta 400 returns JSON")
    check(data["status"] == "error", "push-beta 400 status == 'error'")
    check("message" in data, "push-beta 400 has 'message'")

    # 400: promote-beta missing body
    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", headers={"Content-Type": "application/json"})
    data = resp.json()
    check(data is not None, "promote-beta 400 returns JSON")
    check(data["status"] == "error", "promote-beta 400 status == 'error'")
    check("message" in data, "promote-beta 400 has 'message'")

    # 404: promote-beta no beta
    resp = requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": "nonexistent"})
    data = resp.json()
    check(data["status"] == "error", "promote-beta 404 status == 'error'")
    check("message" in data, "promote-beta 404 has 'message'")

    # 400: rollback missing param
    resp = requests.get(f"{BASE_URL}/api/config/rollback")
    data = resp.json()
    check(data["status"] == "error", "rollback 400 status == 'error'")
    check("message" in data, "rollback 400 has 'message'")

    # 404: rollback no golden running
    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": "nonexistent"})
    data = resp.json()
    check(data["status"] == "error", "rollback 404 status == 'error'")
    check("message" in data, "rollback 404 has 'message'")

    # 400: nightly missing body
    resp = requests.post(f"{BASE_URL}/api/config/nightly-backup", headers={"Content-Type": "application/json"})
    data = resp.json()
    check(data is not None, "nightly 400 returns JSON")
    check(data["status"] == "error", "nightly 400 status == 'error'")
    check("message" in data, "nightly 400 has 'message'")

    # 400: promote-golden missing body
    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", headers={"Content-Type": "application/json"})
    data = resp.json()
    check(data is not None, "promote-golden 400 returns JSON")
    check(data["status"] == "error", "promote-golden 400 status == 'error'")
    check("message" in data, "promote-golden 400 has 'message'")

    # 404: promote-golden no golden running
    resp = requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": "nonexistent"})
    data = resp.json()
    check(data["status"] == "error", "promote-golden 404 status == 'error'")
    check("message" in data, "promote-golden 404 has 'message'")

    teardown(test_db)


def test_db_state_comprehensive_sequence():
    """
    Complex sequence verifying DB state after EVERY operation:
      1. Push beta R1       2. Push beta R2
      3. Nightly R1         4. Promote beta R1
      5. Push bad beta R1   6. Rollback R1
      7. Promote golden R1  8. Promote beta R2
      9. Promote golden R2
    """
    separator("TEST: Comprehensive DB state tracking through complex sequence")
    test_db = setup()

    # 1. Push beta R1
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG,
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 1, "After step 1: beta=1")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 0, "After step 1: gr=0")
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 0, "After step 1: golden=0")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 0, "After step 1: nightly=0")

    # 2. Push beta R2
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME_2,
        "router_management_ip": ROUTER_MGMT_IP_2,
        "backed_up_config": SAMPLE_CONFIG_ROUTER2,
    })
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 2, "After step 2: beta=2")

    # 3. Nightly R1
    requests.post(f"{BASE_URL}/api/config/nightly-backup", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": "nightly snap",
    })
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 1, "After step 3: nightly=1")
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 2, "After step 3: beta still 2")

    # 4. Promote beta R1
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 0,
          "After step 4: R1 beta=0")
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2}) == 1,
          "After step 4: R2 beta=1")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "After step 4: gr=1")

    # 5. Push bad beta R1
    requests.post(f"{BASE_URL}/api/config/push-beta", json={
        "router_hostname": ROUTER_HOSTNAME,
        "router_management_ip": ROUTER_MGMT_IP,
        "backed_up_config": SAMPLE_CONFIG_BAD,
    })
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 1,
          "After step 5: R1 beta=1 (bad)")

    # 6. Rollback R1
    resp = requests.get(f"{BASE_URL}/api/config/rollback", params={"router_hostname": ROUTER_HOSTNAME})
    check(resp.status_code == 200, "After step 6: rollback succeeds")
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME}) == 0,
          "After step 6: R1 beta=0")
    check(test_db.db[BETA_CONFIGS].count_documents({"router_hostname": ROUTER_HOSTNAME_2}) == 1,
          "After step 6: R2 beta=1 (untouched)")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "After step 6: gr=1 (survived)")

    # 7. Promote golden R1
    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME})
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 1, "After step 7: golden=1")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 1, "After step 7: gr=1 (preserved)")

    # 8. Promote beta R2
    requests.post(f"{BASE_URL}/api/config/promote-beta", json={"router_hostname": ROUTER_HOSTNAME_2})
    check(test_db.db[BETA_CONFIGS].count_documents({}) == 0, "After step 8: all betas=0")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 2, "After step 8: gr=2")

    # 9. Promote golden R2
    requests.post(f"{BASE_URL}/api/config/promote-golden", json={"router_hostname": ROUTER_HOSTNAME_2})
    check(test_db.db[GOLDEN_CONFIGS].count_documents({}) == 2, "After step 9: golden=2")
    check(test_db.db[GOLDEN_RUNNING_CONFIGS].count_documents({}) == 2, "After step 9: gr=2 (preserved)")
    check(test_db.db[NIGHTLY_BUILD_CONFIGS].count_documents({}) == 1, "After step 9: nightly=1 (untouched)")

    # Final: verify content
    r1_golden = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME})
    r2_golden = test_db.db[GOLDEN_CONFIGS].find_one({"router_hostname": ROUTER_HOSTNAME_2})
    check(r1_golden["backed_up_config"] == SAMPLE_CONFIG, "R1 golden has correct config")
    check(r2_golden["backed_up_config"] == SAMPLE_CONFIG_ROUTER2, "R2 golden has correct config")

    teardown(test_db)


# ================================================================== #
#                                                                      #
#   RUN ALL TESTS                                                      #
#                                                                      #
# ================================================================== #

if __name__ == "__main__":
    print("\n" + "="*70)
    print("  BACKUP & RESTORE SERVICE — COMPREHENSIVE API TESTS")
    print("  (testing against real Flask server on port 5556)")
    print("="*70)

    # Start the Flask server in a background thread
    print("\n  Starting Flask server on port 5556 ...")
    start_flask_server()
    print("  Server is ready.\n")

    # Endpoint 1: push-beta
    test_push_beta_success()
    test_push_beta_missing_body()
    test_push_beta_missing_fields()
    test_push_beta_multiple_configs()

    # Endpoint 2: promote-beta
    test_promote_beta_success()
    test_promote_beta_no_beta_exists()
    test_promote_beta_missing_hostname()
    test_promote_beta_preserves_existing_golden_running()

    # Endpoint 3: rollback
    test_rollback_success()
    test_rollback_no_golden_running()
    test_rollback_missing_query_param()

    # Endpoint 4: nightly-backup
    test_nightly_backup_success()
    test_nightly_backup_missing_body()
    test_nightly_backup_missing_fields()
    test_nightly_backup_multiple_nights()

    # Endpoint 5: promote-golden
    test_promote_golden_success()
    test_promote_golden_no_golden_running()
    test_promote_golden_missing_hostname()

    # Full pipeline scenarios
    test_full_pipeline_success()
    test_full_pipeline_failure_rollback()
    test_multi_router_isolation()
    test_nightly_does_not_affect_other_collections()
    test_rollback_does_not_delete_golden_running()
    test_promote_beta_takes_latest()

    # Additional push-beta edge cases
    test_push_beta_different_routers_db_isolation()
    test_push_beta_db_document_structure()
    test_push_beta_response_body_structure()

    # Additional promote-beta edge cases
    test_promote_beta_double_promote()
    test_promote_beta_verifies_golden_running_content()
    test_promote_beta_only_cleans_target_router()
    test_promote_beta_response_fields()

    # Additional rollback edge cases
    test_rollback_no_beta_but_golden_running_exists()
    test_rollback_returns_latest_golden_running()
    test_rollback_double_rollback()
    test_rollback_response_fields()
    test_rollback_then_push_and_promote()
    test_rollback_only_cleans_target_router_beta()

    # Additional nightly-backup edge cases
    test_nightly_backup_multiple_routers_isolation()
    test_nightly_backup_coexists_with_pipeline()
    test_nightly_backup_db_document_structure()
    test_nightly_backup_response_fields()
    test_nightly_multiple_nights_different_configs()

    # Additional promote-golden edge cases
    test_promote_golden_multiple_accumulate()
    test_promote_golden_picks_latest_golden_running()
    test_promote_golden_missing_body()
    test_promote_golden_verifies_golden_content()
    test_promote_golden_response_fields()

    # Comprehensive workflow & DB-state tests
    test_all_collections_empty_initially()
    test_complete_lifecycle_all_four_collections()
    test_recovery_workflow()
    test_two_routers_full_pipelines()
    test_double_promote_beta_accumulates()
    test_promote_golden_after_rollback()
    test_push_beta_after_full_golden_cycle()
    test_error_responses_have_status_and_message()
    test_db_state_comprehensive_sequence()

    # Summary
    print("\n" + "="*70)
    print(f"  RESULTS:  {passed} passed  |  {failed} failed  |  {passed + failed} total")
    print("="*70 + "\n")

    if failed > 0:
        exit(1)
