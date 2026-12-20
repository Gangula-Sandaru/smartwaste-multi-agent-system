"""Gemini API service for extracting structured citizen waste reports."""

from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import time
from typing import Any

try:
    from pydantic import BaseModel, Field
except ImportError:  # pragma: no cover - fallback when pydantic is unavailable
    BaseModel = None  # type: ignore[assignment,misc]
    Field = None  # type: ignore[assignment]

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover - fallback when google-genai is unavailable
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]


DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "settings.json"
)
DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
DEFAULT_LOG_PATH = Path(__file__).resolve().parent.parent / "logs" / "gemini.log"


def _get_gemini_logger() -> logging.Logger:
    """Return a configured logger for Gemini API requests and responses."""
    logger = logging.getLogger("smartwaste.gemini")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    try:
        DEFAULT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(DEFAULT_LOG_PATH, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        pass

    return logger


logger = _get_gemini_logger()


def _read_env_file_value(env_var: str, env_path: Path = DEFAULT_ENV_PATH) -> str:
    """Read a single key from a .env file if it exists (no external dependency)."""
    if not env_path.is_file():
        return ""
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == env_var:
                return value.strip().strip('"').strip("'")
    except OSError:
        return ""
    return ""


class GeminiServiceError(RuntimeError):
    """Raised when Gemini API fails and simulation fallback is disabled."""


if BaseModel is not None:

    class CitizenReportSchema(BaseModel):
        """Pydantic schema for structured citizen complaint extraction."""

        location: str = Field(
            description="Town location mentioned, or 'unknown' if unclear."
        )
        problem: str = Field(
            description=(
                "Short snake_case problem type such as 'overflowing_bin', "
                "'damaged_bin', 'illegal_dumping', or 'unknown'."
            )
        )
        urgency: str = Field(
            description="Urgency level: 'low', 'medium', or 'high'."
        )
        request_type: str = Field(
            description=(
                "Action category: 'collection', 'maintenance', "
                "'inspection', or 'inquiry'."
            )
        )

else:

    @dataclass
    class CitizenReportSchema:  # type: ignore[no-redef]
        """Lightweight fallback schema when Pydantic is not installed."""

        location: str
        problem: str
        urgency: str
        request_type: str

        def model_dump(self) -> dict[str, str]:
            """Return fields as a plain dictionary."""
            return {
                "location": self.location,
                "problem": self.problem,
                "urgency": self.urgency,
                "request_type": self.request_type,
            }


@dataclass
class GeminiConfig:
    """Configuration for the GeminiService."""

    model: str = "gemini-3.5-flash-lite"
    api_key_env_var: str = "GEMINI_API_KEY"
    timeout_seconds: float = 10.0
    fallback_to_simulation: bool = True

    @classmethod
    def from_json_file(cls, path: Path = DEFAULT_CONFIG_PATH) -> "GeminiConfig":
        """Load Gemini settings from a JSON configuration file."""
        with path.open("r", encoding="utf-8") as file:
            raw = json.load(file)

        section = raw.get("gemini", {})
        return cls(
            model=section.get("model", cls.model),
            api_key_env_var=section.get("api_key_env_var", cls.api_key_env_var),
            timeout_seconds=float(
                section.get("timeout_seconds", cls.timeout_seconds)
            ),
            fallback_to_simulation=bool(
                section.get("fallback_to_simulation", cls.fallback_to_simulation)
            ),
        )


class GeminiService:
    """Isolates all Gemini API calls and provides simulation fallback."""

    _KNOWN_LOCATIONS = (
        "Town Market",
        "Hospital",
        "School",
        "Residential Area",
        "Bus Station",
        "Waste Depot",
    )

    def __init__(
        self,
        config: GeminiConfig | None = None,
        simulation_mode: bool = False,
        client: Any = None,
    ) -> None:
        """Initialize the service without hardcoding any API key."""
        if config is not None:
            self.config = config
        elif DEFAULT_CONFIG_PATH.exists():
            self.config = GeminiConfig.from_json_file(DEFAULT_CONFIG_PATH)
        else:
            self.config = GeminiConfig()

        self.simulation_mode = simulation_mode
        self._api_key = (
            os.environ.get(self.config.api_key_env_var, "").strip()
            or _read_env_file_value(self.config.api_key_env_var)
        )
        self._client = client

    def extract_citizen_report(self, message: str) -> dict[str, Any]:
        """Extract structured complaint fields from a citizen's message."""
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Citizen message must be a non-empty string.")

        if self.simulation_mode or not self._can_use_api():
            reason = "simulation_mode=True" if self.simulation_mode else "no_api_key_or_sdk"
            logger.info(
                "Skipping live Gemini request (%s); using offline simulation for message=%r",
                reason,
                message,
            )
            result = self._build_response(
                extracted=self._simulate_extraction(message),
                source="simulation",
                error=None,
            )
            logger.info(
                "Extracted citizen report (source=%s): %s",
                result["source"],
                json.dumps(result["report"]),
            )
            return result

        try:
            extracted = self._call_gemini_api(message)
            result = self._build_response(
                extracted=extracted,
                source="gemini_api",
                error=None,
            )
            logger.info(
                "Extracted citizen report (source=%s): %s",
                result["source"],
                json.dumps(result["report"]),
            )
            return result
        except Exception as exc:
            logger.error("Gemini API call failed: %s", exc)
            if not self.config.fallback_to_simulation:
                raise GeminiServiceError(
                    f"Gemini API extraction failed: {exc}"
                ) from exc

            result = self._build_response(
                extracted=self._simulate_extraction(message),
                source="simulation_fallback",
                error=str(exc),
            )
            logger.info(
                "Extracted citizen report (source=%s): %s",
                result["source"],
                json.dumps(result["report"]),
            )
            return result

    def _can_use_api(self) -> bool:
        """Return True if a client is injected or SDK + API key are ready."""
        if self._client is not None:
            return True
        return bool(self._api_key and genai is not None and types is not None)

    def _get_client(self) -> Any:
        """Lazily create the official google-genai Client."""
        if self._client is not None:
            return self._client

        if genai is None or types is None:
            raise GeminiServiceError("google-genai SDK is not installed.")
        if not self._api_key:
            raise GeminiServiceError(
                f"Environment variable '{self.config.api_key_env_var}' is not set."
            )

        timeout_ms = max(1, int(self.config.timeout_seconds * 1000))
        self._client = genai.Client(
            api_key=self._api_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        return self._client

    def _call_gemini_api(self, message: str) -> dict[str, str]:
        """Call Gemini with structured JSON output using CitizenReportSchema."""
        client = self._get_client()
        prompt = (
            "Extract waste management complaint details from this citizen "
            "message. Return only JSON matching the schema.\n\n"
            f"Message: {message}"
        )

        config_kwargs: dict[str, Any] = {
            "response_mime_type": "application/json",
            "response_schema": CitizenReportSchema,
            "temperature": 0.0,
        }
        gen_config = (
            types.GenerateContentConfig(**config_kwargs)
            if types is not None
            else config_kwargs
        )

        logger.info(
            "Sending request to Gemini (model=%s, message=%r)",
            self.config.model,
            message,
        )
        start_time = time.perf_counter()
        response = client.models.generate_content(
            model=self.config.model,
            contents=prompt,
            config=gen_config,
        )
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0

        raw_text = getattr(response, "text", None)
        parsed = getattr(response, "parsed", None)
        logger.info(
            "Received response from Gemini in %.1f ms (raw_text=%r, has_parsed=%s)",
            elapsed_ms,
            raw_text,
            parsed is not None,
        )

        if parsed is not None:
            if hasattr(parsed, "model_dump"):
                return parsed.model_dump()
            if isinstance(parsed, dict):
                return parsed

        text = raw_text or ""
        if not text:
            raise GeminiServiceError("Gemini API returned an empty response.")

        data = json.loads(text)
        schema = CitizenReportSchema(**data)
        return (
            schema.model_dump()
            if hasattr(schema, "model_dump")
            else dict(data)
        )

    def _simulate_extraction(self, message: str) -> dict[str, str]:
        """Rule-based fallback extractor for offline simulation mode."""
        lower = message.lower()

        location = "unknown"
        for known in self._KNOWN_LOCATIONS:
            if known.lower() in lower:
                location = known
                break

        if any(word in lower for word in ("overflow", "full", "spilling")):
            problem = "overflowing_bin"
        elif any(word in lower for word in ("broken", "damaged", "cracked")):
            problem = "damaged_bin"
        elif any(word in lower for word in ("dump", "litter", "street")):
            problem = "illegal_dumping"
        else:
            problem = "unknown"

        if any(
            word in lower
            for word in ("urgent", "urgently", "immediately", "asap", "emergency")
        ):
            urgency = "high"
        elif any(word in lower for word in ("soon", "overflow", "full")):
            urgency = "medium"
        else:
            urgency = "low"

        if problem in ("overflowing_bin", "illegal_dumping") or "collect" in lower:
            request_type = "collection"
        elif problem == "damaged_bin":
            request_type = "maintenance"
        elif problem == "unknown":
            request_type = "inquiry"
        else:
            request_type = "inspection"

        return CitizenReportSchema(
            location=location,
            problem=problem,
            urgency=urgency,
            request_type=request_type,
        ).model_dump()

    @staticmethod
    def _build_response(
        extracted: dict[str, str],
        source: str,
        error: str | None,
    ) -> dict[str, Any]:
        """Build a standardized service response with metadata."""
        return {
            "report": {
                "location": str(extracted.get("location", "unknown")),
                "problem": str(extracted.get("problem", "unknown")),
                "urgency": str(extracted.get("urgency", "low")),
                "request_type": str(extracted.get("request_type", "inquiry")),
            },
            "source": source,
            "error": error,
        }
