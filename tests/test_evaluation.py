from scripts.evaluer_recherche import (
    ExpectedElement,
    first_relevant_rank,
    first_relevant_technical_rank,
    matched_expected_count,
    parse_expected,
    result_matches,
    strict_success,
    technical_expected,
)


def result(document_id, page=None, *, photo=False):
    payload = {"document_id": document_id, "page": page}
    if photo:
        payload["record_type"] = "original_photo"
    return {"payload": payload}


def test_parse_expected_pages_and_photos():
    expected = parse_expected("manual_a:3;photo_a:photo")
    assert expected == [
        ExpectedElement(document_id="manual_a", page=3),
        ExpectedElement(document_id="photo_a", is_photo=True),
    ]


def test_page_match_requires_same_document_and_page():
    expected = ExpectedElement(document_id="manual_a", page=3)
    assert result_matches({"payload": {"document_id": "manual_a", "page": 3}}, expected)
    assert not result_matches({"payload": {"document_id": "manual_a", "page": 4}}, expected)
    assert not result_matches({"payload": {"document_id": "manual_b", "page": 3}}, expected)


def test_photo_match_requires_photo_record():
    expected = ExpectedElement(document_id="photo_a", is_photo=True)
    assert result_matches({"payload": {"document_id": "photo_a", "record_type": "original_photo"}}, expected)
    assert not result_matches({"payload": {"document_id": "photo_a", "record_type": "text_chunk"}}, expected)


def test_first_relevant_rank_and_cutoff():
    expected = [ExpectedElement(document_id="manual_a", page=7)]
    results = [
        {"payload": {"document_id": "manual_b", "page": 1}},
        {"payload": {"document_id": "manual_a", "page": 7}},
    ]
    assert first_relevant_rank(results, expected, 5) == 2
    assert first_relevant_rank(results, expected, 1) is None


def test_single_target_strict_success_and_coverage():
    expected = [ExpectedElement(document_id="manual_a", page=7)]
    results = [result("manual_b", 1), result("manual_a", 7)]
    assert matched_expected_count(results, expected, 2) == 1
    assert strict_success(results, expected, 2)
    assert not strict_success(results, expected, 1)


def test_multi_target_requires_every_expected_page():
    expected = [
        ExpectedElement(document_id="manual_a", page=2),
        ExpectedElement(document_id="manual_a", page=3),
    ]
    results = [result("manual_a", 2), result("manual_a", 2), result("manual_b", 1)]
    assert matched_expected_count(results, expected, 3) == 1
    assert not strict_success(results, expected, 3)


def test_photo_input_is_excluded_from_targets_and_mrr():
    expected = [
        ExpectedElement(document_id="photo_a", is_photo=True),
        ExpectedElement(document_id="manual_a", page=19),
    ]
    results = [result("photo_a", photo=True), result("manual_a", 19)]
    assert technical_expected(expected) == [ExpectedElement(document_id="manual_a", page=19)]
    assert strict_success(results, expected, 2)
    assert first_relevant_technical_rank(results, expected, 2) == 2


def test_missing_technical_target_fails_and_has_no_mrr_rank():
    expected = [ExpectedElement(document_id="manual_a", page=19)]
    results = [result("photo_a", photo=True), result("manual_b", 1)]
    assert matched_expected_count(results, expected, 2) == 0
    assert not strict_success(results, expected, 2)
    assert first_relevant_technical_rank(results, expected, 2) is None


def test_first_relevant_technical_rank_uses_one_based_rank_and_cutoff():
    expected = [ExpectedElement(document_id="manual_a", page=3)]
    results = [result("manual_b", 1), result("manual_a", 3), result("manual_a", 3)]
    assert first_relevant_technical_rank(results, expected, 2) == 2
    assert first_relevant_technical_rank(results, expected, 1) is None
