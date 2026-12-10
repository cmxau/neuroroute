"""Settings, model registry, spend guard. Secrets never leave this module."""
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .schemas import ExecMode

PROVIDERS = {"openai", "gemini", "ollama"}
ROLES = ("fast", "strong", "embed")  # required
OPTIONAL_ROLES = ("vision", "audio", "verifier")  # verifier: an independent-family judge for the adaptive_x policy


class Settings(BaseSettings):
    fast_model: str = ""
    strong_model: str = ""
    embed_model: str = ""
    vision_model: str = ""  # optional roles: empty = not configured
    audio_model: str = ""
    fast_fallback_model: str = ""
    strong_fallback_model: str = ""
    verifier_model: str = ""
    verifier_fallback_model: str = ""
    verifier_fallback_price_in_per_m: float | None = None
    verifier_fallback_price_out_per_m: float | None = None
    verifier_price_in_per_m: float | None = None
    verifier_price_out_per_m: float | None = None
    audio_price_in_per_m: float | None = None
    audio_price_out_per_m: float | None = None
    fast_fallback_price_in_per_m: float | None = None  # a fallback is a different model: it never borrows the primary's price
    fast_fallback_price_out_per_m: float | None = None
    strong_fallback_price_in_per_m: float | None = None
    strong_fallback_price_out_per_m: float | None = None
    vision_price_in_per_m: float | None = None
    vision_price_out_per_m: float | None = None
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    ollama_base_url: str | None = None
    spend_cap_usd: float = 2.0
    semantic_cache: bool = False  # off by default and always off in benchmarks
    cache_threshold: float = 0.95  # cosine similarity for a semantic hit
    api_token: SecretStr | None = None  # when set, every /api/ request needs `Authorization: Bearer <token>`
    read_only: bool = False  # hosted demo: every write (inference, tuning, cache, benchmarks) is refused
    rate_limit_per_min: int = 30  # per client address, weighted by model calls an endpoint can start; 0 disables
    max_body_bytes: int = 11_000_000
    db_path: str = "neuroroute.sqlite3"
    lessons_dir: str = str(Path(__file__).resolve().parents[2] / "data" / "lessons")
    cache_dir: str = str(Path(__file__).resolve().parents[2] / "data" / "cache")
    embed_price_in_per_m: float | None = None
    fast_price_in_per_m: float | None = None
    fast_price_out_per_m: float | None = None
    strong_price_in_per_m: float | None = None
    strong_price_out_per_m: float | None = None

    # every env var is prefixed NEUROROUTE_
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", env_prefix="NEUROROUTE_", env_ignore_empty=True
    )

    def provider_configured(self, provider: str) -> bool:
        """Configured, not verified reachable."""
        return {
            "openai": self.openai_api_key is not None,
            "gemini": self.gemini_api_key is not None,
            "ollama": bool(self.ollama_base_url),
        }[provider]

    def secrets(self) -> list[str]:
        return [s.get_secret_value() for s in (self.openai_api_key, self.gemini_api_key, self.api_token) if s]


class ModelSpec(BaseModel):
    role: str
    provider: str
    model_id: str
    configured: bool
    price_in_per_m: float | None = None
    price_out_per_m: float | None = None


def parse_ref(ref: str) -> tuple[str, str]:
    provider, _, model_id = ref.partition(":")
    if provider not in PROVIDERS or not model_id:
        raise ValueError(f"bad model ref {ref!r}; expected <{'|'.join(sorted(PROVIDERS))}>:<model-id>")
    return provider, model_id


def _spec(s: Settings, role: str, ref: str) -> ModelSpec:
    if not ref:  # nothing configured for this required role: refuse requests rather than fall back to a fake
        return ModelSpec(role=role, provider="none", model_id="", configured=False)
    provider, model_id = parse_ref(ref)
    return ModelSpec(role=role, provider=provider, model_id=model_id, configured=s.provider_configured(provider),
                     price_in_per_m=getattr(s, f"{role}_price_in_per_m", None),
                     price_out_per_m=getattr(s, f"{role}_price_out_per_m", None))


def registry(s: Settings) -> list[ModelSpec]:
    specs = [_spec(s, role, getattr(s, f"{role}_model")) for role in ROLES]
    for role in OPTIONAL_ROLES:
        if getattr(s, f"{role}_model"):
            specs.append(_spec(s, role, getattr(s, f"{role}_model")))
    return specs


def fallbacks(s: Settings, role: str) -> list[ModelSpec]:
    """Registered alternatives for a role, tried in order when the primary fails."""
    ref = getattr(s, f"{role}_fallback_model", "")
    if not ref:
        return []
    return [_spec(s, role, ref).model_copy(update={
        "price_in_per_m": getattr(s, f"{role}_fallback_price_in_per_m", None),
        "price_out_per_m": getattr(s, f"{role}_fallback_price_out_per_m", None)})]


def exec_mode(s: Settings) -> ExecMode:
    """Real only if every required role has a configured real provider."""
    roles = {m.role: m for m in registry(s)}
    return ExecMode.REAL if all(roles[r].configured for r in ROLES) \
        else ExecMode.UNCONFIGURED


def cost_usd(spec: ModelSpec, in_tok: int | None, out_tok: int | None) -> float | None:
    """None when tokens or pricing are unknown; never invented."""
    if None in (in_tok, out_tok, spec.price_in_per_m, spec.price_out_per_m):
        return None
    return (in_tok * spec.price_in_per_m + out_tok * spec.price_out_per_m) / 1e6


class SpendGuard:
    """Blocks paid calls once the cap is hit. Unknown costs are counted as 0 but flagged."""

    def __init__(self, cap_usd: float):
        self.cap, self.spent, self.unknown_calls = cap_usd, 0.0, 0

    def allow(self, projected: float = 0.0) -> bool:
        return self.spent + projected <= self.cap

    def record(self, cost: float | None) -> None:
        if cost is None:
            self.unknown_calls += 1
        else:
            self.spent += cost


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_guard() -> SpendGuard:
    from . import store  # lazy: store imports this module
    g = SpendGuard(get_settings().spend_cap_usd)
    g.spent = store.total_cost()  # the cap is lifetime, not per process
    return g
