import pytest

from pipeline.names import mentions, short_company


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
