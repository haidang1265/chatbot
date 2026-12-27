import pytest
from backend.du_lieu.lich_hoc import Buoi, parse_lich_hoc, co_trung_lich


def test_mot_buoi():
    assert parse_lich_hoc("T3-(2-3)-Nhà đa năng HL3") == [Buoi(3, 2, 3, "Nhà đa năng HL3", False)]


def test_nhieu_buoi_va_online():
    r = parse_lich_hoc("T4-(3-5)-MD-508,T7-(10-11)-Phòng Online 1")
    assert r == [Buoi(4, 3, 5, "MD-508", False), Buoi(7, 10, 11, "Phòng Online 1", True)]


def test_chu_nhat():
    assert parse_lich_hoc("CN-(1-2)-A1")[0].thu == 8


def test_rong():
    assert parse_lich_hoc(None) == [] and parse_lich_hoc("  ") == []


def test_loi_dinh_dang():
    with pytest.raises(ValueError):
        parse_lich_hoc("Thứ ba tiết 2-3")
    with pytest.raises(ValueError):
        parse_lich_hoc("T3-(5-2)-A1")


def test_trung_lich():
    a = parse_lich_hoc("T3-(2-3)-A1")
    b = parse_lich_hoc("T3-(3-4)-A2")     # giao tiết 3
    c = parse_lich_hoc("T3-(4-5)-A2")     # không giao
    d = parse_lich_hoc("T4-(2-3)-A1")     # khác thứ
    assert len(co_trung_lich([a, b])) == 1
    assert co_trung_lich([a, c, d]) == []


def test_toan_bo_lop_mo_that():
    from backend.du_lieu.load_data import LOP_MO, _doc
    dong = _doc(LOP_MO)
    assert len(dong) == 157
    assert sum(len(parse_lich_hoc(r["lich_hoc"])) for r in dong) == 173
