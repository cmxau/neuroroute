import base64
"""Typed contracts shared by every stage. Extra fields are rejected."""
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Route(StrEnum):
    DIRECT_FAST = "DIRECT_FAST"
    RAG_ANSWER = "RAG_ANSWER"
    TOOL_ASSISTED = "TOOL_ASSISTED"
    COMPLEX_SYNTHESIS = "COMPLEX_SYNTHESIS"
    ESCALATED_VERIFY = "ESCALATED_VERIFY"
    MULTIMODAL = "MULTIMODAL"
    UNSUPPORTED_OR_CLARIFY = "UNSUPPORTED_OR_CLARIFY"
    SEMANTIC_CACHE = "SEMANTIC_CACHE"  # exact/embedding-similarity hit; never used in benchmarks


class Intent(StrEnum):
    FACTUAL = "factual"
    EXPLANATION = "explanation"
    SUMMARIZATION = "summarization"
    DOCUMENT_QA = "document_qa"
    TOOL_ACTION = "tool_action"
    REASONING = "reasoning"
    UNSUPPORTED = "unsupported"


class Level(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Complexity(StrEnum):
    SIMPLE = "simple"
    MODERATE = "moderate"
    COMPLEX = "complex"


class ModalityDecision(StrEnum):
    TEXT_ONLY = "text_only"
    NEEDS_IMAGE = "needs_image"
    NEEDS_AUDIO = "needs_audio"


class BudgetClass(StrEnum):
    EASY = "easy"
    MODERATE = "moderate"
    HIGH_RISK = "high_risk"


class NodeType(StrEnum):
    """The allow-list. The planner may only emit these."""
    PROFILE = "profile"
    ESTIMATE = "estimate"
    RETRIEVE = "retrieve"
    RERANK = "rerank"
    GENERATE_FAST = "generate_fast"
    GENERATE_STRONG = "generate_strong"
    TOOL = "tool"
    VERIFY = "verify"
    EVALUATE = "evaluate"
    CLARIFY = "clarify"
    TRANSCRIBE = "transcribe"
    VISION = "vision"
    CACHE = "cache"


class NodeStatus(StrEnum):
    PLANNED = "planned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    ESCALATED = "escalated"


class Termination(StrEnum):
    THRESHOLD_MET = "threshold_met"
    BUDGET_EXHAUSTED = "budget_exhausted"
    MAX_STEPS = "max_steps"
    MAX_ESCALATIONS = "max_escalations"
    DIMINISHING_RETURNS = "diminishing_returns"
    SPEND_CAP = "spend_cap"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    SAFE_STOP = "safe_stop"
    NEEDS_CLARIFICATION = "needs_clarification"
    UNSUPPORTED = "unsupported"


class ExecMode(StrEnum):
    REAL = "real_provider"
    UNCONFIGURED = "unconfigured"  # a required model or key is missing: inference is refused


class Status(StrEnum):
    COMPLETED = "completed"
    STOPPED = "stopped"  # safe stop / clarification / unsupported
    FAILED = "failed"


# ---- request ----
class Preferences(Model):
    quality_priority: str = "balanced"
    max_latency_ms: int | None = Field(None, gt=0)
    max_estimated_cost_usd: float | None = Field(None, gt=0)
    max_output_tokens: int | None = Field(None, ge=50, le=600)  # may only lower the default of 600
    risk_sensitivity: Literal["normal", "high"] = "normal"  # "high" forces the high-risk budget class (strong model + verifier)


MIME_OK = {"image/png", "image/jpeg", "image/webp", "image/gif", "audio/mpeg", "audio/wav", "audio/x-wav",
           "audio/mp4", "audio/m4a", "audio/ogg", "audio/flac", "audio/webm", "text/plain", "text/markdown"}
DOC_MIMES = {"text/plain", "text/markdown"}
MAX_DOC_CHARS = 200_000  # across all uploaded documents in one request


class Attachment(Model):
    name: str = Field(max_length=200)
    mime: str
    data_b64: str = Field(max_length=7_000_000)  # about 5 MB of binary

    @field_validator("mime")
    @classmethod
    def _mime(cls, v: str) -> str:
        if v not in MIME_OK:
            raise ValueError(f"unsupported attachment type {v!r}")
        return v


class InferRequest(Model):
    message: str = Field(min_length=1, max_length=8000)
    context_id: str | None = None
    attachments: list[Attachment] = Field(default=[], max_length=4)
    preferences: Preferences = Preferences()
    metadata: dict[str, str] = {}
    tool_input: dict[str, Any] | None = None  # structured arguments for allow-listed tools

    @model_validator(mode="after")
    def _docs(self):
        """Uploaded documents must be UTF-8 text and bounded; the decoded text is what retrieval sees."""
        total = 0
        for a in self.attachments:
            if a.mime in DOC_MIMES:
                try:
                    total += len(base64.b64decode(a.data_b64, validate=True).decode("utf-8"))
                except Exception:
                    raise ValueError(f"{a.name!r} is not valid base64 UTF-8 text") from None
        if sum(len(a.data_b64) for a in self.attachments) > 10_000_000:
            raise ValueError("attachments together are larger than about 7 MB")
        if total > MAX_DOC_CHARS:
            raise ValueError(f"uploaded documents are {total:,} characters; the limit is {MAX_DOC_CHARS:,}")
        return self


# ---- estimator ----
class Estimate(Model):
    intent: Intent
    complexity: Complexity
    risk: Level
    needs_retrieval: bool
    needs_tool: bool
    tool: str | None = None  # allow-listed tool name
    has_media: bool = False  # an attachment matching modality_decision was supplied
    modality_decision: ModalityDecision
    modality_reason: str
    budget_class: BudgetClass
    rationale: str


class Budget(Model):
    max_nodes: int = 12
    max_model_calls: int
    max_escalations: int
    node_timeout_s: float = 30
    deadline_s: float
    max_cost_usd: float
    reasoning: str  # minimal | low | higher


# ---- plan ----
class PlanNode(Model):
    id: str
    type: NodeType
    purpose: str
    depends_on: list[str] = []
    component: str | None = None  # registry key, e.g. "fast", "strong", "calculator"
    timeout_s: float = 30
    retries: int = 0
    max_cost_usd: float | None = None
    args: dict[str, str] = {}


class Candidate(Model):
    """One candidate graph the planner scored. Losers are kept for the trace."""
    route: Route
    node_types: list[NodeType]
    expected_cost_usd: float
    expected_latency_ms: float
    expected_success: float = Field(ge=0, le=1)
    chosen: bool = False
    rejection_reason: str | None = None


class Plan(Model):
    route: Route
    route_reason: str
    nodes: list[PlanNode]
    candidates: list[Candidate] = []


# ---- execution ----
class NodeRecord(Model):
    node_id: str
    node_type: NodeType
    component: str | None = None
    provider: str | None = None
    model_id: str | None = None
    status: NodeStatus
    started_at: float | None = None
    finished_at: float | None = None
    duration_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    tokens_source: str | None = None  # "provider" | "estimated"
    estimated_cost_usd: float | None = None  # None = unknown, never guessed
    attempt: int = 1
    error_code: str | None = None
    error_message: str | None = None  # redacted


class Confidence(Model):
    score: float = Field(ge=0, le=1)
    label: str
    signals: dict[str, float | bool | None]
    calibrated: bool = False
    calibrated_probability: float | None = None  # set only when the active calibrator has a held-out error


class Source(Model):
    source_id: str
    chunk_id: str
    source_name: str
    retrieval_score: float
    rerank_score: float | None = None
    excerpt: str
    used_in_answer: bool = False


class Calibration(Model):
    method: str
    cv_error: float | None = None  # mean 5-fold ECE on the fitting rows
    heldout_auc: float | None = None  # confidence vs correctness on the held-out split; 0.5 = no discrimination
    heldout_error: float | None = None  # `calibrated` may be true only if this is set
    params: list[float] | None = None  # Platt [a, b]


class RoutePrior(Model):
    tier: str  # fast | strong | tool
    route: Route
    complexity: Complexity
    intent: Intent | None = None
    success_rate: float = Field(ge=0, le=1)
    mean_cost_usd: float
    mean_latency_ms: float
    n: int = Field(ge=0)


class Policy(Model):
    """Contents of policy.json, written by the tuner and read by the planner."""
    version: int
    source: str  # hand_set | tuned | online_update
    fitted_on: str | None = None
    confidence_threshold: dict[BudgetClass, float]
    escalation_min_delta: float = Field(0.05, ge=0)
    priors: list[RoutePrior] = []
    calibration: Calibration | None = None


class Execution(Model):
    total_latency_ms: float
    total_tokens: int | None
    estimated_cost_usd: float | None
    model_calls: int
    mode: ExecMode


class InferResponse(Model):
    request_id: str
    status: Status
    answer: str | None
    route: Route
    route_reason: str
    termination_reason: Termination
    confidence: Confidence | None
    sources: list[Source] = []
    execution: Execution
    trace_url: str


class Trace(Model):
    request_id: str
    message_preview: str | None = None  # first ~140 chars of the request, for the trace list
    created_at: float
    estimate: Estimate
    budget: Budget
    plan: Plan
    nodes: list[NodeRecord]
    sources: list[Source] = []
    escalations: list[str] = []
    response: InferResponse


class TraceSummary(Model):
    request_id: str
    created_at: float
    message_preview: str | None
    route: Route
    status: Status
    termination_reason: Termination
    confidence: float | None
    latency_ms: float
    cost_usd: float | None
    tokens: int | None
    model_calls: int
    escalations: int


class MetricsSummary(Model):
    total_requests: int
    by_status: dict[str, int]
    by_route: dict[str, int]
    latency_ms_mean: float | None
    latency_ms_p50: float | None
    latency_ms_p95: float | None
    total_tokens: int | None
    estimated_cost_usd: float | None
    escalation_rate: float | None
