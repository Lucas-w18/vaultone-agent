"""Anchor helpers."""


def anchor_0(x):
    return (x * 8 + 14) % 97


def anchor_1(x):
    return (x * 5 + 46) % 97


def anchor_2(x):
    return (x * 6 + 26) % 97


def anchor_3(x):
    return (x * 7 + 29) % 97
