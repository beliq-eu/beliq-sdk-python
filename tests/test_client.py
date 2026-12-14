import asyncio
import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from _spec import validate_data_props

from beliq import AsyncBeliq, Beliq, BeliqApiError, LostElement, LostElementsTruncated

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


def minimal_invoice() -> dict[str, Any]:
    return {
        "number": "IT-2026-001",
        "issueDate": "2026-01-15",
        "currencyCode": "EUR",
        "seller": {"name": "Seller GmbH", "address": {"city": "Berlin", "postalCode": "10115", "countryCode": "DE"}},
        "buyer": {"name": "Buyer GmbH", "address": {"city": "Munich", "postalCode": "80331", "countryCode": "DE"}},
        "lines": [
            {
                "description": "Consulting",
                "quantity": 10,
                "unitCode": "HUR",
                "unitPrice": 100,
                "lineTotal": 1000,
                "vatRate": 19,
                "vatCategoryCode": "S",
            }
        ],
        "totalNetAmount": 1000,
        "totalTaxAmount": 190,
        "totalGrossAmount": 1190,
    }


def test_requires_api_key():
    with pytest.raises(ValueError):
        Beliq("")


@respx.mock
def test_me_request_and_parse():
    route = respx.get("https://api.beliq.eu/v1/me").mock(return_value=httpx.Response(200, text=fixture("me.json")))
    with Beliq("blq_test") as beliq:
        acct = beliq.me()
    req = route.calls.last.request
    assert req.method == "GET"
    assert req.headers["x-api-key"] == "blq_test"
    assert "authorization" not in req.headers
    assert acct.org.name == "Acme GmbH"
    assert acct.quota.remaining == 9863
    # Which allowance `quota` describes. A caller holding only the parsed body
    # has no other way to tell: the x-beliq-livemode header is not in it, and
    # key_prefix is None on the dashboard-assertion path.
    assert acct.livemode is True
    assert acct.quota.resets_at == "2026-09-14T09:00:00.000Z"
    assert acct.org.ruleset_channel == "latest"
    assert acct.deliveries is not None
    assert acct.deliveries.remaining == 988
    assert acct.deliveries.resets_at == "2026-09-14T09:00:00.000Z"


@respx.mock
def test_me_parses_null_deliveries_on_a_test_key():
    body = json.loads(fixture("me.json"))
    body["data"].update(livemode=False, keyPrefix="blq_test_ab", deliveries=None)
    respx.get("https://api.beliq.eu/v1/me").mock(return_value=httpx.Response(200, json=body))
    with Beliq("blq_test") as beliq:
        acct = beliq.me()
    assert acct.deliveries is None


@respx.mock
def test_custom_base_url_strips_slash():
    route = respx.get("https://staging.beliq.eu/v1/me").mock(return_value=httpx.Response(200, text=fixture("me.json")))
    with Beliq("blq_test", base_url="https://staging.beliq.eu/") as beliq:
        beliq.me()
    assert str(route.calls.last.request.url) == "https://staging.beliq.eu/v1/me"


def _first_enum_value(schema: dict[str, Any]) -> str:
    return schema["anyOf"][0]["enum"][0]


@respx.mock
def test_validate_types_the_fields_about_the_depth_of_the_check():
    # The ids come from the vendored spec, so this test holds no typed copy of
    # them. The tier and the badge are the first value of two separate lists:
    # this test does not establish that the API sends the two together. The
    # label and the rule id are made up. The SDK hands all of them on and
    # reads none.
    props = validate_data_props()
    tier = _first_enum_value(props["verificationTier"])
    badge = _first_enum_value(props["verificationBadge"])
    found_by = _first_enum_value(props["pdfInput"]["properties"]["attachmentFoundBy"])
    data = {
        "valid": True,
        "format": "cii",
        "errors": [],
        "warnings": [],
        "sha256": "ab" * 32,
        "driftCheckedAt": "2026-01-01T00:00:00.000Z",
        "verificationTier": tier,
        "verificationBadge": badge,
        "verificationBadgeLabel": "the label as the API sent it",
        "franceCtcBlockingRuleIds": ["MADE-UP-RULE-ID"],
        "pdfInput": {
            "containerChecked": False,
            "attachmentName": "invoice.xml",
            "attachmentFoundBy": found_by,
            "attachmentCandidates": 2,
        },
    }
    respx.post("https://api.beliq.eu/v1/validate").mock(
        return_value=httpx.Response(200, json={"success": True, "data": data})
    )
    with Beliq("blq_test") as beliq:
        result = beliq.validate(b"%PDF-1.7")
    assert result.sha256 == "ab" * 32
    assert result.drift_checked_at == "2026-01-01T00:00:00.000Z"
    assert result.verification_tier == tier
    assert result.verification_badge == badge
    assert result.verification_badge_label == "the label as the API sent it"
    assert result.france_ctc_blocking_rule_ids == ["MADE-UP-RULE-ID"]
    assert result.pdf_input is not None
    assert result.pdf_input.container_checked is False
    assert result.pdf_input.attachment_name == "invoice.xml"
    assert result.pdf_input.attachment_found_by == found_by
    assert result.pdf_input.attachment_candidates == 2
    # Typed fields leave the wire-name copies of `extra="allow"` behind.
    assert result.model_extra == {}


@respx.mock
def test_validate_result_that_names_none_of_the_fields_leaves_them_unset():
    respx.post("https://api.beliq.eu/v1/validate").mock(
        return_value=httpx.Response(200, text=fixture("validate-invalid.json"))
    )
    with Beliq("blq_test") as beliq:
        result = beliq.validate("<rsm:CrossIndustryInvoice/>", format="cii")
    assert result.verification_tier is None
    assert result.verification_badge is None
    assert result.verification_badge_label is None
    assert result.france_ctc_blocking_rule_ids is None
    assert result.pdf_input is None


@respx.mock
def test_validate_request_and_parse():
    route = respx.post("https://api.beliq.eu/v1/validate").mock(
        return_value=httpx.Response(200, text=fixture("validate-invalid.json"))
    )
    with Beliq("blq_test") as beliq:
        result = beliq.validate("<rsm:CrossIndustryInvoice/>", format="cii")
    req = route.calls.last.request
    assert req.method == "POST"
    assert str(req.url) == "https://api.beliq.eu/v1/validate?format=cii"
    assert req.headers["content-type"] == "application/xml"
    assert req.headers["x-api-key"] == "blq_test"
    assert req.content == b"<rsm:CrossIndustryInvoice/>"
    assert result.valid is False
    assert result.errors[0].rule_id == "BR-DE-15"
    assert result.errors[0].severity == "error"
    assert result.schematron_version == "1.3.16"


@respx.mock
def test_validate_types_a_finding_hint():
    body = json.loads(fixture("validate-invalid.json"))
    body["data"]["warnings"].append(
        {
            "ruleId": "BR-CL-23",
            "severity": "warning",
            "message": "[BR-CL-23]-Unit code MUST be coded according to the UN/ECE Recommendation 20"
            " with Rec 21 extension",
            "hint": {
                "value": "m2",
                "candidates": [{"code": "MTK", "name": "square metre"}],
                "text": 'The unit code "m2" is not on the UN/ECE Recommendation 20 and 21 code list. '
                'Suggested code for the German short form "m2": MTK (square metre).',
            },
        }
    )
    respx.post("https://api.beliq.eu/v1/validate").mock(return_value=httpx.Response(200, json=body))
    with Beliq("blq_test") as beliq:
        result = beliq.validate("<Invoice/>", format="ubl")
    assert result.errors[0].hint is None
    hint = result.warnings[-1].hint
    assert hint is not None
    assert hint.value == "m2"
    assert [(c.code, c.name) for c in hint.candidates] == [("MTK", "square metre")]
    assert hint.text.endswith("MTK (square metre).")


@respx.mock
def test_bearer_auth_and_bool_query():
    route = respx.post("https://api.beliq.eu/v1/validate").mock(
        return_value=httpx.Response(200, text=fixture("validate-invalid.json"))
    )
    with Beliq("blq_test", auth="bearer") as beliq:
        beliq.validate("<x/>", format="auto", france_ctc=True)
    req = route.calls.last.request
    assert req.headers["authorization"] == "Bearer blq_test"
    assert "x-api-key" not in req.headers
    assert str(req.url) == "https://api.beliq.eu/v1/validate?format=auto&franceCtc=true"


@respx.mock
def test_sniffs_pdf_content_type():
    route = respx.post("https://api.beliq.eu/v1/validate").mock(
        return_value=httpx.Response(200, text=fixture("validate-invalid.json"))
    )
    with Beliq("blq_test") as beliq:
        beliq.validate(b"%PDF-1.7")
    assert route.calls.last.request.headers["content-type"] == "application/pdf"


@respx.mock
def test_parse():
    respx.post("https://api.beliq.eu/v1/parse").mock(return_value=httpx.Response(200, text=fixture("parse.json")))
    with Beliq("blq_test") as beliq:
        result = beliq.parse("<x/>", format="auto")
    assert result.format == "cii"
    assert result.invoice["number"] == "IT-2026-001"
    assert result.profile_urn == "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
    assert result.business_process_id == "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
    # Absent on a document that is not French, rather than False.
    assert result.france_ctc_detected is None
    # The parsed invoice is a subset of the document: these say what is left.
    warning = result.warnings[0]
    assert warning.code == "PARSE_NOT_RETURNED"
    assert warning.elements is not None
    assert warning.elements[0].path == "/rsm:CrossIndustryInvoice/rsm:ExchangedDocument/ram:IncludedNote"
    assert warning.elements[0].count == 2
    assert warning.terms is None


@respx.mock
def test_parse_returns_a_field_only_when_the_answer_holds_it():
    # What api.beliq.eu answered on 2026-10-08 for a UBL invoice that states no
    # street or city for the seller, no unit code or VAT category on its line,
    # and a total with VAT whose text, `1.190,00`, is not an xs:decimal.
    respx.post("https://api.beliq.eu/v1/parse").mock(
        return_value=httpx.Response(200, text=fixture("parse-fields-left-out.json"))
    )
    with Beliq("blq_test") as beliq:
        result = beliq.parse("<x/>")
    assert result.invoice["lines"] == [
        {"description": "Control item", "quantity": 2, "unitPrice": 50, "lineTotal": 100, "vatRate": 19}
    ]
    assert result.invoice["seller"]["address"] == {"postalCode": "10115", "countryCode": "DE"}
    assert result.invoice["totalNetAmount"] == 100
    assert "totalGrossAmount" not in result.invoice
    # The refused text draws a warning that names the field and the element.
    (warning,) = result.warnings
    assert warning.code == "PARSE_VALUE_NOT_FOUND"
    assert warning.field == "totalGrossAmount"
    assert warning.terms is None
    assert warning.elements is not None
    (element,) = warning.elements
    assert element.path == "/Invoice/cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount"
    assert element.count == 1


@respx.mock
def test_generate_xml_with_header_metadata():
    route = respx.post("https://api.beliq.eu/v1/generate").mock(
        return_value=httpx.Response(
            200,
            text="<?xml version='1.0'?><rsm:CrossIndustryInvoice/>",
            headers={"content-type": "application/xml", "x-schematron-version": "1.3.16", "x-output-envelope": "cii"},
        )
    )
    with Beliq("blq_test") as beliq:
        result = beliq.generate(standard="xrechnung", invoice=minimal_invoice(), verify=True)
    req = route.calls.last.request
    assert req.headers["content-type"].startswith("application/json")
    sent = json.loads(req.content)
    assert sent["standard"] == "xrechnung"
    assert sent["output"] == "xml"
    assert sent["verify"] is True
    assert sent["invoice"]["number"] == "IT-2026-001"
    assert result.content_type.startswith("application/xml")
    assert result.xml is not None and result.xml.startswith("<?xml")
    assert result.meta.schematron_version == "1.3.16"
    assert result.meta.output_envelope == "cii"


@respx.mock
def test_generate_pdf_returns_bytes():
    respx.post("https://api.beliq.eu/v1/generate").mock(
        return_value=httpx.Response(
            200, content=b"%PDF-1.7\nbinary", headers={"content-type": "application/pdf", "x-pdf-kind": "PDF/A-3B"}
        )
    )
    with Beliq("blq_test") as beliq:
        result = beliq.generate(standard="zugferd", output="pdf", facturx_profile="en16931", invoice=minimal_invoice())
    assert result.xml is None
    assert result.content.startswith(b"%PDF-")
    assert result.meta.pdf_kind == "PDF/A-3B"


def test_livemode_from_key_prefix():
    assert Beliq("blq_test_abc").livemode is False
    assert Beliq("blq_live_abc").livemode is True
    # A legacy prefix-less key is treated as live, matching the server.
    assert Beliq("blq_legacykey").livemode is True


@pytest.mark.parametrize("client_class", [Beliq, AsyncBeliq])
def test_refuses_an_admin_key_at_construction(client_class):
    with pytest.raises(ValueError, match=r"admin API key \(blq_admin_\).*Management routes only.*data API key"):
        client_class("blq_admin_abc")
    # The kind is the prefix up to its underscore: a data key whose secret merely
    # contains the letters is not refused.
    assert client_class("blq_live_admin_abc").livemode is True


@respx.mock
def test_generate_seal_returns_sha256_and_validation():
    xml_doc = "<?xml version='1.0'?><rsm:CrossIndustryInvoice/>"
    body = xml_doc.encode("utf-8")
    sha256 = hashlib.sha256(body).hexdigest()
    envelope = {
        "success": True,
        "data": {
            "invoiceId": "",
            "format": "cii",
            "standard": "xrechnung",
            "profile": "xrechnung",
            "validationResult": {
                "valid": True,
                "format": "cii",
                "errors": [],
                "warnings": [],
                "schematronVersion": "1.3.16",
            },
            "output": base64.b64encode(body).decode("ascii"),
            "outputFormat": "xml",
            "contentType": "application/xml",
            "sha256": sha256,
        },
    }
    route = respx.post("https://api.beliq.eu/v1/generate").mock(
        return_value=httpx.Response(
            200,
            json=envelope,
            headers={"x-beliq-livemode": "false", "x-ruleset-sha256": "abc123"},
        )
    )
    with Beliq("blq_test_key") as beliq:
        result = beliq.generate(standard="xrechnung", invoice=minimal_invoice(), seal=True)
    assert route.calls.last.request.headers["accept"] == "application/json"
    assert result.content_type.startswith("application/xml")
    assert result.xml == xml_doc
    assert result.sha256 == sha256
    # The seal is self-verifying: hashing the returned bytes reproduces the hash.
    assert hashlib.sha256(result.content).hexdigest() == sha256
    assert result.validation_result is not None and result.validation_result.valid is True
    assert result.meta.livemode is False
    assert result.meta.ruleset_sha256 == "abc123"


@respx.mock
def test_generate_binary_surfaces_livemode_and_ruleset_headers():
    respx.post("https://api.beliq.eu/v1/generate").mock(
        return_value=httpx.Response(
            200,
            content=b"%PDF-1.7",
            headers={
                "content-type": "application/pdf",
                "x-beliq-livemode": "true",
                "x-ruleset-sha256": "deadbeef",
                "x-ruleset-artifacts": '[{"key":"en16931_cii_schematron","version":"1.3.16","fileSha256":"aa"}]',
            },
        )
    )
    with Beliq("blq_live_x") as beliq:
        result = beliq.generate(standard="zugferd", output="pdf", invoice=minimal_invoice())
    assert result.sha256 is None
    assert result.validation_result is None
    assert result.meta.livemode is True
    assert result.meta.ruleset_sha256 == "deadbeef"
    assert result.meta.ruleset_artifacts is not None
    assert result.meta.ruleset_artifacts[0].key == "en16931_cii_schematron"
    assert result.meta.ruleset_artifacts[0].file_sha256 == "aa"


@respx.mock
def test_convert_maps_metadata_headers():
    cac = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"
    lost = [
        {
            "path": f"/Invoice/{cac}{party}/{cac}Party/cbc:EndpointID",
            "value": None,
            "reason": "Peppol endpoint stripped (target is not peppol-bis)",
            "severity": "info",
            "acceptableLoss": True,
        }
        for party in ("AccountingSupplierParty", "AccountingCustomerParty")
    ]
    route = respx.post("https://api.beliq.eu/v1/convert").mock(
        return_value=httpx.Response(
            200,
            content=b"<Invoice/>",
            headers={
                "content-type": "application/xml",
                "x-source-format": "peppol-bis",
                "x-target-format": "ubl",
                "x-profile-detected": "peppol-bis",
                "x-lost-elements-count": "2",
                "x-lost-elements": json.dumps(lost),
                "x-conversion-tools": "beliq-engine@1.0",
                "x-beliq-livemode": "false",
            },
        )
    )
    with Beliq("blq_test") as beliq:
        result = beliq.convert("<rsm:CrossIndustryInvoice/>", target_format="ubl", source_format="auto")
    req = route.calls.last.request
    assert str(req.url) == "https://api.beliq.eu/v1/convert?sourceFormat=auto&targetFormat=ubl"
    assert req.headers["content-type"] == "application/xml"
    assert result.meta.target_format == "ubl"
    assert result.meta.lost_elements_count == 2
    assert result.meta.lost_elements == [LostElement.model_validate(entry) for entry in lost]
    assert isinstance(result.meta.lost_elements[0], LostElement)
    assert result.meta.lost_elements[0].path == lost[0]["path"]
    assert result.meta.lost_elements[0].value is None
    assert result.meta.lost_elements[0].acceptable_loss is True
    assert result.meta.conversion_tools == "beliq-engine@1.0"
    assert result.meta.livemode is False
    assert result.content == b"<Invoice/>"


@respx.mock
def test_convert_keeps_the_truncation_entry():
    respx.post("https://api.beliq.eu/v1/convert").mock(
        return_value=httpx.Response(
            200,
            content=b"<Invoice/>",
            headers={
                "content-type": "application/xml",
                "x-lost-elements-count": "412",
                "x-lost-elements": '[{"truncated": true, "reason": "412 entries passed the header cap"}]',
            },
        )
    )
    with Beliq("blq_test") as beliq:
        result = beliq.convert("<rsm:CrossIndustryInvoice/>", target_format="ubl")
    assert result.meta.lost_elements_count == 412
    assert result.meta.lost_elements == [
        LostElementsTruncated(truncated=True, reason="412 entries passed the header cap")
    ]


@respx.mock
def test_convert_without_conversion_tools_header():
    respx.post("https://api.beliq.eu/v1/convert").mock(
        return_value=httpx.Response(
            200,
            content=b"<Invoice/>",
            headers={"content-type": "application/xml", "x-source-format": "cii", "x-target-format": "ubl"},
        )
    )
    with Beliq("blq_test") as beliq:
        result = beliq.convert("<rsm:CrossIndustryInvoice/>", target_format="ubl")
    assert result.meta.conversion_tools is None


@respx.mock
def test_raises_typed_error_on_4xx():
    respx.post("https://api.beliq.eu/v1/validate").mock(
        return_value=httpx.Response(400, text=fixture("error-validation-error.json"))
    )
    with Beliq("blq_test") as beliq, pytest.raises(BeliqApiError) as ei:
        beliq.validate("<x/>", france_ctc=True)
    assert ei.value.code == "VALIDATION_ERROR"
    assert ei.value.status == 400
    assert "must be boolean" in ei.value.message
    assert len(ei.value.details["fields"]) == 1


@respx.mock
def test_parses_error_envelope_on_binary_endpoint():
    respx.post("https://api.beliq.eu/v1/convert").mock(
        return_value=httpx.Response(
            422, text=fixture("error-conversion-unsupported-pair.json")
        )
    )
    with Beliq("blq_test") as beliq, pytest.raises(BeliqApiError) as ei:
        beliq.convert("<x/>", target_format="ubl")
    assert ei.value.code == "CONVERSION_UNSUPPORTED_PAIR"
    assert ei.value.status == 422


@respx.mock
def test_async_client_validate():
    respx.post("https://api.beliq.eu/v1/validate").mock(
        return_value=httpx.Response(200, text=fixture("validate-invalid.json"))
    )

    async def go():
        async with AsyncBeliq("blq_test") as beliq:
            return await beliq.validate("<x/>", format="auto")

    result = asyncio.run(go())
    assert result.valid is False
    assert result.errors[0].rule_id == "BR-DE-15"
