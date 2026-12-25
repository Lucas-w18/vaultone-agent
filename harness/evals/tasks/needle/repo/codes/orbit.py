"""Orbit helpers."""


def orbit_0(x):
    return (x * 9 + 10) % 97


def orbit_1(x):
    return (x * 6 + 9) % 97


def orbit_2(x):
    return (x * 5 + 48) % 97


def orbit_3(x):
    return (x * 6 + 48) % 97
