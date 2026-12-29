"""API response models."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: bool
    time: datetime


class SourceState(BaseModel):
    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None
    last_error: str | None = None
    row_count: int | None = None
    stale: bool = False


class SourceOut(BaseModel):
    id: str
    name: str
    used_for: str
    plan: Literal["mvp", "v2", "manual"]
    cadence: str
    core: bool
    licence_expected: str | None
    notes: str | None
    manual_url: str | None
    probe_count: int
    discovery_status: Literal["verified", "partial", "failed", "not_checked"] | None
    discovery_checked_at: datetime | None
    state: SourceState | None


class SourcesList(BaseModel):
    database: bool
    sources: list[SourceOut]


Confidence = Literal["verified", "estimated", "missing"]
# The deal pipeline stages in board order (brief 8.1). Migration 0011 has the same list in a CHECK;
# the Polish labels live in web/src/lib/stages.ts, keyed by these values.
ProjectStage = Literal["new", "watching", "analysis", "owner_contact", "negotiation", "rejected", "secured"]
PowerEvidenceLevel = Literal[
    "rumour", "informal_opinion", "application_filed", "conditions_issued", "agreement_signed"
]
FeedbackReason = Literal[
    "built_up", "land_use", "zoning", "grid", "parcels", "restriction", "unavailable", "other"
]
FeedbackStatus = Literal["new", "confirmed", "rejected", "fixed"]
GridBadgeLabel = Literal["Opublikowana moc", "Bliskość sieci", "Brak danych"]


class SiteSummary(BaseModel):
    """One row of the ranked list. Scores are 0–100; `score` is what the list sorts on by default."""

    site_id: str
    zone_id: str | None
    area_ha: float
    estimated_mw: float  # land capacity (area x MW/ha), not the project size
    # The headline power: min(land capacity, target MW), and the land left beyond it for a second phase.
    project_mw: float
    spare_ha: float
    # Estimated IT power: project_mw / pue (target.pue in config), kept apart from the connection power above.
    # Shown only, no score impact; it_fact carries its provenance (always estimated).
    it_mw: float
    pue: float
    it_fact: FactOut
    score: float
    upside_score: float
    completeness: float = Field(ge=0, le=1)
    excluded: bool
    grid_badge: GridBadgeLabel
    large_campus: bool
    split_suggested: bool
    flags: list[str]
    lon: float  # a point inside the site, WGS84, for the map
    lat: float
    # Names of the administrative units holding the point above; null when admin_units has no match.
    gmina: str | None
    powiat: str | None
    voivodeship: str | None
    # The scored item furthest from its maximum (not bonuses or penalties); null if none falls short.
    weakest_label_pl: str | None
    # estimated_mw is area × density from config: a derived value, so it carries its provenance too.
    mw_fact: FactOut
    # Category per investor profile; null for a site stored before profiles existed, and for parcel checks.
    profile_categories: (
        dict[Literal["built", "container", "pse100"], Literal["green", "yellow", "red", "manual"]] | None
    ) = None


class SiteGroups(BaseModel):
    """How many sites match the filters in each group; `promising` is green and yellow together."""

    promising: int = 0
    manual: int = 0
    red: int = 0

    @property
    def total(self) -> int:
        return self.promising + self.manual + self.red


class SitesPage(BaseModel):
    total: int
    groups: SiteGroups  # under the same filters, whichever group is picked
    offset: int
    limit: int
    items: list[SiteSummary]
    # Pass as `cursor` to get the next page; null on the last page. Opaque: do not parse it.
    next_cursor: str | None = None


class FactOut(BaseModel):
    """A feature value with its provenance (brief section 4: source_id, as_of, confidence)."""

    value: float | int | bool | str
    source_id: str
    as_of: datetime | None
    confidence: Confidence


class ExclusionOut(BaseModel):
    key: str
    reason_pl: str
    mode: Literal["exclude", "penalty"]
    penalty_points: float


class CategoryOut(BaseModel):
    category: str
    points: float
    max_points: float
    upside_points: float


class ScoreItemOut(BaseModel):
    key: str
    category: str
    label_pl: str
    points: float
    max_points: float
    upside_points: float
    confidence: Confidence
    source_id: str | None
    as_of: datetime | None
    explanation_pl: str
    value: float | str | bool | None


class SiteMapOut(BaseModel):
    """The site outline in metres (EPSG:2180, north up) around `origin_2180`, framed like a check sheet."""

    origin_2180: list[float]
    bbox_m: list[float]
    parcel: list[list[list[float]]]


class ProfileReasonOut(BaseModel):
    key: str
    text_pl: str
    source_id: str | None
    as_of: datetime | None


class ProfileToCheckOut(BaseModel):
    key: str
    text_pl: str
    blocking: bool


class ProfileVerdictOut(BaseModel):
    """One investor profile's verdict: green / yellow / red, or manual when a missing answer decides it."""

    profile: Literal["built", "container", "pse100"]
    category: Literal["green", "yellow", "red", "manual"]
    score: float
    blockers: list[ProfileReasonOut]
    to_check: list[ProfileToCheckOut]
    positives: list[ProfileReasonOut]
    # Hard filters in penalty mode that fired: shown first, cap the verdict at yellow. Empty on older sites.
    red_flags: list[ProfileReasonOut] = []


class PowerEvidenceOut(BaseModel):
    """How firmly the power is documented. Typed in by the team, never derived; `recorded` false = default."""

    level: PowerEvidenceLevel = "rumour"
    document_date: date | None = None
    conditions_expiry: date | None = None
    attachment_url: str | None = None
    updated_at: datetime | None = None
    recorded: bool = False


class PowerEvidenceBody(BaseModel):
    level: PowerEvidenceLevel
    document_date: date | None = None
    # Only a granted connection has conditions that expire.
    conditions_expiry: date | None = None
    attachment_url: str | None = Field(default=None, max_length=2000)

    @field_validator("attachment_url")
    @classmethod
    def _http_link(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        link = value.strip()
        parts = urlsplit(link)
        if parts.scheme not in ("http", "https") or not parts.netloc or any(c.isspace() for c in link):
            raise ValueError("Link musi zaczynać się od http:// lub https://.")
        return link

    @model_validator(mode="after")
    def _expiry_needs_conditions(self) -> PowerEvidenceBody:
        if self.conditions_expiry is not None and self.level not in ("conditions_issued", "agreement_signed"):
            raise ValueError("Termin ważności dotyczy tylko wydanych warunków lub podpisanej umowy.")
        return self


class Level2Out(BaseModel):
    """Search funnel level 2 of a site: have KIUG (soil) and KIMPZP (point zoning) been asked? (PLAN.md F2)"""

    depth: Literal[1, 2] = 1  # 1: "nie sprawdzono" (soil and point zoning), 2: checked
    deepened_at: datetime | None = None
    job_id: int | None = None  # the latest on-demand `deepen` job of this site, if any
    job_status: Literal["pending", "running", "done", "failed"] | None = None


class NearbyGridOut(BaseModel):
    """Stations nearest to the site in the current station table, in km (straight line, OSM: an estimate).

    The stored features keep the distances of the site's last search; a site searched before stations had
    classes counts a customer's station there as a GPZ. These follow the classes of today.
    """

    operator_gpz_km: float | None = None
    unknown_station_km: float | None = None  # 110 kV/SN, owner not known
    customer_station_km: float | None = None
    generator_station_km: float | None = None
    pse_km: float | None = None  # nearest PSE 220/400 kV station
    pse_second_km: float | None = None  # second, independent one


class PublishedGpzOut(BaseModel):
    """The station the published MW belongs to, and the nearer one without data. The MW itself is the fact
    `published_gpz_headroom_mw`."""

    label: str  # "GPZ Kiedrzyn"
    km: float
    group: str | None = None  # the MW is shared by this group of stations
    match: str  # manual | name | location | location_and_name
    source_id: str
    as_of: datetime | None = None
    confidence: str
    nearer_label: str | None = None  # null also when the nearer station has no name on the map
    nearer_km: float | None = None
    text_pl: str


class SiteDetail(SiteSummary):
    parcel_ids: list[str]
    scored_at: datetime
    exclusions: list[ExclusionOut]
    categories: list[CategoryOut]
    items: list[ScoreItemOut]
    features: dict[str, FactOut]
    geometry: dict[str, Any]  # GeoJSON polygon, WGS84
    map: SiteMapOut
    profiles: dict[str, ProfileVerdictOut] | None = None  # None for a site stored before profiles existed
    # Per the requesting user (watched) and shared by the team (stage, note); only the site card fills them.
    watched: bool = False
    stage: ProjectStage | None = None
    project_note: str | None = None
    power_evidence: PowerEvidenceOut = PowerEvidenceOut()
    level2: Level2Out = Level2Out()
    nearby_grid: NearbyGridOut = NearbyGridOut()
    published_gpz: PublishedGpzOut | None = None  # null: no published MW, or measured before 30.12.2026
    # Open ("new") problem reports and the most frequent reason among them, for the card's warning badge.
    feedback_open: int = 0
    feedback_top_reason: FeedbackReason | None = None


class FeedbackBody(BaseModel):
    reason: FeedbackReason
    comment: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _clean(self) -> FeedbackBody:
        text = (self.comment or "").strip()
        self.comment = text or None
        if self.reason == "other" and self.comment is None:
            raise ValueError("Przy powodzie „Inne” opis jest wymagany.")
        return self


class FeedbackStatusBody(BaseModel):
    status: FeedbackStatus


class FeedbackOut(BaseModel):
    id: int
    site_id: str
    reason: FeedbackReason
    comment: str | None = None
    snapshot: dict[str, Any]
    status: FeedbackStatus
    created_at: datetime
    created_by: int | None = None
    author_email: str | None = None
    resolved_at: datetime | None = None
    # True for the author and for an admin: the card shows "Usuń" only then.
    can_delete: bool = False


class FeedbackPage(BaseModel):
    items: list[FeedbackOut]
    total: int


class WatchState(BaseModel):
    watched: bool


class ProjectBody(BaseModel):
    stage: ProjectStage
    # Omitted keeps the stored note; null or "" clears it.
    owner_note: str | None = Field(default=None, max_length=2000)


class ProjectState(BaseModel):
    stage: ProjectStage
    owner_note: str | None
    updated_at: datetime


class CoverageArea(BaseModel):
    """Kept sites of one administrative area (not excluded) and how many of them have data.

    `with_data`, `total` and `share` follow the requested item: sites for a single item,
    score items for `all`. `by_item` is always filled, so one response serves the table.
    """

    teryt: str
    name: str
    sites: int
    with_data: int
    total: int
    share: float = Field(ge=0, le=1)
    by_item: dict[str, float]  # share of the area's kept sites with data, per tracked item
    geometry: dict[str, Any] | None = None  # GeoJSON, WGS84, simplified for display; only when asked for
    # RCN land transactions imported inside the area (comparable or not); fewer than 20 is "słabe dane".
    rcn_count: int = 0
    rcn_weak: bool = True


class StationClassShare(BaseModel):
    """110 kV/SN stations of one voivodeship by class; a high `unknown_share` means a guessed GPZ score."""

    teryt: str
    name: str
    operator_gpz: int
    generator: int
    customer: int
    unknown: int
    unknown_share: float = Field(ge=0, le=1)


class CoverageOut(BaseModel):
    level: Literal["wojewodztwo", "powiat", "gmina"]
    item: str
    areas: list[CoverageArea]
    # Always per voivodeship, whatever `level` is; empty when no grid is loaded.
    station_classes: list[StationClassShare] = []


class PriceGroup(BaseModel):
    """Land price statistics of one group of RCN transactions, in zł/m²."""

    count: int
    median_zl_m2: float | None
    p25_zl_m2: float | None
    p75_zl_m2: float | None
    first_date: date | None
    last_date: date | None
    # Too few transactions within `radius_km`: this group's figures come from the whole powiat.
    widened: bool = False
    confidence: Literal["verified", "estimated", "missing"] = "missing"


class PriceComparables(BaseModel):
    """RCN transactions near a site: agricultural land apart from the rest, with provenance."""

    agricultural: PriceGroup
    other: PriceGroup
    widened: bool  # either group was widened to the powiat
    radius_km: float
    months: int
    source_id: str
    as_of: datetime | None  # when the transactions were last imported
    confidence: Literal["verified", "estimated", "missing"]


class SitePrices(BaseModel):
    comparables: PriceComparables
    asking_zl_m2: float | None
    asking_updated_at: datetime | None
    # Asking price above `outlier_factor` (10) times the agricultural median shown above.
    asking_outlier: bool
    # The outlier check used the powiat-wide agricultural median (the group was widened).
    asking_outlier_widened: bool = False


class AskingPriceBody(BaseModel):
    zl_m2: float | None = Field(gt=0, le=10_000_000)  # null clears the asking price
