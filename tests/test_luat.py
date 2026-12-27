import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.du_lieu import load_data
from backend.tu_van.giai_thich import tra_loi, viet
from backend.tu_van.luat import (CANH_BAO, DAT, VI_PHAM, goi_y_lop_thay_the, hop_le, kiem_tra_lua_chon, lop_cua_mon)
from backend.du_lieu.models import Base, BuoiHoc, LopHocPhan


@pytest.fixture(scope="module")
def goc():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    with Session(e) as ses:
        load_data.nap_hoc_phan(ses)
        load_data.nap_lop_mo(ses)
        load_data.nap_mon_khong_lop(ses)
        ses.commit()
    return e


@pytest.fixture
def s(goc):
    """Mỗi test một phiên riêng; lớp giả thêm vào sẽ bị hủy khi test kết thúc."""
    with Session(goc) as ses:
        yield ses
        ses.rollback()


def them_lop(s, ma, ma_hp, buoi, si_so=60, da_dk=10, nhom="9"):
    s.add(LopHocPhan(ma_lop=ma, ma_hoc_phan=ma_hp, nhom=nhom, thuc_hanh=False, si_so_toi_da=si_so, da_dang_ky=da_dk))
    s.flush()
    for thu, bd, kt in buoi:
        s.add(BuoiHoc(ma_lop=ma, thu=thu, tiet_bd=bd, tiet_kt=kt, phong="TEST", online=False))
    s.flush()


def theo_quy_tac(kq, ma):
    return [k for k in kq if k.ma_quy_tac == ma]


# ---------------------------------------------------------------- RB-01 trùng lịch
def test_trung_lich_giao_tiet(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)])
    them_lop(s, "T-B", "CSE3055", [(3, 3, 4)])
    kq = kiem_tra_lua_chon(s, ["T-A", "T-B"])
    rb = theo_quy_tac(kq, "RB-01")
    assert len(rb) == 1 and rb[0].ket_qua == VI_PHAM
    assert rb[0].bang_chung["buoi_trung"] == [{"thu": 3, "tiet_a": [2, 3], "tiet_b": [3, 4], "tiet_giao": [3, 3]}]
    assert not hop_le(kq)


def test_khong_trung_khi_lien_ke_hoac_khac_thu(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)])
    them_lop(s, "T-B", "CSE3055", [(3, 4, 5)])     # liền kề, không giao
    them_lop(s, "T-C", "CSE3059", [(4, 2, 3)])     # khác thứ
    kq = kiem_tra_lua_chon(s, ["T-A", "T-B", "T-C"])
    assert theo_quy_tac(kq, "RB-01")[0].ket_qua == DAT
    assert theo_quy_tac(kq, "RB-01")[0].bang_chung["so_cap_da_kiem_tra"] == 3


def test_trung_o_buoi_thu_hai_cua_lop_nhieu_buoi(s):
    them_lop(s, "T-A", "CSE3050", [(2, 1, 2), (5, 6, 8)])
    them_lop(s, "T-B", "CSE3055", [(3, 1, 2), (5, 8, 9)])
    rb = theo_quy_tac(kiem_tra_lua_chon(s, ["T-A", "T-B"]), "RB-01")
    assert rb[0].ket_qua == VI_PHAM and rb[0].bang_chung["buoi_trung"][0]["tiet_giao"] == [8, 8]


def test_chu_nhat_trung_chu_nhat(s):
    them_lop(s, "T-A", "CSE3050", [(8, 1, 3)])
    them_lop(s, "T-B", "CSE3055", [(8, 3, 5)])
    assert theo_quy_tac(kiem_tra_lua_chon(s, ["T-A", "T-B"]), "RB-01")[0].ket_qua == VI_PHAM


# ---------------------------------------------------------------- RB-02 lớp đầy
def test_lop_day(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)], si_so=60, da_dk=60)
    kq = kiem_tra_lua_chon(s, ["T-A"])
    rb = theo_quy_tac(kq, "RB-02")
    assert rb[0].ket_qua == VI_PHAM and rb[0].bang_chung["con_trong"] == 0
    assert not hop_le(kq)


def test_lop_con_dung_1_cho_chi_canh_bao(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)], si_so=60, da_dk=59)
    kq = kiem_tra_lua_chon(s, ["T-A"])
    assert theo_quy_tac(kq, "CB-01")[0].ket_qua == CANH_BAO
    assert theo_quy_tac(kq, "RB-02")[0].ket_qua == DAT
    assert hop_le(kq)


def test_du_lieu_that_khong_co_lop_nao_day(s):
    assert s.scalar(select(LopHocPhan.ma_lop).where(LopHocPhan.da_dang_ky >= LopHocPhan.si_so_toi_da)) is None


def test_canh_bao_so_lieu_sy_so_goc(s):
    l = s.scalars(select(LopHocPhan).where(LopHocPhan.da_dang_ky_goc >= LopHocPhan.si_so_toi_da)).first()
    kq = kiem_tra_lua_chon(s, [l.ma_lop])
    cb = theo_quy_tac(kq, "CB-02")
    assert cb and cb[0].muc_do_chac_chan == "can_kiem_tra"


# ---------------------------------------------------------------- lựa chọn hợp lệ, trường hợp khác
def test_lua_chon_hop_le_hoan_toan(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)])
    them_lop(s, "T-B", "CSE3055", [(4, 2, 3)])
    kq = kiem_tra_lua_chon(s, ["T-A", "T-B"])
    assert hop_le(kq) and [k.ket_qua for k in kq] == [DAT, DAT]
    assert tra_loi(kq).startswith("Lựa chọn của bạn hợp lệ")


def test_ma_lop_khong_ton_tai(s):
    kq = kiem_tra_lua_chon(s, ["KHONG-CO"])
    assert theo_quy_tac(kq, "DL-01")[0].ket_qua == VI_PHAM and not hop_le(kq)


def test_chon_hai_lop_cung_mon(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)])
    them_lop(s, "T-B", "CSE3050", [(4, 2, 3)])
    assert theo_quy_tac(kiem_tra_lua_chon(s, ["T-A", "T-B"]), "CB-03")


def test_chon_trung_ma_lop_chi_tinh_mot_lan(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)])
    kq = kiem_tra_lua_chon(s, ["T-A", "T-A"])
    assert hop_le(kq) and theo_quy_tac(kq, "RB-01")[0].bang_chung["so_cap_da_kiem_tra"] == 0


# ---------------------------------------------------------------- môn không có lớp, lớp thay thế
def test_mon_khong_co_lop_ky_chan(s):
    r = lop_cua_mon(s, "CSE3001")
    assert not r["co_lop"] and "kì thứ 2" in r["thong_bao"]


def test_mon_co_lop(s):
    r = lop_cua_mon(s, "CSE3050")
    assert r["co_lop"] and r["thong_bao"] is None


def test_goi_y_lop_thay_the(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)])
    them_lop(s, "T-A2", "CSE3050", [(3, 2, 3)])            # trùng với lớp giữ lại
    them_lop(s, "T-A3", "CSE3050", [(5, 2, 3)])            # không trùng
    them_lop(s, "T-A4", "CSE3050", [(6, 2, 3)], si_so=60, da_dk=60)   # đầy
    them_lop(s, "T-B", "CSE3055", [(3, 2, 3)])
    r = [x.ma_lop for x in goi_y_lop_thay_the(s, "T-A", ["T-B"])]
    assert "T-A3" in r and "CSE3050" in r                  # lớp thật của môn (thứ 6) cũng hợp lệ
    assert "T-A2" not in r and "T-A4" not in r and "T-A" not in r


# ---------------------------------------------------------------- mục tiêu: 100% kết quả có giải thích
def test_moi_ket_qua_deu_co_giai_thich_day_du(s):
    """Chọn toàn bộ 157 lớp thật cùng lúc: hàng nghìn cặp, mọi bản ghi phải đủ trường và có câu giải thích."""
    tat_ca = list(s.scalars(select(LopHocPhan.ma_lop)))
    kq = kiem_tra_lua_chon(s, tat_ca)
    assert any(k.ket_qua == VI_PHAM for k in kq)                 # dữ liệu thật có cặp trùng lịch
    assert all(k.day_du() for k in kq)
    assert all(len(viet(k)) > 20 for k in kq)
    assert all(k.ma_quy_tac in {"RB-01", "RB-02", "CB-01", "CB-02", "CB-03", "DL-01"} for k in kq)


def test_cau_tra_loi_co_ly_do_cu_the(s):
    them_lop(s, "T-A", "CSE3050", [(3, 2, 3)], nhom="1")
    them_lop(s, "T-B", "CSE3055", [(3, 3, 4)], nhom="2")
    cau = tra_loi(kiem_tra_lua_chon(s, ["T-A", "T-B"]))
    assert "Trùng lịch" in cau and "thứ 3" in cau and "tiết 3" in cau
    assert "CSE3050, nhóm 1" in cau and "CSE3055, nhóm 2" in cau       # nhãn gọn: mã môn + nhóm, không có mã lớp thô
