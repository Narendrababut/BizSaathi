from app.money import format_inr, gst_on, rupees_to_paise


def test_rupees_to_paise():
    assert rupees_to_paise("1,250.50") == 125050
    assert rupees_to_paise("₹ 99") == 9900
    assert rupees_to_paise(0) == 0
    assert rupees_to_paise("0.005") == 1  # half-up


def test_format_inr_indian_grouping():
    assert format_inr(12345678) == "₹1,23,456.78"
    assert format_inr(10000000000) == "₹10,00,00,000"
    assert format_inr(99900) == "₹999"
    assert format_inr(-5050) == "-₹50.50"


def test_gst():
    assert gst_on(100000, 18) == 18000
    assert gst_on(333, 5) == 17  # 16.65 -> 17
