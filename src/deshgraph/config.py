"""Load and validate config/scoring.yaml.

Every weight, limit and threshold lives in that file. Code never hard-codes a score.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "scoring.yaml"


class TeamSizeBand(BaseModel):
    max_people: int = Field(gt=0)
    score: float = Field(ge=0, le=1)


class EvidenceRule(BaseModel):
    category: str
    score: float | None = Field(default=None, ge=0, le=1)
    by_team_size: list[TeamSizeBand] | None = None
    fades: bool = True

    @model_validator(mode="after")
    def _exactly_one_score(self) -> "EvidenceRule":
        if (self.score is None) == (self.by_team_size is None):
            raise ValueError("give exactly one of `score` or `by_team_size`")
        if self.by_team_size:
            self.by_team_size = sorted(self.by_team_size, key=lambda b: b.max_people)
        return self

    def base_score(self, n_people: int | None) -> float:
        """Score before fading. 0 means the item is ignored."""
        if self.score is not None:
            return self.score
        bands = self.by_team_size or []
        if n_people is None:
            return min(b.score for b in bands)
        for band in bands:
            if n_people <= band.max_people:
                return band.score
        return 0.0

    def band_name(self, link_type: str, n_people: int | None) -> str:
        """Parameter name used by calibration, e.g. coauthor or coauthor@25."""
        if self.score is not None:
            return link_type
        bands = self.by_team_size or []
        if n_people is None:
            low = min(bands, key=lambda b: b.score)
            return f"{link_type}@{low.max_people}"
        for band in bands:
            if n_people <= band.max_people:
                return f"{link_type}@{band.max_people}"
        return f"{link_type}@ignored"


class CategoryRule(BaseModel):
    combine: Literal["max", "capped_sum"] = "max"
    per_extra_item: float = Field(default=0.0, ge=0, le=1)
    cap: float = Field(default=1.0, ge=0, le=1)


class GraphCfg(BaseModel):
    min_weight: float = 0.02
    max_weight: float = 0.99
    max_hops: int = Field(default=3, ge=1, le=5)
    k_paths: int = Field(default=3, ge=1)
    min_route: float = 0.005


class ResponsivenessCfg(BaseModel):
    prior: tuple[float, float] = (4.0, 1.0)
    min_factor: float = 0.5
    max_factor: float = 1.25
    accepted_statuses: list[str] = ["accepted", "met", "outcome"]
    declined_statuses: list[str] = ["declined", "no_response"]


class FitCfg(BaseModel):
    base: float = 0.4
    sector: float = 0.3
    stage: float = 0.15
    text: float = 0.15
    related_penalty: float = 0.8
    min_fit: float = 0.45
    related_categories: dict[str, list[str]] = {}


class AllocationCfg(BaseModel):
    max_per_ask: int = 3
    candidates_per_target: int = 3
    target_org_capacity: int = 2
    connector_capacity: dict[str, int] = {"default": 2}

    def capacity_for(self, role: str) -> int:
        return self.connector_capacity.get(role, self.connector_capacity.get("default", 2))


class CalibrationCfg(BaseModel):
    min_labels_per_param: int = 5
    prior_strength: float = 4.0
    folds: int = 5


class Config(BaseModel):
    current_year: int | None = None
    half_life_years: float = Field(default=5, gt=0)
    unknown_year_age: float = Field(default=10, ge=0)
    evidence: dict[str, EvidenceRule]
    categories: dict[str, CategoryRule]
    ratings: dict[str, float]
    graph: GraphCfg = GraphCfg()
    responsiveness: ResponsivenessCfg = ResponsivenessCfg()
    fit: FitCfg = FitCfg()
    allocation: AllocationCfg = AllocationCfg()
    calibration: CalibrationCfg = CalibrationCfg()

    @model_validator(mode="after")
    def _categories_exist(self) -> "Config":
        missing = {r.category for r in self.evidence.values()} - set(self.categories)
        if missing:
            raise ValueError(f"evidence uses undefined categories: {sorted(missing)}")
        return self

    @property
    def year(self) -> int:
        return self.current_year or dt.date.today().year

    def fingerprint(self) -> str:
        """Short hash stamped on every output, so results can be reproduced."""
        blob = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:10]


def load_config(path: str | Path | None = None) -> Config:
    path = Path(path) if path else DEFAULT_CONFIG
    with open(path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return Config.model_validate(raw)
