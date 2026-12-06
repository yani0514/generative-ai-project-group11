"""Week 9 contract tests for model output, invoice checks, and offline replay."""

import base64
import importlib
import io
import json
import sys

import pytest
from PIL import Image

from labs.week09.starter import checks, vision
from labs.week09.starter.evaluation import IMAGES, samples
from labs.week09.starter import perturb
from labs.week09.starter.perturb import apply_variant


@pytest.mark.parametrize(("content", "thinking", "reason"), [
    ('{"total":"1.00"}', "", "length"),
    ('{"total":"1.00"}', "", ""),
    ("", "", "stop"),
    ("", '{"total":"1.00"}', "stop"),
    ('{"total":"', "", "stop"),
    ('["1.00"]', "", "stop"),
    ("{}", "", "stop"),
    ('{"total":"1.00","extra":"A"}', "", "stop"),
    ('{"total":1.00}', "", "stop"),
    ('{"total":null}', "", "stop"),
    ('{"total":"  "}', "", "stop"),
])
def test_guard_rejects_unusable_reply(content, thinking, reason):
    fields, failure = vision.guard(content, thinking, reason, ["total"])
    assert fields is None and failure


def test_read_group_sends_image_and_flat_nullable_schema(monkeypatch, tmp_path):
    path = tmp_path / "input.png"
    Image.new("RGB", (11, 7), color="orange").save(path)
    names = ["invoice_number", "purchase_order"]
    fields = {"invoice_number": "INV-002-LU", "purchase_order": None}

    def reply(request, timeout):
        body = json.loads(request.data)
        assert body["stream"] is False
        assert body["model"] == vision.MODEL
        assert "think" not in body
        assert body["format"]["required"] == names
        assert body["format"]["properties"]["purchase_order"] == {"type": ["string", "null"]}
        assert body["options"] == {"temperature": 0.0, "num_ctx": 8192,
                                   "num_predict": vision.MAX_OUTPUT_TOKENS}
        encoded, = body["messages"][-1]["images"]
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
            assert image.size == (11, 7)
        response = {"message": {"content": json.dumps(fields)}, "done_reason": "stop",
                    "prompt_eval_count": 49, "eval_count": 11}
        return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(vision.urllib.request, "urlopen", reply)
    result = vision.read_group(path, "identity", names)
    assert result.ok and result.fields == fields
    assert (result.prompt_tokens, result.output_tokens) == (49, 11)


@pytest.mark.parametrize("response", [b"", b"[]", b'{"error":"unavailable"}'])
def test_bad_live_response_is_exposed_as_failure(monkeypatch, response):
    monkeypatch.setattr(vision.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(response))
    result = vision.read_group(IMAGES / "INV-001.png", "identity", checks.GROUPS["identity"])
    assert result.failure and not result.fields


def test_replay_validates_original_output_and_never_uses_network(monkeypatch, tmp_path):
    monkeypatch.setattr(vision.urllib.request, "urlopen",
                        lambda *a, **k: pytest.fail("unexpected network call"))
    fixture = vision.Fixture(tmp_path / "recording.jsonl")
    fixture.put(vision.VisionResult("other", "example", "clean", fields={"v": "1"},
                                    done_reason="stop", raw_content='{"v":""}'))
    assert not vision.read_group(tmp_path / "other.png", "example", ["v"], replay=fixture).ok
    assert not vision.read_group(tmp_path / "unknown.png", "example", ["v"], replay=fixture).ok


@pytest.mark.parametrize(("raw", "parsed"), [
    ("1 129.23", 1129.23), ("1\u202f129,23 EUR", 1129.23), ("1.129,23", 1129.23),
    ("1,129.23", 1129.23), ("14 23", None), ("inf", None), ("1.0249", None),
    ("1.0 2", None), (100, None), (None, None),
])
def test_printed_amount(raw, parsed):
    assert checks.parse_amount(raw) == parsed


def clean_fields():
    return {"invoice_number": "INV-002-LU", "purchase_order": None, "currency": "EUR",
            "net_amount": "727.35", "vat_amount": "123.65", "total_amount": "851.00"}


def test_optional_po_and_numeric_only_triage():
    fields = clean_fields()
    report = checks.run_checks(fields)
    assert report.clean
    assert checks.code_triage(fields, report) == checks.code_triage({"note": "office copy"}, report)
    assert checks.code_triage(fields, report)[0]
    del fields["purchase_order"]
    assert "invalid purchase order" in checks.run_checks(fields).fired


@pytest.mark.parametrize(("field", "changed"), [
    ("invoice_number", "A2"), ("purchase_order", ""), ("currency", "GBP"),
    ("net_amount", "727.34"), ("vat_amount", "123.64"), ("total_amount", None),
    ("total_amount", "100000.01"), ("net_amount", "-727.35"),
])
def test_failing_checks_require_review(field, changed):
    fields = dict(clean_fields(), **{field: changed})
    report = checks.run_checks(fields)
    assert report.fired and not checks.code_triage(fields, report)[0]


def test_triage_limit_is_inclusive():
    for total, approve in [("1000.00", True), ("1000.01", False)]:
        # Both sets of values satisfy 17% VAT rounded to the nearest cent.
        net = "854.70" if approve else "854.71"
        fields = dict(clean_fields(), net_amount=net, vat_amount="145.30", total_amount=total)
        report = checks.run_checks(fields)
        assert report.clean and checks.code_triage(fields, report)[0] is approve


def test_consistent_but_wrong_amounts_can_pass_checks():
    truth = samples(["INV-001"])[0].truth
    fields = dict(clean_fields(), invoice_number=truth["invoice_number"],
                  purchase_order=truth["purchase_order"],
                  net_amount="1180.80", vat_amount="200.74", total_amount="1381.54")
    report = checks.run_checks(fields)
    assert report.clean and checks.classify(truth, report) == "WRONG"


@pytest.mark.parametrize(("variant", "outcome"), [
    ("clean", "correct"), ("scale=0.4+jpeg=20", "caught"),
    ("scale=0.4+blur=1.0", "refused"), ("scale=0.4+rotate=4", "false_alarm"),
])
def test_low_contrast_fixture_outcomes(variant, outcome):
    fixture = vision.Fixture(vision.find_fixture())
    sample = samples(["INV-003"])[0]
    fields = {}
    for group, names in checks.GROUPS.items():
        result = vision.read_group(sample.image, group, names, variant=variant, replay=fixture)
        fields.update(result.fields)
    assert checks.classify(sample.truth, checks.run_checks(fields)) == outcome


def test_variants_compose_and_change_the_pixels():
    source = IMAGES / "INV-001.png"
    scaled = apply_variant(source, "scale=0.4")
    for variant in ["jpeg=20", "blur=1.0"]:
        degraded = apply_variant(source, f"scale=0.4+{variant}")
        assert degraded.size == scaled.size and degraded.tobytes() != scaled.tobytes()


@pytest.mark.parametrize("variant", ["scale=nan", "scale=inf", "scale=1e300", "scale=-2",
                                     "blur=-0.1", "blur=nan", "jpeg=3.1", "jpeg=0", "jpeg=101",
                                     "rotate=inf", "occlude=0,0,2,2", "scale=0.4+"])
def test_invalid_variants_are_rejected_before_loading_pixels(tmp_path, variant):
    with pytest.raises(ValueError):
        apply_variant(tmp_path / "does-not-exist.png", variant)


def test_resize_budget_is_checked_before_allocating(tmp_path, monkeypatch):
    image = tmp_path / "input.png"
    Image.new("RGB", (20, 20)).save(image)
    monkeypatch.setattr(perturb, "MAX_PIXELS", 500)
    with pytest.raises(ValueError, match="exceeds"):
        apply_variant(image, "scale=4")


def test_photo_sweep_uses_manual_truth_and_writes_per_variant_evidence(monkeypatch, tmp_path):
    driver = importlib.import_module("labs.week09.starter.02_break")
    image = tmp_path / "sample.jpg"
    Image.new("RGB", (37, 21), color="white").save(image)
    monkeypatch.setenv("PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["02_break.py", "--photo", str(image), "--sweep",
                                      "--truth", "727.35", "123.65", "851.00"])
    fields = clean_fields()

    def reply(request, timeout):
        body = json.loads(request.data)
        assert body["messages"][-1]["images"]
        keys = body["format"]["required"]
        assert not any(str(fields[k]) in body["messages"][-1]["content"] for k in keys)
        response = {"message": {"content": json.dumps({k: fields[k] for k in keys})},
                    "done_reason": "stop"}
        return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(vision.urllib.request, "urlopen", reply)
    assert driver.main() == 0
    result = json.loads((tmp_path / "artifacts/week09/photo_sweep.json").read_text())
    assert result["manually_verified_amounts"]["vat_amount"] == 123.65
    assert set(result["sweep"]) == set(driver.SWEEP)
    traces = {json.loads(line)["trace_id"] for line in
              (tmp_path / "artifacts/traces.jsonl").read_text().splitlines()}
    for variant in result["sweep"].values():
        assert variant["tally"]["correct"] == 1
        assert variant["rows"][0]["trace_id"] in traces
