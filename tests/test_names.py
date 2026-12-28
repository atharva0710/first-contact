import pytest

from pipeline.names import mentions, names_person, other_forms, plain_name, same_person, short_company


@pytest.mark.parametrize(
    "full, short",
    [
        ("Adyen N.V.", "Adyen"),
        ("Northwind Foods, Inc.", "Northwind Foods"),
        ("Acme Pvt. Ltd.", "Acme"),
        ("Riese & Müller GmbH", "Riese & Müller"),
        ("Company", "Company"),
        ("monday.com", "monday.com"),
    ],
)
def test_short_company(full, short):
    assert short_company(full) == short


@pytest.mark.parametrize(
    "name, text, expected",
    [
        ("Adyen", "ADYEN's results", True),
        ("Lakeland Fire + Safety", "Lakeland Fire & Safety and Lakeland", True),
        ("Lakeland Fire + Safety", "LAKELAND FIRE AND SAFETY", True),
        ("Riese & Müller", "Riese & Muller hires", True),
        ("Zoë Kravitz", "Zoe Kravitz", True),
        ("Meta", "metadata tools", False),
        ("Adyen", "Ayden", False),
    ],
)
def test_mentions(name, text, expected):
    assert mentions(name, text) is expected


@pytest.mark.parametrize(
    "name, text, expected",
    [
        ("David Smith", "Vector Security hires David G. Smith as CFO", True),  # the real case that was missed
        ("David Smith", "David Smith's plan", True),
        ("David G. Smith", "David Smith joined", True),
        ("David G Smith", "DAVID G. SMITH", True),
        ("J. Smith", "J. Smith joined", True),
        ("David Smith", "David Smithson joined", False),
        ("David Smith", "David Schatz and Paul Smith", False),
        ("David Smith", "Mr Smith joined", False),
        ("Cher", "Cher sang", True),
        ("?", "Is it?", False),
    ],
)
def test_a_middle_initial_does_not_hide_a_person(name, text, expected):
    assert names_person(name, text) is expected


@pytest.mark.parametrize(
    "a, b",
    [
        ("Dave Smith", "David Smith"),
        ("Bill Gray", "William Gray"),
        ("Bill Gray", "Will Gray"),  # two nicknames of one name
        ("Chris Fox", "Christine Fox"),
        ("Chris Fox", "Christopher Fox"),
        ("John Smith Jr.", "John Smith"),
        ("John A. Smith", "Jack Smith"),
        ("Dr. Amy Lee", "Amy Lee"),
        ("Amy Lee, CPA", "Amy Lee"),
        ("Prof. Amy Lee, Ph.D.", "Amy Lee"),
        ("Søren Berg", "Soren Berg"),
        ("Łukasz Bąk", "Lukasz Bak"),
        ("Sean OBrien", "Sean O'Brien"),
        ("Sean OBrien", "Sean O’Brien"),
    ],
)
def test_names_that_are_one_person(a, b):
    for typed, seen in ((a, b), (b, a)):
        assert names_person(typed, f"{seen} joined as CFO")
        assert same_person(typed, seen)


@pytest.mark.parametrize(
    "a, b",
    [
        ("Christopher Fox", "Christine Fox"),  # both can be "Chris", but they are not each other
        ("Ann Lee", "Mary Ann Lee"),
        ("David Smith", "David Smithson"),
        ("David Smith", "Mr Smith"),
        ("Amy Lee", "Amy Li"),
        ("Jin Ma", "Jin Wu"),  # "Ma" is a surname, not a degree
        ("", ""),
    ],
)
def test_names_that_are_two_people(a, b):
    assert not same_person(a, b) and not same_person(b, a)


@pytest.mark.parametrize(
    "typed, plain",
    [
        ("Dr. Amy Lee", "Amy Lee"),
        ("John Smith Jr.", "John Smith"),
        ("John Smith, Jr.", "John Smith"),
        ("Amy Lee, CPA", "Amy Lee"),
        ("Dr. Amy Lee MBA CFA", "Amy Lee"),
        ("Jin Ma", "Jin Ma"),
        ("Ed Sr", "Ed Sr"),  # never fewer than two words
        ("Van Miss", "Van Miss"),
        ("Dr Lee", "Dr Lee"),
        ("Vi Lam", "Vi Lam"),
        ("Ivy Li", "Ivy Li"),
        ("Cher", "Cher"),
    ],
)
def test_plain_name(typed, plain):
    assert plain_name(typed) == plain


def test_other_forms_are_full_names_with_the_formal_one_first():
    assert other_forms("Dr. Dave Smith")[0] == "David Smith"
    assert "Dave Smith" in other_forms("David Smith") and "David Smith" not in other_forms("David Smith")
    assert other_forms("Calven Swinea") == [] and other_forms("") == []
