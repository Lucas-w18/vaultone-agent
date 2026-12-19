from harness.claims import check


def test_the_rose_bear_case_is_flagged():
    [msg] = check(["These real roses never wilt."], ["Rose bear", "a red bear made of foam roses on a cafe table"])
    assert '"real roses"' in msg and '"foam"' in msg


def test_a_claim_the_details_back_is_fine_and_an_unmentioned_one_is_flagged():
    assert check(["Genuine leather, built to last."], ["Wallet", "genuine leather bifold"]) == []
    assert check(["It's leather."], ["Wallet", "PU leather bifold"])[0].endswith("check the product.")
    [msg] = check(["Fully waterproof."], ["Dog raincoat", "reflective piping"])
    assert "never mention" in msg


def test_no_claim_and_no_details_say_nothing():
    assert check(["Pet hair gone in one swipe."], ["Gloves", "rubber nubs"]) == []
    assert check(["Waterproof!"], []) == []
