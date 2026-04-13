"""
Seed script — pushes sample configs into the production database
for golden_configs, golden_running_configs, and nightly_build_configs.

Run with:  python test_init.py
"""

from datetime import datetime
from db_ops import DBops
from models import RouterBackupModel


CONNECTION_STRING = "mongodb://127.0.0.1:27017"
DB_NAME = "network_backups"

ROUTERS = [
    {"hostname": f"R{i}", "mgmt_ip": f"192.168.100.{i}"}
    for i in range(1, 6)
]


def sample_config(hostname, mgmt_ip):
    return f"""\
!
hostname {hostname}
!
interface GigabitEthernet0/0
 ip address {mgmt_ip} 255.255.255.0
 no shutdown
!
interface GigabitEthernet0/1
 ip address 10.0.{mgmt_ip.split('.')[-1]}.1 255.255.255.0
 no shutdown
!
router ospf 1
 network 10.0.0.0 0.0.0.255 area 0
!
end"""


def seed():
    db = DBops(connection_string=CONNECTION_STRING, db_name=DB_NAME)

    for router in ROUTERS:
        hostname = router["hostname"]
        mgmt_ip = router["mgmt_ip"]
        config_text = sample_config(hostname, mgmt_ip)

        backup = RouterBackupModel(
            router_hostname=hostname,
            router_management_ip=mgmt_ip,
            backup_timestamp=datetime.now(),
            backed_up_config=config_text,
        )

        golden_id = db.save_golden_config(backup)
        print(f"[{hostname}] golden_configs          -> {golden_id}")

        golden_running_id = db.save_golden_running_config(backup)
        print(f"[{hostname}] golden_running_configs  -> {golden_running_id}")

        nightly_id = db.save_nightly_build_config(backup)
        print(f"[{hostname}] nightly_build_configs   -> {nightly_id}")

        print()

    print("Done — seeded all 3 collections for 5 routers (R1-R5).")


if __name__ == "__main__":
    seed()
