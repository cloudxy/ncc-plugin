from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Login(Strict):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class CredentialChangeInput(Strict):
    current_password: str = Field(min_length=1, max_length=1024)
    new_username: str = Field(min_length=2, max_length=128)
    new_password: str = Field(min_length=12, max_length=1024)


class ScopeInput(Strict):
    name: str = Field(min_length=1, max_length=256)
    kind: Literal["author", "universe", "series", "book", "research", "branch"] = "book"
    parent_id: str | None = None
    base_id: str | None = None
    base_version: int | None = Field(default=None, ge=0)


class ScopeRename(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    archived: bool | None = None

    @model_validator(mode="after")
    def check_non_empty_patch(self):
        if self.name is None and self.archived is None:
            raise ValueError("名称与归档状态至少提供一项")
        return self


ScopePatch = ScopeRename


Capability = Literal["text", "text_to_image", "video", "image_to_image", "image_to_video", "text_to_video"]
Purpose = Literal["plan", "write", "revise", "judge", "judge_secondary"]


class ModelConfigurationInput(Strict):
    id: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=1, max_length=80)
    supplier: str = Field(default="兼容接口", max_length=64)
    platform_id: str = Field(default="", max_length=64)
    transport: Literal["http", "cli_oauth"] = "http"
    cli_provider: Literal["", "grok", "codex", "agy"] = ""
    base_url: str = Field(default="", max_length=512)
    auth_ref: str = Field(default="NCC_MODEL_KEY", max_length=128)
    model_key: str = Field(default="", max_length=128)
    capabilities: list[Capability] | None = Field(default=None, max_length=6)
    purposes: list[Purpose] = Field(default_factory=list, max_length=5)
    enabled: bool = False

    @field_validator("id")
    @classmethod
    def blank_id(cls, value):
        if value is None:
            return None
        text = value.strip()
        return text or None

    @model_validator(mode="after")
    def check_capabilities_and_purposes(self):
        if self.capabilities is None:
            if not self.purposes:
                raise ValueError("至少选择一项模型能力或小说文本用途")
            self.capabilities = ["text"]
        else:
            seen: list[Capability] = []
            for item in self.capabilities:
                if item not in seen:
                    seen.append(item)
            if not seen:
                raise ValueError("至少选择一项模型能力")
            self.capabilities = seen
            if "text" not in seen and self.purposes:
                raise ValueError("未声明文本能力的模型不能勾选小说文本进阶用途")
            if "text" in seen and not self.purposes:
                self.purposes = ["plan", "write", "revise", "judge"]
        return self


class ModelEnabledInput(Strict):
    enabled: bool


class ModelDefaultInput(Strict):
    purpose: Purpose
    configuration_id: str = Field(default="", max_length=80)


class CapabilityDefaultInput(Strict):
    capability: Capability
    source: Literal["", "api", "subscription"] = ""
    configuration_id: str = Field(default="", max_length=80)
    provider: Literal["", "grok", "codex", "agy"] = ""
    model_key: str = Field(default="", max_length=128)

    @model_validator(mode="after")
    def check_source_target(self):
        if self.source == "api" and (not self.configuration_id.strip() or not self.model_key.strip()):
            raise ValueError("API 默认配置需要同时指定已保存的配置标识与一致的模型标识")
        if self.source == "subscription" and (not self.provider.strip() or not self.model_key.strip()):
            raise ValueError("订阅默认配置需要指定订阅平台与公开模型标识")
        return self


class SubscriptionModelInput(Strict):
    model: str | None = Field(default=None, min_length=1, max_length=128)
    text_model: str | None = Field(default=None, min_length=1, max_length=128)
    image_model: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def check_any_model(self):
        if self.model is None and self.text_model is None and self.image_model is None:
            raise ValueError("文本模型与图片模型至少提供一项")
        return self


class Operation(Strict):
    op: Literal["create", "update", "retire", "restore", "fact", "retract", "name", "adopt", "definition"]
    entity_id: str | None = None
    expected: str | None = None
    kind: str | None = Field(default=None, max_length=128)
    name: str | None = Field(default=None, max_length=512)
    data: dict[str, Any] | None = None
    unset: list[str] = Field(default_factory=list, max_length=100)
    text: str | None = Field(default=None, max_length=2_000_000)
    secret: bool | None = None
    reactivate: bool = False
    fact: dict[str, Any] | None = None
    fact_id: str | None = None
    definition: dict[str, Any] | None = None
    definition_id: str | None = None
    revision_id: str | None = None
    target_scope: str | None = None
    target_version: int | None = Field(default=None, ge=0)


class ChangeInput(Strict):
    title: str = Field(min_length=1, max_length=256)
    base_version: int = Field(ge=0)
    operations: list[Operation] = Field(min_length=1, max_length=500)


class MaintenanceInput(Strict):
    action: Literal["restore", "merge", "split", "branch_merge"]
    base_version: int = Field(ge=0)
    entity_id: str | None = None
    target_id: str | None = None
    revision_id: str | None = None
    branch_id: str | None = None
    name: str | None = Field(default=None, max_length=512)
    text: str = Field(default="", max_length=2_000_000)
    fields: list[str] = Field(default_factory=list, max_length=100)
    choices: dict[str, Literal["source", "target"]] = Field(default_factory=dict)


class EditChange(ChangeInput):
    draft_version: int = Field(ge=1)


class Query(Strict):
    q: str = Field(default="", max_length=256)
    kind: str | None = None
    kinds: list[str] = Field(default_factory=list, max_length=64)
    exclude_kinds: list[str] = Field(default_factory=list, max_length=64)
    as_of: int | None = Field(default=None, ge=0)
    role: Literal["author", "writer", "reader"] = "author"
    chapter_id: str | None = None
    offset: int = Field(default=0, ge=0, le=100_000)
    limit: int = Field(default=50, ge=1, le=200)
    include_deleted: bool = False
    filters: list[dict] = Field(default_factory=list, max_length=12)
    sort: Literal["name", "position", "created_at", "version"] = "name"
    descending: bool = False

    @field_validator("kinds", "exclude_kinds", mode="before")
    @classmethod
    def normalize_kind_lists(cls, value):
        if value is None:
            return []
        return value

    @field_validator("kinds", "exclude_kinds")
    @classmethod
    def check_kind_items(cls, value):
        cleaned = []
        for item in value:
            if not isinstance(item, str) or not (0 < len(item.strip()) <= 128):
                raise ValueError("类型筛选项必须为非空字符串")
            cleaned.append(item.strip())
        return cleaned


class StateQuery(Query):
    subject_id: str | None = None
    predicate: str | None = None
    calendar: str | None = None
    world_at: Decimal | None = None
    category: str | None = None


class CrossScopeRef(Strict):
    scope_id: str = Field(min_length=1, max_length=64)
    entity_id: str = Field(min_length=1, max_length=64)


class CreationInput(Strict):
    objective: str = Field(min_length=1, max_length=12000)
    scheme: Literal["P1", "P2", "P3", "P4", "P5"] = "P1"
    mode: Literal["create", "assess"] = "create"
    content_scheme: Literal["P1", "P2", "P3", "P4"] | None = None
    selection_start: int | None = Field(default=None, ge=0)
    selection_end: int | None = Field(default=None, ge=1)
    entity_id: str | None = None
    kind: str = Field(default="chapter", max_length=128)
    name: str = Field(default="创作候选", min_length=1, max_length=512)
    delegation_id: str | None = None
    source_ids: list[str] = Field(default_factory=list, max_length=30)
    max_revisions: int = Field(default=2, ge=0, le=2)
    token_budget: int = Field(default=24000, ge=1000, le=100000)
    stages: list[Literal["plan", "judge_plan", "write", "judge", "revise"]] | None = Field(
        default=None, max_length=5
    )
    guidance: str = Field(default="", max_length=8000)
    beat_outline: str = Field(default="", max_length=16000)
    commons_refs: list[CrossScopeRef] = Field(default_factory=list, max_length=20)
    builtin_commons_ids: list[str] = Field(default_factory=list, max_length=20)
    market_playbook_id: str | None = Field(default=None, max_length=64)
    independent_continuity: bool | None = None


class ReorderItem(Strict):
    entity_id: str = Field(min_length=1, max_length=64)
    position: int = Field(ge=0)
    parent_id: str | None = Field(default=None, max_length=64)
    include_parent: bool = False


class StudioReorderInput(Strict):
    base_version: int = Field(ge=0)
    items: list[ReorderItem] = Field(min_length=1, max_length=200)


class StudioMarketConfigInput(Strict):
    playbook_id: str = Field(default="", max_length=64)
    custom_track: str = Field(default="", max_length=128)
    target_min_words: int = Field(default=2500, ge=200, le=50000)
    target_max_words: int = Field(default=4500, ge=200, le=50000)
    poison_notes: list[str] = Field(default_factory=list, max_length=30)
    direction_note: str = Field(default="", max_length=4000)

    @field_validator("poison_notes")
    @classmethod
    def poison_item_length(cls, value):
        for item in value:
            if not isinstance(item, str) or len(item) > 400:
                raise ValueError("毒点条目过长或不是文字")
        return value

    @field_validator("target_max_words")
    @classmethod
    def word_band(cls, value, info):
        minimum = info.data.get("target_min_words", 2500)
        if value < minimum:
            raise ValueError("目标字数上限不能低于下限")
        return value


class StudioFoundingInput(Strict):
    soul_question: str = Field(default="", max_length=1000)
    soul_answer: str = Field(default="", max_length=1000)
    soul_injustice: str = Field(default="", max_length=1000)
    soul_ending: str = Field(default="", max_length=1000)
    soul_arc: Literal["", "正向", "负向", "平弧"] = ""
    soul_status: Literal["", "暂定", "确定"] = ""
    contract_main: str = Field(default="", max_length=500)
    contract_extras: list[str] = Field(default_factory=list, max_length=12)
    contract_audience: str = Field(default="", max_length=500)
    poison_lines: list[str] = Field(default_factory=list, max_length=30)
    writing_mode: Literal["", "建筑师", "混合", "园丁"] = ""
    style_anchor: str = Field(default="", max_length=4000)

    @field_validator("contract_extras")
    @classmethod
    def check_contract_extras(cls, value):
        cleaned = []
        for item in value:
            if not isinstance(item, str) or len(item) > 120:
                raise ValueError("副契约条目过长或不是文字")
            if item.strip():
                cleaned.append(item.strip())
        return cleaned

    @field_validator("poison_lines")
    @classmethod
    def check_poison_lines(cls, value):
        cleaned = []
        for item in value:
            if not isinstance(item, str) or len(item) > 400:
                raise ValueError("毒点条目过长或不是文字")
            if item.strip():
                cleaned.append(item.strip())
        return cleaned


class Intervention(Strict):
    action: Literal["pause", "cancel", "resume", "change_objective", "choose"]
    objective: str | None = Field(default=None, max_length=12000)
    candidate: int | None = Field(default=None, ge=0)


class AuthorDraft(Strict):
    version: int = Field(ge=0)
    entity_id: str | None = None
    baseline: str | None = None
    name: str = Field(default="", max_length=512)
    text: str = Field(default="", max_length=2_000_000)
    scheme: Literal["P1", "P2", "P3", "P4", "P5"] = "P1"
    beat_outline: str = Field(default="", max_length=16000)
    hook: str = Field(default="", max_length=2000)
    pov: str = Field(default="", max_length=256)
    plotline: str = Field(default="", max_length=512)
    target_words: str = Field(default="", max_length=32)
    chapter_status: str = Field(default="", max_length=32)
    key_chapter: bool | None = None
    has_draft: bool = True


class Dimension(Strict):
    score: Decimal = Field(ge=0, le=5)
    evidence: list[str] = Field(min_length=1, max_length=8)
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("score")
    @classmethod
    def half_steps(cls, value):
        if value * 2 != int(value * 2):
            raise ValueError("分项分数必须是0.5的倍数")
        return value


class AssessmentReport(Strict):
    dimensions: dict[str, Dimension]
    hard: Literal["pass", "fail", "unknown"]
    observations: list[dict] = Field(default_factory=list, max_length=100)
    coverage: Literal["complete", "incomplete"]
    summary: str = Field(min_length=1, max_length=4000)
    suggestions: list[str] = Field(default_factory=list, max_length=10)


class FactInput(Strict):
    predicate: str = Field(min_length=1, max_length=128)
    category: Literal["fact", "relation", "name", "belief", "reveal", "plan"] = "fact"
    object_id: str | None = None
    value: dict = Field(default_factory=dict)
    calendar: str | None = None
    world_from: Decimal | None = None
    world_to: Decimal | None = None
    chapter_id: str | None = None
    supersedes: str | None = None
    secret: bool = False
    source: dict


class DefinitionInput(Strict):
    key: str = Field(pattern=r"^[\w:.-]{1,128}$")
    version: int = Field(ge=1)
    spec: dict


class MemberInput(Strict):
    user_id: str | None = Field(default=None, max_length=64)
    username: str | None = Field(default=None, max_length=128)
    actions: list[Literal["read", "edit", "adopt", "assess", "export", "secret", "admin", "operate"]]

    @model_validator(mode="after")
    def check_member_target(self):
        has_id = isinstance(self.user_id, str) and bool(self.user_id.strip())
        has_name = isinstance(self.username, str) and bool(self.username.strip())
        if not has_id and not has_name:
            raise ValueError("成员标识 user_id 或用户名 username 至少提供一项")
        return self


class UserInput(Strict):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=12, max_length=1024)


class UserUpdateInput(Strict):
    active: bool | None = None
    admin: bool | None = None
    reset_password: str | None = Field(default=None, min_length=12, max_length=1024)

    @model_validator(mode="after")
    def check_user_patch(self):
        if self.active is None and self.admin is None and self.reset_password is None:
            raise ValueError("至少提供一项账号修改字段")
        return self


class StudioMapConfigInput(Strict):
    basemap_attachment_id: str | None = Field(default=None, max_length=64)


class StudioPlightSnapshotInput(Strict):
    overhead: str = Field(default="", max_length=1000)
    peers: str = Field(default="", max_length=1000)
    shortfall: str = Field(default="", max_length=1000)
    leverage: str = Field(default="", max_length=1000)
    since_ch: int | None = Field(default=None, ge=1)
    until_ch: int | None = Field(default=None, ge=1)
    since_chapter_id: str | None = Field(default=None, max_length=64)
    until_chapter_id: str | None = Field(default=None, max_length=64)


class StudioPlightInput(Strict):
    current: StudioPlightSnapshotInput | None = None
    history: list[StudioPlightSnapshotInput] = Field(default_factory=list, max_length=100)
    cleared_ch: int | None = Field(default=None, ge=1)


class StudioUnitItemInput(Strict):
    id: str = Field(min_length=1, max_length=32)
    studio_id: str | None = Field(default=None, max_length=64)
    start: int = Field(ge=1)
    end: int | None = Field(default=None, ge=1)
    title: str = Field(default="", max_length=256)
    status: Literal["open", "closed"] = "open"
    countdown: str = Field(default="", max_length=500)
    milestone: str = Field(default="", max_length=500)
    arc_ch: int | None = Field(default=None, ge=1)
    start_chapter_id: str | None = Field(default=None, max_length=64)
    end_chapter_id: str | None = Field(default=None, max_length=64)
    arc_chapter_id: str | None = Field(default=None, max_length=64)
    opened_at: str | None = Field(default=None, max_length=64)
    closed_at: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.end is not None and self.end < self.start:
            raise ValueError("单元结束章不能早于起始章")
        if self.arc_ch is not None and self.arc_ch < self.start:
            raise ValueError("弧光章不能早于单元起始章")
        return self


class StudioUnitsInput(Strict):
    units: list[StudioUnitItemInput] = Field(default_factory=list, max_length=200)


class StudioReviewConfigInput(Strict):
    independent_continuity: Literal["off", "auto", "always"] = "off"


class DelegationInput(Strict):
    target_ids: list[str] = Field(min_length=1, max_length=100)
    schemes: list[Literal["P1", "P2", "P3", "P4", "P5"]] = Field(min_length=1, max_length=5)
    hours: int = Field(default=24, ge=1, le=168)
    count: int = Field(default=3, ge=1, le=100)
    mode: Literal["calibrated", "author_trial"] = "calibrated"
    note: str = Field(default="", max_length=4000)


class CalibrationSample(Strict):
    source_group: str = Field(min_length=1, max_length=128)
    split: Literal["development", "holdout"]
    assessment_ids: list[str] = Field(min_length=1, max_length=10)
    planted_severity: Literal["none", "critical", "major"] = "none"


class CalibrationPreference(Strict):
    left: str
    right: str
    choice: Literal["left", "right"]


class CalibrationInput(Strict):
    scheme: Literal["P1", "P2", "P3", "P4", "P5"]
    evaluator: str = Field(min_length=1, max_length=128)
    samples: list[CalibrationSample] = Field(min_length=1, max_length=1000)
    preferences: list[CalibrationPreference] = Field(default_factory=list, max_length=1000)
    activate: bool = False
    note: str = Field(min_length=1, max_length=4000)
