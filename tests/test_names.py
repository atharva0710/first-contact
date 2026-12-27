import pytest

from pipeline.names import mentions, names_person, short_company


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
