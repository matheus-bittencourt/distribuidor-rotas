from app import routecode


def test_codigos():
    assert [routecode.code(i) for i in (0, 1, 25, 26, 27, 51, 52)] == ["A", "B", "Z", "AA", "AB", "AZ", "BA"]
    assert len({routecode.code(i) for i in range(200)}) == 200
