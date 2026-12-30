from dataclasses import dataclass, field
from pathlib import Path


class Review(Exception):
    """Only curated reason strings may be sent to the operational queue."""


class Missing(Review):
    def __init__(self, slot):
        self.slot = slot
        super().__init__("需要补充指定材料")


class Transient(Exception):
    pass


@dataclass
class Job:
    rid: str
    service: str
    version: int
    fields: dict
    policy: dict
    files: dict[str, bytes]
    names: dict[str, str]
    site: Path
    channel: str = ""
    market_rule: dict = field(default_factory=dict)


@dataclass
class Output:
    name: str
    kind: str
    data: bytes


@dataclass
class Product:
    outputs: list[Output]
    evidence: dict
    internal: list[Output] = field(default_factory=list)
    steps: int = 1
    cost: int = 0
