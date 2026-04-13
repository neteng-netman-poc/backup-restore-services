from pymongo import MongoClient
from dataclasses import asdict
from datetime import datetime
from typing import Optional

from models import RouterBackupModel


# Collection name constants
GOLDEN_CONFIGS = "golden_configs"
NIGHTLY_BUILD_CONFIGS = "nightly_build_configs"
GOLDEN_RUNNING_CONFIGS = "golden_running_configs"
BETA_CONFIGS = "beta_configs"


class DBops:
    def __init__(self, connection_string: str, db_name: str = "network_backups"):
        self.connection_string = connection_string
        self.client = MongoClient(connection_string)
        self.db = self.client[db_name]

    # ------------------------------------------------------------------ #
    #  Generic reusable operations (private)                              #
    # ------------------------------------------------------------------ #

    def _insert(self, collection_name: str, backup: RouterBackupModel):
        """Insert a backup record into any collection."""
        record = asdict(backup)
        result = self.db[collection_name].insert_one(record)
        return result.inserted_id

    def _find_all(self, collection_name: str, router_hostname: str) -> list:
        """Return all backup records for a router, newest first."""
        return list(
            self.db[collection_name]
            .find({"router_hostname": router_hostname})
            .sort("backup_timestamp", -1)
        )

    def _find_latest(self, collection_name: str, router_hostname: str) -> Optional[dict]:
        """Return the most recent backup for a router."""
        doc = (
            self.db[collection_name]
            .find({"router_hostname": router_hostname})
            .sort("backup_timestamp", -1)
            .limit(1)
        )
        doc = list(doc)
        return doc[0] if doc else None

    def _delete_one(self, collection_name: str, record_id) -> int:
        """Delete a single record by its _id."""
        result = self.db[collection_name].delete_one({"_id": record_id})
        return result.deleted_count

    def _delete_all(self, collection_name: str, router_hostname: str) -> int:
        """Delete all records for a router from a collection."""
        result = self.db[collection_name].delete_many({"router_hostname": router_hostname})
        return result.deleted_count

    # ------------------------------------------------------------------ #
    #  Golden Configs  (manually triggered)                               #
    # ------------------------------------------------------------------ #

    def save_golden_config(self, backup: RouterBackupModel):
        """Manually mark and save a config as the golden config."""
        return self._insert(GOLDEN_CONFIGS, backup)

    def get_golden_configs(self, router_hostname: str) -> list:
        return self._find_all(GOLDEN_CONFIGS, router_hostname)

    def get_latest_golden_config(self, router_hostname: str) -> Optional[dict]:
        return self._find_latest(GOLDEN_CONFIGS, router_hostname)

    def delete_golden_config(self, record_id) -> int:
        return self._delete_one(GOLDEN_CONFIGS, record_id)

    # ------------------------------------------------------------------ #
    #  Nightly Build Configs  (automated nightly backups)                 #
    # ------------------------------------------------------------------ #

    def save_nightly_build_config(self, backup: RouterBackupModel):
        """Automatically called every night to back up the running config."""
        return self._insert(NIGHTLY_BUILD_CONFIGS, backup)

    def get_nightly_build_configs(self, router_hostname: str) -> list:
        return self._find_all(NIGHTLY_BUILD_CONFIGS, router_hostname)

    def get_latest_nightly_build_config(self, router_hostname: str) -> Optional[dict]:
        return self._find_latest(NIGHTLY_BUILD_CONFIGS, router_hostname)

    def delete_nightly_build_config(self, record_id) -> int:
        return self._delete_one(NIGHTLY_BUILD_CONFIGS, record_id)

    # ------------------------------------------------------------------ #
    #  Golden Running Configs  (known-good running configs)               #
    # ------------------------------------------------------------------ #

    def save_golden_running_config(self, backup: RouterBackupModel):
        """Save a config that is verified and known to work."""
        return self._insert(GOLDEN_RUNNING_CONFIGS, backup)

    def get_golden_running_configs(self, router_hostname: str) -> list:
        return self._find_all(GOLDEN_RUNNING_CONFIGS, router_hostname)

    def get_latest_golden_running_config(self, router_hostname: str) -> Optional[dict]:
        return self._find_latest(GOLDEN_RUNNING_CONFIGS, router_hostname)

    def delete_golden_running_config(self, record_id) -> int:
        return self._delete_one(GOLDEN_RUNNING_CONFIGS, record_id)

    # ------------------------------------------------------------------ #
    #  Beta Configs  (staging area before promotion)                      #
    # ------------------------------------------------------------------ #

    def save_beta_config(self, backup: RouterBackupModel):
        """Push a new config to beta for testing."""
        return self._insert(BETA_CONFIGS, backup)

    def get_beta_configs(self, router_hostname: str) -> list:
        return self._find_all(BETA_CONFIGS, router_hostname)

    def get_latest_beta_config(self, router_hostname: str) -> Optional[dict]:
        return self._find_latest(BETA_CONFIGS, router_hostname)

    def delete_beta_config(self, record_id) -> int:
        return self._delete_one(BETA_CONFIGS, record_id)

    def delete_all_beta_configs(self, router_hostname: str) -> int:
        return self._delete_all(BETA_CONFIGS, router_hostname)

    # ------------------------------------------------------------------ #
    #  Workflow: Beta → Golden Running promotion / rollback               #
    # ------------------------------------------------------------------ #

    def promote_beta_to_golden_running(self, router_hostname: str) -> Optional[str]:
        """
        After all tests pass, promote the latest beta config
        to golden running configs and clean up beta.
        Returns the new golden_running_configs _id, or None if no beta config exists.
        """
        latest_beta = self.get_latest_beta_config(router_hostname)
        if not latest_beta:
            return None

        # Build a new model from the beta record
        promoted = RouterBackupModel(
            router_hostname=latest_beta["router_hostname"],
            router_management_ip=latest_beta["router_management_ip"],
            backup_timestamp=datetime.now(),
            backed_up_config=latest_beta["backed_up_config"],
        )

        new_id = self.save_golden_running_config(promoted)

        # Clean up all beta configs for this router after promotion
        self.delete_all_beta_configs(router_hostname)

        return new_id

    def get_rollback_config(self, router_hostname: str) -> Optional[dict]:
        """
        When a beta config fails testing, fetch the latest golden
        running config to restore.
        Returns the config dict, or None if no golden running config exists.
        """
        return self.get_latest_golden_running_config(router_hostname)

    # ------------------------------------------------------------------ #
    #  All configs for a router across every collection                   #
    # ------------------------------------------------------------------ #

    def get_all_configs_for_router(self, router_hostname: str) -> dict:
        """
        Return the latest config from each collection for the given router.
        Result is a dict keyed by collection name, value is the doc or None.
        """
        return {
            BETA_CONFIGS: self.get_latest_beta_config(router_hostname),
            GOLDEN_RUNNING_CONFIGS: self.get_latest_golden_running_config(router_hostname),
            GOLDEN_CONFIGS: self.get_latest_golden_config(router_hostname),
            NIGHTLY_BUILD_CONFIGS: self.get_latest_nightly_build_config(router_hostname),
        }