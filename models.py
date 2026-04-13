from dataclasses import dataclass
from datetime import datetime

@dataclass
class RouterBackupModel:
    """Data model representing a router's backup configuration."""
    router_hostname: str
    router_management_ip: str
    backup_timestamp: datetime
    backed_up_config: str
