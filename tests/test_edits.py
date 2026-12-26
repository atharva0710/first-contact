from pipeline.edits import compare

EMAIL = "Hi Priya,\n\nYou opened a new plant.\n\nBest,\n[Your name]"


def test_filling_in_the_name_is_not_an_edit():
    for name in ("Sam Lee", "Sam", "[Your name]"):
        assert not compare("S", EMAIL, "S", EMAIL.replace("[Your name]", name))["changed"]


def test_added_and_removed_words_are_counted():
    found = compare("Old subject", EMAIL, "New subject", EMAIL.replace("a new plant.", "a plant. In Ohio.").replace("[Your name]", "Sam"))
    assert found["changed"]
    assert found["added"] == ["New", "In Ohio."]
    assert found["removed"] == ["Old", "new"]
    assert (found["words_added"], found["words_removed"]) == (3, 2)


def test_a_claim_added_after_the_name_is_still_an_edit():
    assert compare("S", EMAIL, "S", EMAIL.replace("[Your name]", "Sam\nWe save you 40 percent."))["changed"]


def test_removing_the_sign_off_name_line_is_not_counted_but_removing_best_is():
    assert not compare("S", EMAIL, "S", EMAIL.replace("\n[Your name]", ""))["changed"]
    assert compare("S", EMAIL, "S", EMAIL.replace("\n\nBest,\n[Your name]", ""))["removed"] == ["Best,"]
