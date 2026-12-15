"""what3words detection in alarm texts (v2.3.1)."""

import pytest

from custom_components.groupalarm.utils import find_what3words, what3words_url


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Brand Wald ///tisch.lampe.wald bitte", "tisch.lampe.wald"),
        ("Einsatzstelle ///tisch.lampe.wald.", "tisch.lampe.wald"),
        ("W3W: Flüsse.Brücke.Weg\nRest", "flüsse.brücke.weg"),
        ("what3words ///fünf.äpfel.öl", "fünf.äpfel.öl"),
        ("Einsatzort zahnarzt.kuchen.himmel A2", "zahnarzt.kuchen.himmel"),
        ("siehe www.feuerwehr-rodenberg.de", None),
        ("Mail info@test.example.com", None),
        ("https://maps.google.com/x", None),
        ("z.B. u.a. dies", None),
        ("A2 > Dortmund km 254, AS Lauenau", None),
        ("Datei bild.foto.jpg", None),
        ("Probealarm! Bitte nicht zurückrufen !", None),
        (None, None),
    ],
)
def test_find_what3words(text, expected):
    assert find_what3words(text) == expected


def test_url():
    assert what3words_url("tisch.lampe.wald") == "https://w3w.co/tisch.lampe.wald"
    assert what3words_url(None) is None
