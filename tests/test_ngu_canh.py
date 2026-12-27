"""Test lấy từ hội thoại thật của người dùng (27/12/2026): bot phải nhớ môn vừa nói tới và trả lời đúng câu hỏi về môn của một hướng."""
import csv
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from backend.an_toan import bao_mat
from backend import hoi_thoai as H
from backend.hoi_thoai import HoiThoai, PhienChat
from backend.du_lieu.models import LopHocPhan
from backend.hieu_cau.nhan_dien import tao_nhan_dien
from backend.hieu_cau.rut_thong_tin import TuDien, rut_thong_tin

GOC = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def ht():
    import os
    cu = os.environ.get("CHATBOT_NLU")
    os.environ["CHATBOT_NLU"] = "tfidf"                    # mô hình thật, không phải mô hình giả: tái hiện đúng những gì người dùng gặp
    try:
        yield HoiThoai(tao_nhan_dien(), TuDien.tu_xlsx("data/BCSE_du_lieu.xlsx"))
    finally:
        os.environ.pop("CHATBOT_NLU") if cu is None else os.environ.update(CHATBOT_NLU=cu)


@pytest.fixture
def noi(ht):
    engine = bao_mat.mo_csdl_hoc_vu("sqlite:///chatbot.db")
    with Session(engine) as s:
        phien = PhienChat()

        def _noi(*cac_cau):
            for c in cac_cau:
                ph = ht.tra_loi(s, phien, c)
            return ph
        _noi.phien, _noi.s = phien, s
        yield _noi
        s.rollback()


def test_xem_lop_roi_kiem_tra_lich_thi_nho_mon_vua_xem(noi):
    ph = noi("Giải tích 1 còn lớp nào không?")
    assert ph.noi_dung.count("nhóm") == 9 and "lớp khác" not in ph.noi_dung              # đủ 9 lớp, không giấu 1 lớp cuối
    ph = noi("Kiểm tra các lớp có trùng lịch không")
    assert "nhóm nào của Giải tích 1" in ph.noi_dung and "Nhóm 1" in ph.goi_y and "thứ 5" not in ph.noi_dung
    ph = noi("nhóm 1")
    assert "Đã chọn Giải tích 1, nhóm 1: thứ 5 tiết 3–5" in ph.noi_dung


def test_trung_lich_thi_chi_ra_loi_thoat_o_mon_con_lai_va_bam_nut_la_xong(noi):
    ph = noi("Giải tích 1 còn lớp nào không?", "nhóm 1", "môn thiết kế luận lý số", "nhóm 1")
    assert "Trùng lịch" in ph.noi_dung and "Có thể đổi Giải tích 1 sang" in ph.noi_dung and "đều trùng lịch" not in ph.noi_dung
    nut = [x for x in ph.goi_y if x.startswith("Giải tích 1 nhóm")]
    assert nut
    ph = noi(nut[0])
    assert ph.noi_dung.startswith("Lựa chọn của bạn hợp lệ") and len(noi.phien.lop_chon) == 2


def test_go_so_tran_khi_dang_cho_mon_thu_hai(noi):
    ph = noi("Kiểm tra các lớp có trùng lịch không", "nhóm 1")
    assert "“Nhóm 1” của môn nào" in ph.noi_dung                                          # trước đây lặp lại y nguyên câu hỏi
    ph = noi("môn thiết kế luận lý số", "nhóm 1", "2")
    assert ph.goi_y == ["Thiết kế luận lý số nhóm 2"] and "khóa, học kỳ" not in ph.noi_dung
    assert "nhóm 2: thứ 5 tiết 2–5" in noi(ph.goi_y[0]).noi_dung
    assert "nhóm nào" in noi("Giải tích 1").noi_dung                                       # vẫn đang chờ môn thứ hai


@pytest.mark.parametrize("cau", ["2", "nhóm 3", "số 7"])
def test_so_tran_khong_ngu_canh_thi_hoi_lai_thay_vi_doan(noi, cau):
    ph = noi(cau)
    assert ph.can_hoi_lai and "chưa rõ" in ph.noi_dung and noi.phien.hoc_ky is None


@pytest.mark.parametrize("cau,co", [("Giải tích 1 còn lớp nào không?", "kỳ này có 9 lớp"), ("mình rớt giải tích 1", "Chưa đạt")])
def test_dang_cho_mon_thu_hai_ma_hoi_viec_khac_thi_tra_loi_viec_do(noi, cau, co):
    noi("Thiết kế luận lý số còn lớp nào không", "nhóm 1")
    assert co in noi(cau).noi_dung


@pytest.mark.parametrize("cau", ["gợi ý các môn fintech", "tôi muốn đăng ký môn liên quan tới fintech", "goi y mon fintech"])
def test_hoi_mon_cua_huong_thi_liet_ke_mon_cua_huong_khong_dua_lai_mon_bat_buoc(noi, cau):
    noi("khoá 2024 kỳ 3 hướng fintech")
    t = noi(cau).noi_dung
    assert "Công nghệ tài chính (3 TC" in t and "- Học kỳ 6:" in t and "- Học kỳ 7:" in t
    assert "Toán rời rạc (3 TC)" not in t.split("Để chuẩn bị")[0] and "đang ở học kỳ 3" in t and "học kỳ 6" in t


def test_mon_cua_huong_theo_ky_hien_tai_va_mon_da_dat(noi):
    t = noi("mình khóa 2023 kỳ 7", "gợi ý theo hướng IOT").noi_dung
    assert "Ở học kỳ 7, bạn có thể chọn" in t and "Phát triển ứng dụng IoT" in t and "chỉ có 6 TC trong khối M5 (cần 21 TC)" in t
    for l in noi.s.query(LopHocPhan).filter(LopHocPhan.ma_hoc_phan == "CSE3069"):
        l.da_dang_ky = l.si_so_toi_da
    noi.s.flush()
    t = noi("gợi ý theo hướng IOT").noi_dung
    assert "Phát triển ứng dụng IoT (3 TC, lớp kỳ này đã đầy)" in t and "Phát triển ứng dụng IoT" not in t.split("bạn có thể chọn")[1]
    noi.phien.mon_dat = ["CSE3069"]
    assert "Phát triển ứng dụng IoT" not in noi("gợi ý theo hướng IOT").noi_dung


@pytest.mark.parametrize("cau", ["mình theo hướng AI", "gợi ý lộ trình hướng AI", "mình khóa 2023 kỳ 5 hướng SE nên học môn gì"])
def test_khai_huong_hoac_xin_lo_trinh_thi_khong_bi_bat_nham(noi, cau):
    assert "Các môn tự chọn của hướng" not in noi(cau).noi_dung


def test_hoi_hai_huong_thi_tra_loi_du_ca_hai(noi):
    t = noi("so sánh môn hướng AI và SE").noi_dung
    assert "của hướng AI_DS" in t and "của hướng SE" in t


def test_quy_tac_moi_khong_bat_nham_cau_huan_luyen():
    td = TuDien.tu_xlsx("data/BCSE_du_lieu.xlsx")
    nham = []
    with open(GOC / "nlu" / "y_dinh.csv", encoding="utf-8-sig") as f:
        for r in csv.reader(f):
            cau, nhan = r[0], r[1]
            tt, c = rut_thong_tin(cau, td), H.chuan_hoa(cau)
            huong = len(tt.huong_ds) == 1 and not (tt.mon or tt.khoa or tt.hoc_ky or tt.nam) and not H._RE_TC.search(c) \
                and H._RE_MON_CUA_HUONG.search(c) and not H._RE_KHONG_PHAI_MON_CUA_HUONG.search(c)
            if (huong and nhan != "hoi_tu_chon") or H._RE_CHI_CO_SO.fullmatch(c):
                nham.append((cau, nhan))
    assert nham == []
