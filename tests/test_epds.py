import pytest

from cura.triage.epds import evaluate, load_wording, score_item


def test_forward_and_reverse_scoring():
    assert [score_item(1, o) for o in (1, 2, 3, 4)] == [0, 1, 2, 3]
    assert [score_item(4, o) for o in (1, 2, 3, 4)] == [0, 1, 2, 3]
    for item in (3, 5, 6, 7, 8, 9, 10):
        assert [score_item(item, o) for o in (1, 2, 3, 4)] == [3, 2, 1, 0]


@pytest.mark.parametrize("bad", [(0, 1), (11, 1), (1, 0), (1, 5)])
def test_rejects_out_of_range(bad):
    with pytest.raises(ValueError):
        score_item(*bad)


@pytest.mark.parametrize("option", [1, 2, 3])
def test_any_self_harm_answer_but_never_is_red_even_with_low_total(option):
    answers = {1: 1, 2: 1, 3: 4, 4: 1, 5: 4, 6: 4, 7: 4, 8: 4, 9: 4, 10: option}
    result = evaluate(answers)
    assert result.self_harm_positive
    assert result.tier == "red"


def test_self_harm_is_red_before_the_screen_is_complete():
    result = evaluate({10: 2})
    assert result.tier == "red" and not result.complete


def test_never_on_item_10_with_low_total_is_green():
    answers = {1: 1, 2: 1, 3: 4, 4: 1, 5: 4, 6: 4, 7: 4, 8: 4, 9: 4, 10: 4}
    result = evaluate(answers)
    assert result.total == 0 and result.tier == "green" and not result.self_harm_positive


def test_thresholds():
    # item 1 option 4 = 3, item 2 option 4 = 3, item 4 option 4 = 3, item 3 option 1 = 3 -> 12 (yellow)
    yellow = {1: 4, 2: 4, 3: 1, 4: 4, 5: 4, 6: 4, 7: 4, 8: 4, 9: 4, 10: 4}
    assert evaluate(yellow).total == 12 and evaluate(yellow).tier == "yellow"
    red = {**yellow, 5: 3}  # +1 -> 13
    assert evaluate(red).total == 13 and evaluate(red).tier == "red"


def test_placeholder_wording_loads_without_licensed_text():
    wording = load_wording()
    assert sorted(wording.items) == list(range(1, 11))
    assert "1/10" in wording.prompt(1, "pa")
