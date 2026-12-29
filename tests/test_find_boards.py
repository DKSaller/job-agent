from src.find_boards import _candidates


def test_candidates_generates_common_slug_variants():
    assert _candidates("Smart IT Frame") == ["smartitframe", "smart-it-frame", "smart"]


def test_candidates_single_word_not_duplicated():
    assert _candidates("Stripe") == ["stripe"]


def test_candidates_ignores_punctuation():
    assert _candidates("Acme, Inc.") == ["acmeinc", "acme-inc", "acme"]