import openpyxl
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from backend.du_lieu import load_data
from backend.du_lieu.models import Base, BuoiHoc, HocPhan, LopHocPhan, MonKhongCoLop, QuyTacTuChon, TienQuyetKhuyenNghi


@pytest.fixture(scope="module")
def s():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    with Session(e) as ses:
        load_data.nap_hoc_phan(ses)
        load_data.nap_lop_mo(ses)
        load_data.nap_mon_khong_lop(ses)
        ses.commit()
        yield ses


def _dem(s, model):
    return s.scalar(select(func.count()).select_from(model))


def test_so_luong(s):
    assert _dem(s, HocPhan) == 83
    assert _dem(s, LopHocPhan) == 157
    assert _dem(s, BuoiHoc) == 173
    assert _dem(s, MonKhongCoLop) == 32


def test_tong_tin_chi_bat_buoc(s):
    assert s.scalar(select(func.sum(HocPhan.so_tin_chi)).where(HocPhan.loai_mon == "bat_buoc")) == 121


def test_tien_quyet_va_quy_tac(s):
    assert _dem(s, TienQuyetKhuyenNghi) == 5
    assert {q.khoi_m: q.tc_can_dat for q in s.scalars(select(QuyTacTuChon))} == {"M2": 8, "M3": 2, "M5": 21}


def test_moi_lop_con_it_nhat_1_cho(s):
    assert s.scalar(select(func.count()).select_from(LopHocPhan).where(
        LopHocPhan.da_dang_ky >= LopHocPhan.si_so_toi_da)) == 0


def test_mon_co_lop_va_khong_lop_tach_biet(s):
    co_lop = set(s.scalars(select(LopHocPhan.ma_hoc_phan)))
    khong = set(s.scalars(select(MonKhongCoLop.ma_hoc_phan)))
    assert not (co_lop & khong)
    assert co_lop | khong == set(s.scalars(select(HocPhan.ma_hoc_phan)))


def test_lop_the_chat_gan_GDTC00(s):
    assert s.scalar(select(func.count()).select_from(LopHocPhan).where(LopHocPhan.ma_hoc_phan == "GDTC00")) == 12


def test_khoa_ngoai_toan_ven(s):
    s.execute(text("PRAGMA foreign_keys=ON"))
    assert s.execute(text("PRAGMA foreign_key_check")).fetchall() == []


def test_mon_hoc_ky_chan_co_thong_bao(s):
    tb = s.get(MonKhongCoLop, "CSE3001").thong_bao
    assert "kì thứ 2" in tb


def test_ma_trung_bao_loi_ro_rang(tmp_path):
    p = tmp_path / "x.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "hoc_phan"
    ws.append(["stt", "ma_hoc_phan", "ten_hoc_phan"])
    ws.append([20, "CSE3047", "A"])
    ws.append([37, "CSE3047", "B"])
    wb.save(p)
    with pytest.raises(ValueError, match=r"CSE3047 \(dòng stt 20, 37\)"):
        load_data.doc_hoc_phan(p)
