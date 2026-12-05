"""Decisions about consecutive health checks, independent of Tk and Windows."""
from dataclasses import dataclass, field


@dataclass
class HealthEpisode:
    threshold: int
    failures: dict[str, int] = field(default_factory=dict)
    healthy_cycles: int = 0

    def reset(self):
        self.failures.clear()
        self.healthy_cycles = 0

    def observe(self, hosts, results):
        self.failures = {host: 0 if results[host][0] else self.failures.get(host, 0) + 1
                         for host in hosts}
        self.healthy_cycles = 0 if any(self.failures.values()) else self.healthy_cycles + 1
        return [host for host, count in self.failures.items() if count >= self.threshold]

    @property
    def all_unreachable(self):
        return bool(self.failures) and all(self.failures.values())
