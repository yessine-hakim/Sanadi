import pytest

from psychology.affect.text import detect_language


@pytest.mark.parametrize(
    "text, expected",
    [
        ("على سلامة، السكر متاعي طلع برشا اليوم الصباح وحاسس روحي دايخ شوية.", "darija"),
        ("نحب نكلم الطبيب باش يعطيني دواء اخر", "darija"),
        ("عسلامة نحب نرتاح برشا", "darija"),
        ("مرحبا، كان مستوى السكر لدي 140 هذا الصباح وأشعر ببعض الدوار.", "ar"),
        ("أشعر بالحزن", "ar"),
        ("chnowa 3andi barsha", "darija"),
        ("Bonjour, je me sens fatigué", "fr"),
        ("I feel tired", "en"),
        ("", "en"),
    ],
)
def test_detect_language(text, expected):
    assert detect_language(text) == expected
