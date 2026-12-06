"""Official beliq SDK for Python.

beliq is the platform for European e-invoicing: one API to generate, validate,
parse, convert and deliver (in development) e-invoices. Each format is checked
against the highest standard that exists for it, and its verdicts say which:
rule pack, version and check depth. Delivery through beliq is in development;
until it is available, transmission (Peppol, plateforme agréée, SDI) and
tax-authority reporting stay with your access point. Archiving stays with you,
and beliq does not operate KSeF submission.
"""

from __future__ import annotations

from .client import AsyncBeliq, Beliq
from .constants import (
    API_ERROR_CODES,
    DEFAULT_BASE_URL,
    LIVE_CONVERT_SOURCE_FORMATS,
    LIVE_CONVERT_TARGET_FORMATS,
    LIVE_GENERATE_PRESETS,
    LIVE_GENERATE_STANDARDS,
    LIVE_PARSE_FORMATS,
    LIVE_PROFILES,
    LIVE_PROFILES_BY_STANDARD,
    LIVE_VALIDATE_FORMATS,
    GeneratePreset,
    is_profile_allowed_for_standard,
    profiles_for_standard,
)
from .errors import BeliqApiError
from .types import (
    AccountInfo,
    ConvertMeta,
    ConvertResult,
    Deliveries,
    DocumentAllowanceCharge,
    GenerateMeta,
    GenerateResult,
    Invoice,
    LineAllowanceCharge,
    LostElement,
    LostElementsTruncated,
    Org,
    ParseElementCount,
    ParseResult,
    ParseWarning,
    PdfInput,
    Plan,
    Quota,
    RulesetArtifact,
    ValidationHint,
    ValidationHintCandidate,
    ValidationIssue,
    ValidationResult,
)

__version__ = "0.7.4"

__all__ = [
    "AsyncBeliq",
    "Beliq",
    "BeliqApiError",
    "AccountInfo",
    "ConvertMeta",
    "ConvertResult",
    "Deliveries",
    "DocumentAllowanceCharge",
    "GenerateMeta",
    "GeneratePreset",
    "GenerateResult",
    "Invoice",
    "LineAllowanceCharge",
    "LostElement",
    "LostElementsTruncated",
    "Org",
    "ParseElementCount",
    "ParseResult",
    "ParseWarning",
    "PdfInput",
    "Plan",
    "Quota",
    "RulesetArtifact",
    "ValidationHint",
    "ValidationHintCandidate",
    "ValidationIssue",
    "ValidationResult",
    "API_ERROR_CODES",
    "DEFAULT_BASE_URL",
    "LIVE_CONVERT_SOURCE_FORMATS",
    "LIVE_CONVERT_TARGET_FORMATS",
    "LIVE_GENERATE_PRESETS",
    "LIVE_GENERATE_STANDARDS",
    "LIVE_PARSE_FORMATS",
    "LIVE_PROFILES",
    "LIVE_PROFILES_BY_STANDARD",
    "LIVE_VALIDATE_FORMATS",
    "is_profile_allowed_for_standard",
    "profiles_for_standard",
]
