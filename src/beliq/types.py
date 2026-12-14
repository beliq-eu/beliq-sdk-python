"""Public result types.

JSON responses are lenient Pydantic models (extra fields, like the per-country
authority versions, are preserved via ``extra='allow'`` so a new field never
breaks parsing). Binary responses (generate/convert) are dataclasses carrying
the document bytes plus the response-header metadata the spec does not model.

The invoice a caller builds for generate() stays a plain mapping, so the pieces
of it with a closed shape are TypedDicts a caller can annotate with.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypedDict

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

# An EN 16931 invoice for generate(): a plain mapping matching the documented
# shape (see the OpenAPI spec / README). The API validates it server-side.
# Its ``allowances`` and ``charges`` entries take DocumentAllowanceCharge, and
# the same two keys on each entry of ``lines`` take LineAllowanceCharge.
Invoice = dict[str, Any]


class _DocumentAllowanceChargeRequired(TypedDict):
    amount: float
    vatCategoryCode: str


class DocumentAllowanceCharge(_DocumentAllowanceChargeRequired, total=False):
    """One entry of an invoice's document-level ``allowances`` or ``charges``.

    Both keys carry the same shape; a charge adds to the total and an allowance
    subtracts. Either ``percentage`` with ``baseAmount`` or a bare ``amount``
    is a valid EN 16931 entry, so only ``amount`` and ``vatCategoryCode`` are
    required here.

    Not interchangeable with LineAllowanceCharge: a document-level entry states
    its own VAT, a line-level one inherits the line's, and the API rejects an
    unknown key rather than ignoring it.
    """

    baseAmount: float
    percentage: float
    reason: str
    reasonCode: str
    vatRate: float


class _LineAllowanceChargeRequired(TypedDict):
    amount: float


class LineAllowanceCharge(_LineAllowanceChargeRequired, total=False):
    """One entry of an invoice line's ``allowances`` or ``charges``.

    The line's own ``vatRate`` and ``vatCategoryCode`` apply, so unlike
    DocumentAllowanceCharge this shape carries no VAT fields of its own.
    """

    baseAmount: float
    percentage: float
    reason: str
    reasonCode: str


class _Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")


class Org(_Model):
    id: str
    name: str
    #: Default ruleset channel for ``/v1/validate`` when no ``Beliq-Ruleset``
    #: header is sent.
    ruleset_channel: str | None = None


class Plan(_Model):
    #: ``None`` when the organization references no plan record, which is every
    #: organization on the free tier.
    id: int | None = None
    #: The API stopped sending ``None`` here (a plan-less organization reads back
    #: under the free tier's name), but this stays optional: a published client
    #: has to parse whatever version of the API it is pointed at, and an older
    #: deployment still answers ``null``.
    name: str | None = None


class Quota(_Model):
    limit: int
    used: int
    remaining: int
    #: ISO 8601 UTC. End of the window ``limit`` and ``used`` were counted over:
    #: on a live key a month anchored on the organization's billing day, on a
    #: test key the turn of the UTC month.
    resets_at: str | None = None


class Deliveries(_Model):
    """The organization's monthly live-delivery limit and its count in the window."""

    limit: int
    used: int
    remaining: int
    #: ISO 8601 UTC. The end of the window, the same one ``Quota.resets_at`` names.
    resets_at: str


class AccountInfo(_Model):
    key_id: str | None = None
    key_prefix: str | None = None
    #: ``False`` for a ``blq_test_`` key. Selects which allowance ``quota``
    #: describes: the plan quota on a live key, the flat sandbox allowance on a
    #: test key. ``key_prefix`` cannot stand in for it, being ``None`` on the
    #: dashboard-assertion path. Optional for the same reason as ``Plan.name``.
    livemode: bool | None = None
    org: Org
    plan: Plan
    rate_limit_per_minute: int
    quota: Quota
    #: ``None`` on a test key, whose sends count no deliveries.
    deliveries: Deliveries | None = None


class ValidationHintCandidate(_Model):
    code: str
    #: The code's name in the published code list, e.g. ``square metre`` for ``MTK``.
    name: str


class ValidationHint(_Model):
    """Codes beliq suggests for a rejected value it recognises.

    Set on a BR-CL-23 finding whose unit code is a German short form such as
    ``m2``. The mapping is beliq's reading of trade usage, not an official one,
    and beliq never changes the invoice: pick a code and send it.
    """

    #: The value the rule rejected, as it stands in the document.
    value: str
    #: Every candidate is on the rule's code list.
    candidates: list[ValidationHintCandidate]
    #: English text for a person: the value, and the suggested codes with their names.
    text: str


class ValidationIssue(_Model):
    rule_id: str
    severity: str
    location: str | None = None
    message: str
    hint: ValidationHint | None = None


class RulesetArtifact(_Model):
    """One row of the ruleset fingerprint behind a validation result."""

    key: str
    version: str
    file_sha256: str


class LostElement(_Model):
    """One loss a conversion recorded: https://docs.beliq.eu/api-reference/convert/#lostelement-schema"""

    path: str
    value: str | None
    reason: str
    severity: str
    acceptable_loss: bool


class LostElementsTruncated(_Model):
    """The one entry ``lost_elements`` holds in place of the list when the list would
    pass the API's 6 KB header cap. ``lost_elements_count`` stays the exact count."""

    truncated: bool
    reason: str | None = None


class PdfInput(_Model):
    """Which embedded file of a PDF a validation or parse result is about.

    The API sets it only when the document sent to ``validate`` or ``parse`` was
    a PDF. The answer is about the embedded XML: nothing checked the PDF around it.
    """

    #: Always ``False``. Not the PDF/A conformance, not the XMP metadata and
    #: not how the invoice file is attached.
    container_checked: bool
    #: Name of the embedded file whose XML was read, as the PDF states it. The
    #: API leaves it out for a name longer than 255 UTF-16 code units, or one
    #: that holds U+0000 or half of a surrogate pair.
    attachment_name: str | None = None
    #: How that file was picked. The vendored ``openapi.json`` lists the values
    #: under ``pdfInput.attachmentFoundBy``; the set is open here, as on
    #: ``ParseWarning.code``.
    attachment_found_by: str
    #: How many embedded files that step accepts, the one that was read
    #: included. Above 1, the PDF holds another file that could be taken for
    #: the invoice, and nothing compared the two.
    attachment_candidates: int


class ValidationResult(_Model):
    valid: bool
    format: str
    #: Lowercase-hex SHA-256 of the exact request body, on a ``validate``
    #: result only. The ``validation_result`` of a sealed ``generate`` does not
    #: carry it: the hash of the returned document is ``GenerateResult.sha256``.
    sha256: str | None = None
    profile_detected: str | None = None
    schematron_version: str | None = None
    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[ValidationIssue] = Field(default_factory=list)
    # The combined ruleset fingerprint the document was checked against, and the
    # per-artifact rows behind it (the "check it yourself" seal).
    ruleset_sha256: str | None = None
    ruleset_artifacts: list[RulesetArtifact] | None = None
    #: ISO 8601 UTC instant of the last drift check that confirmed the pinned
    #: artifacts behind ``ruleset_sha256`` against their sources. The API leaves
    #: it out when that cannot be confirmed.
    drift_checked_at: str | None = None
    #: How the rules that judged the document are backed. The API leaves it
    #: out, and does not guess, unless every rule set that judged the document
    #: has a tier on record. The vendored ``openapi.json`` lists the values;
    #: the set is open here, as on ``ParseWarning.code``.
    verification_tier: str | None = None
    #: The badge for ``verification_tier``, as an id. Set only beside
    #: ``verification_tier``. Compare this field in code. The vendored
    #: ``openapi.json`` lists the ids, and ``GET /v1/rulesets`` gives the badge
    #: of each format.
    verification_badge: str | None = None
    #: The English label of ``verification_badge``. Display text: print it as it
    #: is, and compare ``verification_badge``, not this string. Set only beside
    #: ``verification_badge``, so a result with no badge has no label either.
    verification_badge_label: str | None = None
    #: The BR-FR-CTC Flux 2 rule ids the document trips, at any severity. A
    #: separate answer from ``valid``. Left out, and never an empty list, when
    #: no such rule fired and when that rule pack did not run.
    france_ctc_blocking_rule_ids: list[str] | None = None
    pdf_input: PdfInput | None = None
    #: The ruleset channel the request ran under, ``latest`` or ``previous``.
    #: Left out on the default path, where neither the ``ruleset`` option nor
    #: the organisation's default chose a ruleset. Under exact pins it reads
    #: ``latest``, whatever version a pin ran: ``ruleset_artifacts`` says
    #: what ran.
    ruleset_channel: str | None = None
    #: True when ``previous`` was asked for and the format had nothing for the
    #: channel to reach, so the latest rules ran. Set only beside
    #: ``ruleset_channel``.
    ruleset_fell_back: bool | None = None
    #: ISO date the retained ruleset that served this request stops being
    #: served; the earliest when several ran. Set only when a retained ruleset
    #: ran.
    ruleset_sunsets_on: str | None = None
    #: ISO date the authority made the successor of a ruleset this request
    #: selected mandatory, when that date is on or before the day of the
    #: verdict; the earliest when several were. Each such ruleset also adds a
    #: ``RULESET_SUPERSEDED`` warning naming it, its version, the successor and
    #: the date. ``valid`` is still the verdict of the version that ran.
    ruleset_superseded_on: str | None = None


class ParseElementCount(_Model):
    """One document element a warning is about, and how often it occurs."""

    path: str
    count: int


class ParseWarning(_Model):
    """One thing the document carries that the parsed ``invoice`` does not.

    ``PARSE_NOT_RETURNED`` names an element the parser left behind,
    ``PARSE_VALUE_NOT_FOUND`` a field it could not read a value for. The code
    set is open here on purpose: a published client has to keep parsing an
    answer from a newer API than it was built against.
    """

    code: str
    message: str
    #: The ``invoice`` field the warning is about, when it is about one, as a
    #: path from ``invoice``: ``totalGrossAmount``, ``delivery.date``. A field
    #: of an invoice line is written ``lines[].unitPrice``, with no index.
    field: str | None = None
    #: EN 16931 business term or group ids, such as ``BT-110`` or ``BG-20``.
    terms: list[str] | None = None
    #: The elements of the document the warning is about. ``PARSE_NOT_RETURNED``:
    #: those the response does not return. ``PARSE_VALUE_NOT_FOUND``: those whose
    #: text was not read as a value.
    elements: list[ParseElementCount] | None = None


class ParseResult(_Model):
    format: str
    profile_detected: str | None = None
    #: BT-24 as the document carries it.
    profile_urn: str | None = None
    #: BT-23 as the document carries it. Not the ``businessProcessId`` of a
    #: generate() invoice, an input whose values the vendored ``openapi.json``
    #: lists under ``invoice.businessProcessId``.
    business_process_id: str | None = None
    #: True when BT-23 is one of the French cadre de facturation codes, or BT-24
    #: is the EXTENDED-CTC-FR URN. ``None`` otherwise.
    france_ctc_detected: bool | None = None
    #: The API always sends ``lines`` and no other key. Each of the rest is left
    #: out when the answer holds no value for it, so test for a key or use
    #: ``.get()`` before reading it. https://docs.beliq.eu/api-reference/parse/
    #: says what an absent field means.
    invoice: dict[str, Any] = Field(default_factory=dict)
    #: Empty when no warning applies. Reading every element does not make it
    #: empty: an element that was read can still draw a
    #: ``PARSE_VALUE_NOT_FOUND``. The parsed ``invoice`` is a subset of the
    #: document, and ``PARSE_NOT_RETURNED`` warnings say what the document holds
    #: beyond it.
    warnings: list[ParseWarning] = Field(default_factory=list)
    #: Present only when the document sent was a PDF: which embedded file was read.
    pdf_input: PdfInput | None = None


@dataclass
class GenerateMeta:
    schematron_version: str | None = None
    pdf_kind: str | None = None
    output_envelope: str | None = None
    # Combined ruleset fingerprint the document was checked against, and its rows.
    ruleset_sha256: str | None = None
    ruleset_artifacts: list[RulesetArtifact] | None = None
    # True for a live key, False for a blq_test_ sandbox key.
    livemode: bool | None = None


@dataclass
class GenerateResult:
    content_type: str
    content: bytes
    meta: GenerateMeta
    xml: str | None = None
    # SHA-256 of the returned bytes; present only when seal was requested.
    sha256: str | None = None
    # Validation verdict for the document; present only when seal was requested.
    validation_result: ValidationResult | None = None


@dataclass
class ConvertMeta:
    source_format: str | None = None
    target_format: str | None = None
    profile_detected: str | None = None
    lost_elements_count: int | None = None
    lost_elements: list[LostElement | LostElementsTruncated] | None = None
    conversion_tools: str | None = None
    # True for a live key, False for a blq_test_ sandbox key.
    livemode: bool | None = None


@dataclass
class ConvertResult:
    content_type: str
    content: bytes
    meta: ConvertMeta
