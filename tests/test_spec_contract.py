"""Drift guard: assert the hand-written contracts still match the vendored spec.

The Python SDK does not codegen from the OpenAPI (the spec inlines its schemas,
which yields unusable model names), so this guards the parts that matter: the
closed error-code set, the core validate-response fields, that our public
option lists are a real subset of what the API accepts, and that the validate
and parse lists give a reason for each value they leave out.
"""

import json
from pathlib import Path
from typing import get_type_hints

import pytest
from _spec import SPEC, validate_data_props

from beliq.constants import (
    API_ERROR_CODES,
    DATABASE_UNAVAILABLE_CODE,
    LIVE_CONVERT_TARGET_FORMATS,
    LIVE_GENERATE_PRESETS,
    LIVE_PARSE_FORMATS,
    LIVE_PROFILES_BY_STANDARD,
    LIVE_VALIDATE_FORMATS,
    PARSE_FORMATS_LEFT_OUT,
    QUOTA_EXHAUSTED_CODES,
    VALIDATE_FORMATS_LEFT_OUT,
)
from beliq.types import (
    AccountInfo,
    DocumentAllowanceCharge,
    LineAllowanceCharge,
    ParseResult,
    PdfInput,
    ValidationHint,
    ValidationHintCandidate,
    ValidationIssue,
    ValidationResult,
)


def _enum_values(schema: dict) -> set[str]:
    # The spec models closed string sets as anyOf of single-value enums.
    return {item["enum"][0] for item in schema["anyOf"]}


def _generate_body_props() -> dict:
    return SPEC["paths"]["/v1/generate"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]


def _generate_invoice_schema() -> dict:
    return _generate_body_props()["invoice"]


def _parse_data_schema() -> dict:
    return SPEC["paths"]["/v1/parse"]["post"]["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"
    ]["data"]


def _parse_invoice_schema() -> dict:
    return _parse_data_schema()["properties"]["invoice"]


def _allowance_and_charge_items(level: dict) -> dict:
    """The item schema behind ``allowances`` and ``charges`` on one level."""
    return {key: level["properties"][key]["items"] for key in ("allowances", "charges")}


def _line_schema(invoice: dict) -> dict:
    return invoice["properties"]["lines"]["items"]


# The spec types these two as JSON numbers and strings; mypy accepts an int
# where a float is declared, so `float` is the honest annotation for `number`.
_JSON_TO_PYTHON = {"number": float, "string": str}


def test_error_codes_match_spec():
    code = SPEC["paths"]["/v1/validate"]["post"]["responses"]["400"]["content"]["application/json"]["schema"][
        "properties"
    ]["error"]["properties"]["code"]
    assert _enum_values(code) == set(API_ERROR_CODES)


def test_the_codes_the_retry_policy_names_are_api_error_codes():
    # The client decides retries by these literals; a code renamed in the spec
    # would otherwise leave them matching nothing, with no test failing.
    assert {DATABASE_UNAVAILABLE_CODE, *QUOTA_EXHAUSTED_CODES} <= set(API_ERROR_CODES)


def test_validate_data_has_core_fields():
    data = SPEC["paths"]["/v1/validate"]["post"]["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"
    ]["data"]["properties"]
    for field in ("valid", "format", "errors", "warnings", "profileDetected", "schematronVersion"):
        assert field in data


def test_parse_data_has_core_fields():
    data = SPEC["paths"]["/v1/parse"]["post"]["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"
    ]["data"]["properties"]
    for field in (
        "format",
        "profileDetected",
        "profileUrn",
        "businessProcessId",
        "franceCtcDetected",
        "invoice",
        "warnings",
    ):
        assert field in data


@pytest.mark.parametrize(
    ("path", "offered", "left_out"),
    [
        ("/v1/validate", LIVE_VALIDATE_FORMATS, VALIDATE_FORMATS_LEFT_OUT),
        ("/v1/parse", LIVE_PARSE_FORMATS, PARSE_FORMATS_LEFT_OUT),
    ],
)
def test_each_format_enum_value_is_offered_or_left_out_with_a_reason_once(path, offered, left_out):
    param = next(p for p in SPEC["paths"][path]["post"]["parameters"] if p["name"] == "format")
    spec_values = [item["enum"][0] for item in param["schema"]["anyOf"]]
    assert sorted([*offered, *left_out]) == sorted(spec_values)
    for value, reason in left_out.items():
        assert reason.strip(), value


def test_live_convert_targets_are_subset_of_spec():
    param = next(
        p for p in SPEC["paths"]["/v1/convert"]["post"]["parameters"] if p["name"] == "targetFormat"
    )
    assert set(LIVE_CONVERT_TARGET_FORMATS) <= _enum_values(param["schema"])


def test_validate_data_has_ruleset_seal_fields():
    data = SPEC["paths"]["/v1/validate"]["post"]["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"
    ]["data"]["properties"]
    assert "rulesetSha256" in data
    artifact = data["rulesetArtifacts"]["items"]["properties"]
    assert set(artifact) >= {"key", "version", "fileSha256"}


def test_generate_json_response_has_seal_fields():
    data = SPEC["paths"]["/v1/generate"]["post"]["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"
    ]["data"]["properties"]
    for field in ("output", "sha256", "validationResult", "contentType"):
        assert field in data


def test_generate_presets_are_subset_of_spec():
    props = _generate_body_props()
    standards = _enum_values(props["standard"])
    profiles = _enum_values(props["profile"])
    outputs = _enum_values(props["output"])
    for preset in LIVE_GENERATE_PRESETS:
        assert preset.standard in standards
        assert preset.output in outputs
        if preset.profile is not None:
            assert preset.profile in profiles
        if preset.facturx_profile is not None:
            assert preset.facturx_profile in _enum_values(props["facturxProfile"])



def test_profile_table_offers_only_profiles_the_spec_declares():
    # The spec enum is flat (it carries no per-standard rule), so this catches a
    # typo or a retired profile; the pairing itself is checked against the
    # engine's table by scripts/check_profile_drift.py.
    declared = _enum_values(_generate_body_props()["profile"])
    for standard, profiles in LIVE_PROFILES_BY_STANDARD.items():
        for profile in profiles:
            assert profile in declared, f"{standard} -> {profile}"

def test_account_info_declares_every_field_me_returns():
    """`AccountInfo` is hand-written, so nothing made it follow the API.

    It had fallen three fields behind (`livemode`, `org.rulesetChannel`,
    `quota.resetsAt`) with a green suite, because `extra="allow"` keeps an
    undeclared field on the object while hiding it from every type checker,
    every IDE and every reader of the class. A user cannot reach what the model
    does not name.

    Membership, not equality: the model may legitimately declare a field the
    spec does not require. Top-level keys of `data` only, matching the line the
    Node SDK's gate and the API documentation's one draw.
    """
    required = SPEC["paths"]["/v1/me"]["get"]["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"
    ]["data"]["required"]
    assert required, "the spec no longer marks any /v1/me field required"

    declared = {field.alias or name for name, field in AccountInfo.model_fields.items()}
    assert set(required) - declared == set()


def _wire_names(model: type, *, required_only: bool = False) -> set[str]:
    return {
        field.alias or name
        for name, field in model.model_fields.items()
        if field.is_required() or not required_only
    }


def test_validation_result_declares_the_fields_about_the_depth_of_the_check():
    """`ValidationResult` is hand-written, so nothing made it follow the API.

    Same defect as `test_account_info_declares_every_field_me_returns`: with
    `extra="allow"` an undeclared field stays on the object under its wire
    name, where no type checker, IDE or reader of the class finds it. These
    seven say what a verdict rests on and what it is about.

    Both directions for these names: the model declares each, and the spec
    still returns each. It holds these seven only: a field the spec gains
    later, or one of those the model does not declare today, passes it.
    """
    names = {
        "sha256",
        "driftCheckedAt",
        "verificationTier",
        "verificationBadge",
        "verificationBadgeLabel",
        "franceCtcBlockingRuleIds",
        "pdfInput",
    }
    assert names - set(validate_data_props()) == set()
    assert names - _wire_names(ValidationResult) == set()


def test_validation_result_declares_every_ruleset_field_the_spec_returns():
    """The fields that say which ruleset a verdict ran and what the catalog says of it.

    The per-format version fields stay extras, so this holds the `ruleset*`
    names only: a ruleset field the spec gains fails here until the model
    declares it.
    """
    names = {name for name in validate_data_props() if name.startswith("ruleset")}
    assert "rulesetSupersededOn" in names
    assert names - _wire_names(ValidationResult) == set()


def test_every_validation_result_field_is_one_the_spec_returns():
    assert _wire_names(ValidationResult) - set(validate_data_props()) == set()


def test_pdf_input_declares_every_field_the_spec_returns():
    item = validate_data_props()["pdfInput"]
    assert _wire_names(PdfInput) == set(item["properties"])
    assert _wire_names(PdfInput, required_only=True) == set(item["required"])


def test_parse_result_declares_every_field_the_spec_returns():
    # ParseResult is hand-written; pdfInput reached the spec in 0.31.0 and no
    # field of this model until 0.7.5.
    assert _wire_names(ParseResult) == set(_parse_data_schema()["properties"])
    item = _parse_data_schema()["properties"]["pdfInput"]
    assert _wire_names(PdfInput) == set(item["properties"])
    assert _wire_names(PdfInput, required_only=True) == set(item["required"])


@pytest.mark.parametrize("key", ["errors", "warnings"])
def test_validation_issue_and_its_hint_declare_every_field_the_spec_returns(key):
    item = validate_data_props()[key]["items"]
    assert _wire_names(ValidationIssue) == set(item["properties"])
    assert _wire_names(ValidationIssue, required_only=True) == set(item["required"])

    hint = item["properties"]["hint"]
    assert _wire_names(ValidationHint) == set(hint["properties"])
    assert _wire_names(ValidationHint, required_only=True) == set(hint["required"])

    candidate = hint["properties"]["candidates"]["items"]
    assert _wire_names(ValidationHintCandidate) == set(candidate["properties"])
    assert _wire_names(ValidationHintCandidate, required_only=True) == set(candidate["required"])


def _assert_model_matches(model: type, item: dict, label: str) -> None:
    declared = get_type_hints(model)
    assert set(declared) == set(item["properties"]), label
    assert model.__required_keys__ == frozenset(item["required"]), label
    for field, schema in item["properties"].items():
        assert declared[field] is _JSON_TO_PYTHON[schema["type"]], f"{label}.{field}"


def test_allowance_and_charge_models_declare_every_field_the_spec_accepts():
    """The two models are hand-written, so nothing made them follow the API.

    Same defect as `test_account_info_declares_every_field_me_returns`: an
    undeclared field is invisible to mypy, to every IDE and to anyone reading
    the class, so a user cannot reach it. `Invoice` is a bare `dict[str, Any]`,
    which is why these two shapes are declared on their own rather than as
    fields of an invoice model.

    Equality, not membership, and in both directions. The spec sets
    `additionalProperties: false` on both item schemas, so a field this SDK
    declares but the API does not accept is a 400 waiting for the first caller
    who believes the annotation. That is the opposite risk from `/v1/me`, where
    a surplus declaration is harmless.
    """
    invoice = _generate_invoice_schema()
    for key, item in _allowance_and_charge_items(invoice).items():
        _assert_model_matches(DocumentAllowanceCharge, item, f"invoice.{key}")
    for key, item in _allowance_and_charge_items(_line_schema(invoice)).items():
        _assert_model_matches(LineAllowanceCharge, item, f"invoice.lines[].{key}")


def test_line_allowances_carry_no_vat_of_their_own():
    """Why there are two models and not one shared shape.

    A document-level entry states its own VAT and a line-level one inherits the
    line's. Collapsing them would put `vatRate` and `vatCategoryCode` within
    reach on a line, where `additionalProperties: false` means the API rejects
    the request rather than ignoring the key.
    """
    invoice = _generate_invoice_schema()
    document = _allowance_and_charge_items(invoice)["allowances"]["properties"]
    line = _allowance_and_charge_items(_line_schema(invoice))["allowances"]["properties"]
    assert {"vatRate", "vatCategoryCode"} <= set(document)
    assert {"vatRate", "vatCategoryCode"}.isdisjoint(line)


def test_parsed_invoice_lists_no_allowances_or_charges():
    """`parse()` does not hand back what `generate()` takes.

    The parsed invoice is a shape of its own and lists no `allowances` and no
    `charges`, on the document or on a line. So DocumentAllowanceCharge and
    LineAllowanceCharge annotate what a caller sends to `generate()` and nothing
    `parse()` returns.
    """
    received = _parse_invoice_schema()
    assert {"allowances", "charges"}.isdisjoint(received["properties"])
    assert {"allowances", "charges"}.isdisjoint(_line_schema(received)["properties"])


def _required_paths(schema: dict, prefix: str = "") -> list[str]:
    """Every key the schema requires, at every depth, as a path from its root.

    Follows `properties`, `items` and the arms of `anyOf`, `oneOf` and `allOf`.
    A `$ref` is not followed, so it fails instead of reading as "requires
    nothing".
    """
    assert "$ref" not in schema, f"{prefix}$ref: _required_paths does not follow a reference"
    paths = [prefix + key for key in schema.get("required", [])]
    for arm in (*schema.get("anyOf", []), *schema.get("oneOf", []), *schema.get("allOf", [])):
        paths += _required_paths(arm, prefix)
    if "items" in schema:
        paths += _required_paths(schema["items"], prefix.removesuffix(".") + "[].")
    for key, child in schema.get("properties", {}).items():
        paths += _required_paths(child, f"{prefix}{key}.")
    return paths


def _departures(value: object, schema: dict, path: str) -> list[str]:
    """Where a value's keys depart from its schema: one it does not declare, or a required one left out."""
    if isinstance(value, list):
        return [d for i, item in enumerate(value) for d in _departures(item, schema.get("items", {}), f"{path}[{i}]")]
    if not isinstance(value, dict):
        return []
    declared = schema.get("properties", {})
    found = [f"{path}.{key} is not declared" for key in value if key not in declared]
    found += [f"{path}.{key} is missing" for key in schema.get("required", []) if key not in value]
    for key, item in value.items():
        if key in declared:
            found += _departures(item, declared[key], f"{path}.{key}")
    return found


def test_parsed_invoice_requires_only_lines():
    """A caller may read `invoice["lines"]` unguarded and no other key of a parsed invoice.

    The comment on `ParseResult.invoice` says so, and this holds it to the spec:
    `locationId.id` is required only inside a `delivery.locationId` that is
    itself optional.
    """
    assert sorted(_required_paths(_parse_invoice_schema())) == ["delivery.locationId.id", "lines"]


def test_parse_fixture_with_fields_left_out_has_the_keys_the_spec_declares():
    """`parse-fields-left-out.json` is what the parse test with absent fields reads.

    A mock returns whatever the fixture says, so its keys are compared with the
    spec here, at every depth: none that `/v1/parse` does not declare, and none
    missing that it requires. Its values are not compared.
    """
    fixture_data = json.loads((Path(__file__).parent / "fixtures" / "parse-fields-left-out.json").read_text())["data"]
    assert _departures(fixture_data, _parse_data_schema(), "data") == []
