"""Kiểm thử các TRƯỜNG HỢP XẤU: hết lớp, lớp đầy, trùng lịch không có đường thoát, dữ liệu thiếu/sai, đầu vào lạ.

Mục tiêu: dù tình huống xấu đến đâu, bot vẫn (1) không báo lỗi/ngừng chạy, (2) nói rõ vì sao không đăng ký được,
(3) chỉ ra bước tiếp theo sinh viên làm được (đổi lớp, đổi kỳ, hỏi phòng đào tạo...) và (4) không bịa kết quả.

Dữ liệu thật không có lớp nào đầy, nên mỗi test tự sửa sĩ số trong một phiên làm việc rồi hoàn tác (rollback).
"""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.du_lieu import load_data
from backend.tu_van.giai_thich import tra_loi as viet_ket_qua
from backend.hoi_thoai import HoiThoai, PhienChat
from backend.tu_van.luat import CANH_BAO, DAT, VI_PHAM, goi_y_lop_thay_the, hop_le, kiem_tra_lua_chon, lop_cua_mon
from backend.du_lieu.models import Base, LopHocPhan
from backend.hieu_cau.rut_thong_tin import TuDien
from test_hoi_thoai import Kich
from backend.tu_van.tu_van import xep_thoi_khoa_bieu

# Toán rời rạc (CSE3003): 2 nhóm, thứ 3 tiết 2–5 và thứ 3 tiết 6–9 (không trùng nhau)
RR1, RR2 = "CSE3003 1 (BCSE2025)", "CSE3003 2 (BCSE2025)"
# Xác suất – Thống kê (CSE3004): nhóm 1 thứ 5 tiết 2–5, nhóm 2 thứ 5 tiết 6–9
XS1, XS2 = "CSE3013 1 (BCSE2025)", "CSE3013 2 (BCSE2025)"
# Hai lớp trùng nhau thật: XS nhóm 4 và nhóm 5 cùng thứ 6 tiết 6–9
TRUNG_A, TRUNG_B = "CSE3013 4 (ESCT+BICA", "CSE3013 5 (BICA2025)"   # mã lớp 4 bị cắt ở 20 ký tự ngay trong file nguồn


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
    with Session(goc) as ses:
        yield ses
        ses.rollback()


@pytest.fixture(scope="module")
def td():
    return TuDien.tu_xlsx("data/BCSE_du_lieu.xlsx")


@pytest.fixture
def nd():
    return Kich()


@pytest.fixture
def ht(nd, td):
    return HoiThoai(nd, td)


def lam_day(s, *ma_lop, vuot=0):
    """Làm các lớp đầy (hoặc đăng ký vượt sĩ số `vuot` chỗ)."""
    for m in ma_lop:
        lop = s.get(LopHocPhan, m)
        assert lop is not None, f"không có lớp {m} trong dữ liệu thử"
        lop.da_dang_ky = lop.si_so_toi_da + vuot
    s.flush()


def lam_day_ca_mon(s, ma_hoc_phan):
    ds = list(s.scalars(select(LopHocPhan).where(LopHocPhan.ma_hoc_phan == ma_hoc_phan)))
    for l in ds:
        l.da_dang_ky = l.si_so_toi_da
    s.flush()
    return [l.ma_lop for l in ds]


def noi(ht, s, nd, phien, y, cau, tin=0.95):
    nd.dat(y, tin)
    return ht.tra_loi(s, phien, cau)


# =============================================================== A. luật: lớp đầy / sắp đầy
def test_lop_day_dung_bang_si_so_la_vi_pham_rb02(s):
    lam_day(s, RR1)
    kq = kiem_tra_lua_chon(s, [RR1, XS1])
    vp = [k for k in kq if k.ket_qua == VI_PHAM]
    assert [k.ma_quy_tac for k in vp] == ["RB-02"] and not hop_le(kq)
    assert vp[0].bang_chung["con_trong"] == 0 and vp[0].day_du()


def test_dang_ky_vuot_si_so_van_la_day_va_khong_co_cho_am(s):
    lam_day(s, RR1, vuot=5)
    k = next(k for k in kiem_tra_lua_chon(s, [RR1, XS1]) if k.ma_quy_tac == "RB-02" and k.ket_qua == VI_PHAM)
    assert k.bang_chung["con_trong"] == 0                       # không bao giờ báo "còn -5 chỗ"
    assert "-" not in viet_ket_qua([k]).split("chỗ")[0][-6:]


def test_lop_con_1_cho_chi_la_canh_bao_khong_chan(s):
    lop = s.get(LopHocPhan, RR1)
    lop.da_dang_ky = lop.si_so_toi_da - 1
    s.flush()
    kq = kiem_tra_lua_chon(s, [RR1, XS1])
    assert hop_le(kq) and any(k.ma_quy_tac == "CB-01" and k.ket_qua == CANH_BAO for k in kq)
    assert "chỉ còn 1 chỗ" in viet_ket_qua(kq)


def test_nhieu_loi_cung_luc_bao_du_het_khong_bo_sot(s):
    lam_day(s, TRUNG_A)                                          # đầy VÀ trùng với TRUNG_B
    kq = kiem_tra_lua_chon(s, [TRUNG_A, TRUNG_B])
    ma = sorted(k.ma_quy_tac for k in kq if k.ket_qua == VI_PHAM)
    assert ma == ["RB-01", "RB-02"]
    assert all(k.day_du() for k in kq)                          # chỉ tiêu: 100% kết quả ràng buộc cứng có giải thích đủ 6 trường
    nd = viet_ket_qua(kq)
    assert "2 vấn đề" in nd and "trùng" in nd.lower() and "đầy" in nd.lower()


def test_ma_lop_khong_ton_tai_bao_ro_khong_bao_hop_le(s):
    kq = kiem_tra_lua_chon(s, ["LOP-KHONG-CO", XS1])
    assert not hop_le(kq) and any(k.ma_quy_tac == "DL-01" for k in kq)
    assert "LOP-KHONG-CO" in viet_ket_qua(kq)


def test_khong_co_lop_nao_hoac_chi_mot_lop_khong_sap_den_loi(s):
    assert hop_le(kiem_tra_lua_chon(s, []))
    assert hop_le(kiem_tra_lua_chon(s, [RR1]))
    assert hop_le(kiem_tra_lua_chon(s, [RR1, RR1]))             # chọn trùng một lớp hai lần không tự trùng lịch với chính nó


# =============================================================== B. gợi ý lớp thay thế
def test_goi_y_lop_thay_the_la_lop_con_cho_cung_mon(s):
    lam_day(s, RR1)
    thay = goi_y_lop_thay_the(s, RR1, [XS1])
    assert [l.ma_lop for l in thay] == [RR2]


def test_het_lop_thay_the_khi_ca_mon_deu_day(s):
    lam_day_ca_mon(s, "CSE3003")
    assert goi_y_lop_thay_the(s, RR1, [XS1]) == []


def test_lop_thay_the_bi_loai_neu_trung_lich_voi_lop_giu_lai(s):
    lam_day(s, TRUNG_A)
    # TRUNG_B còn chỗ nhưng chính là lớp trùng giờ với lớp đang giữ -> không được gợi ý
    assert TRUNG_B not in [l.ma_lop for l in goi_y_lop_thay_the(s, TRUNG_A, [TRUNG_B])]


# =============================================================== C. xếp thời khóa biểu khi hết chỗ / trùng
def test_tkb_mon_nao_het_lop_thi_bao_het_cho_con_mon_khac_van_xep(s):
    lam_day_ca_mon(s, "CSE3003")
    tkb = xep_thoi_khoa_bieu(s, ["CSE3003", "CSE3004"])
    assert [m["ma_hoc_phan"] for m in tkb.mon_khong_xep] == ["CSE3003"]
    assert tkb.mon_khong_xep[0]["ly_do"] == "het_cho"
    assert len(tkb.lop_da_xep) == 1 and hop_le(tkb.kiem_tra)


def test_tkb_tat_ca_mon_deu_het_cho_khong_sap_va_khong_xep_gi(s):
    lam_day_ca_mon(s, "CSE3003")
    lam_day_ca_mon(s, "CSE3004")
    tkb = xep_thoi_khoa_bieu(s, ["CSE3003", "CSE3004"])
    assert tkb.lop_da_xep == [] and len(tkb.mon_khong_xep) == 2
    assert {m["ly_do"] for m in tkb.mon_khong_xep} == {"het_cho"}


def test_tkb_hai_mon_chi_con_lop_trung_gio_thi_xep_mot_mon_va_giai_thich_mon_kia(s):
    # chỉ để lại 1 lớp còn chỗ cho mỗi môn, hai lớp đó trùng giờ nhau
    for m in ("CSE3003", "CSE3004"):
        lam_day_ca_mon(s, m)
    a, b = s.get(LopHocPhan, "CSE3003 2 (BCSE2025)"), s.get(LopHocPhan, "CSE3013 2 (BCSE2025)")
    # đặt cả hai vào cùng khung giờ rồi mở chỗ
    b.buoi[0].thu, b.buoi[0].tiet_bd, b.buoi[0].tiet_kt = a.buoi[0].thu, a.buoi[0].tiet_bd, a.buoi[0].tiet_kt
    a.da_dang_ky = b.da_dang_ky = 0
    s.flush()
    tkb = xep_thoi_khoa_bieu(s, ["CSE3003", "CSE3004"])
    assert len(tkb.lop_da_xep) == 1 and len(tkb.mon_khong_xep) == 1
    assert tkb.mon_khong_xep[0]["ly_do"] == "trung_lich" and "trùng lịch" in tkb.mon_khong_xep[0]["chi_tiet"]


def test_tkb_khong_bao_gio_chon_lop_day_dau_la_diem_uu_tien_cao(s):
    lam_day(s, RR1, RR2)                                          # cả 2 nhóm Toán rời rạc đầy
    tkb = xep_thoi_khoa_bieu(s, ["CSE3003"], {"CSE3003": 2})      # dù là môn bắt buộc, ưu tiên cao
    assert tkb.lop_da_xep == [] and tkb.mon_khong_xep[0]["ly_do"] == "het_cho"


# =============================================================== D. hội thoại: lời nói của bot
def test_chat_kiem_tra_lop_day_noi_ro_va_goi_y_lop_khac(s, ht, nd):
    lam_day(s, RR1)
    ph = noi(ht, s, nd, PhienChat(), "kiem_tra_lich", "kiểm tra Toán rời rạc nhóm 1 và XSTK nhóm 1")
    t = ph.noi_dung
    assert "đầy" in t and "Căn cứ" in t or "sĩ số" in t
    assert RR2.split(" (")[0] in t or "nhóm 2" in t.lower()      # có nêu lớp thay thế


def test_chat_ca_mon_deu_day_khong_bi_cut_ngang_ma_chi_cach_xu_ly(s, ht, nd):
    lam_day_ca_mon(s, "CSE3003")
    ph = noi(ht, s, nd, PhienChat(), "kiem_tra_lich", "kiểm tra Toán rời rạc nhóm 1 và XSTK nhóm 1")
    t = ph.noi_dung.lower()
    assert "đầy" in t
    # phải có hướng đi tiếp, không chỉ báo lỗi
    assert any(w in t for w in ("phòng đào tạo", "đăng ký bổ sung", "kỳ sau", "đợt đăng ký", "theo dõi"))
    assert "mình chỉ tư vấn" in t or "không đăng ký thay" in t


def test_chat_hoi_lop_mo_hien_so_cho_con_va_bao_lop_day(s, ht, nd):
    lam_day(s, RR1)
    ph = noi(ht, s, nd, PhienChat(), "hoi_lop_mo", "Toán rời rạc còn lớp nào")
    assert "(đã đầy)" in ph.noi_dung and "(còn 6 chỗ)" in ph.noi_dung
    assert "còn 0 chỗ" not in ph.noi_dung                          # không nói "còn 0 chỗ" khó hiểu
    assert "Tất cả lớp" not in ph.noi_dung                         # mới đầy một nhóm thì chưa nói cả môn đầy


def test_chat_xep_tkb_mon_het_cho_giai_thich_ly_do_va_huong_di(s, ht, nd):
    lam_day_ca_mon(s, "CSE3003")
    p = PhienChat(khoa=2023, hoc_ky=3)
    ph = noi(ht, s, nd, p, "xep_thoi_khoa_bieu", "xếp thời khóa biểu Toán rời rạc và XSTK")
    assert "Chưa xếp được" in ph.noi_dung and "đã đầy" in ph.noi_dung
    assert "Mình chỉ tư vấn" in ph.noi_dung


def test_chat_mon_khong_mo_lop_ky_nay_thong_bao_dung_khong_bao_loi(s, ht, nd):
    ph = noi(ht, s, nd, PhienChat(), "hoi_lop_mo", "FLF1108 còn lớp nào")      # môn chỉ mở ở kì 2 của năm
    assert "Traceback" not in ph.noi_dung
    assert "chưa mở lớp" in ph.noi_dung or "không có lớp" in ph.noi_dung or "chưa có lớp" in ph.noi_dung


def test_chat_nhom_khong_ton_tai_liet_ke_nhom_dang_mo(s, ht, nd):
    ph = noi(ht, s, nd, PhienChat(), "kiem_tra_lich", "kiểm tra XSTK nhóm 99 và Toán rời rạc nhóm 1")
    assert "không có nhóm 99" in ph.noi_dung and "nhóm đang mở" in ph.noi_dung.lower()


# =============================================================== E. đầu vào lạ / thiếu / mâu thuẫn
@pytest.mark.parametrize("cau", ["", "   ", "???", "😀😀😀", "a" * 400, "'; DROP TABLE hoc_phan; --", "<script>alert(1)</script>",
                                 "‮\u0000 lạ", "1234567890", "kỳ " + "9" * 30, "khóa 99999999999999999999 kỳ 5"])
def test_dau_vao_la_khong_bao_gio_lam_bot_sap(s, ht, nd, cau):
    for y in ("goi_y_lo_trinh", "xep_thoi_khoa_bieu", "kiem_tra_lich", "hoi_lop_mo", "hoi_ly_do", "khai_bao_thong_tin"):
        ph = noi(ht, s, nd, PhienChat(), y, cau)
        assert isinstance(ph.noi_dung, str) and ph.noi_dung.strip()
    assert s.query(LopHocPhan).count() > 100                       # dữ liệu học vụ còn nguyên sau mọi câu


@pytest.mark.parametrize("cau", ["mình khóa 2020 kỳ 3", "mình khóa 2030 kỳ 3"])
def test_khoa_ngoai_pham_vi_duoc_noi_ro_khong_tu_ap_khung_khac(s, ht, nd, cau):
    p = PhienChat()
    ph = noi(ht, s, nd, p, "khai_bao_thong_tin", cau)
    assert p.khoa not in (2020, 2030)
    assert "2022" in ph.noi_dung and "2025" in ph.noi_dung


@pytest.mark.parametrize("cau", ["mình học kỳ 0", "mình học kỳ 9", "kỳ 13 nên học gì"])
def test_hoc_ky_ngoai_1_den_8_khong_tu_bia_goi_y(s, ht, nd, cau):
    p = PhienChat(khoa=2023)
    ph = noi(ht, s, nd, p, "goi_y_lo_trinh", cau)
    assert p.hoc_ky is None                                       # không lưu kỳ sai
    assert "1–8" in ph.noi_dung and "Lộ trình" not in ph.noi_dung  # nói rõ phạm vi hợp lệ và hỏi lại, không gợi ý bừa


def test_chua_khai_bao_hoc_ky_thi_hoi_chu_khong_doan(s, ht, nd):
    p = PhienChat()
    ph = noi(ht, s, nd, p, "goi_y_lo_trinh", "nên học gì")
    assert "kỳ mấy" in ph.noi_dung.lower() and p.cho_hoi is not None


def test_mon_vua_dat_vua_chua_dat_khong_bi_luu_hai_trang_thai(s, ht, nd):
    p = PhienChat(khoa=2023, hoc_ky=3)
    noi(ht, s, nd, p, "khai_bao_mon_da_dat", "mình qua giải tích 1")
    noi(ht, s, nd, p, "khai_bao_mon_chua_dat", "mình rớt giải tích 1")
    assert not (set(p.mon_dat) & set(p.mon_chua_dat))


def test_mon_khong_co_trong_chuong_trinh_khong_bi_doan_bua(s, ht, nd):
    ph = noi(ht, s, nd, PhienChat(), "hoi_lop_mo", "môn Vật lý lượng tử nâng cao còn lớp nào")
    t = ph.noi_dung.lower()
    assert "lớp:" not in t and "lớp mở" not in t.replace("môn nào", "")   # không liệt kê lớp của một môn không có thật
    assert "môn nào" in t or "không tìm thấy" in t or "tên hoặc mã" in t


def test_hoi_ly_do_khi_chua_co_gi_de_giai_thich(s, ht, nd):
    ph = noi(ht, s, nd, PhienChat(), "hoi_ly_do", "vì sao vậy")
    assert ph.noi_dung.strip() and "Traceback" not in ph.noi_dung


def test_bot_luon_nhac_chi_tu_van_khi_huong_dan_dang_ky_that(s, ht, nd):
    ph = noi(ht, s, nd, PhienChat(khoa=2023, hoc_ky=3), "xep_thoi_khoa_bieu", "xếp thời khóa biểu giúp mình")
    assert "Mình chỉ tư vấn" in ph.noi_dung


def test_chat_hoi_lop_mo_ca_mon_day_co_huong_di(s, ht, nd):
    lam_day_ca_mon(s, "CSE3003")
    ph = noi(ht, s, nd, PhienChat(), "hoi_lop_mo", "Toán rời rạc còn lớp nào")
    assert "Tất cả lớp của Toán rời rạc đều đã đầy" in ph.noi_dung and "phòng đào tạo" in ph.noi_dung
    assert "Mình chỉ tư vấn" in ph.noi_dung


def test_chat_kiem_tra_chi_con_lop_trung_lich_thi_noi_dung_nguyen_nhan(s, ht, nd):
    # lớp thay thế còn chỗ nhưng trùng với lớp bạn đang giữ -> không được nói "mọi lớp đã đầy"
    lam_day(s, TRUNG_A)
    ph = noi(ht, s, nd, PhienChat(), "kiem_tra_lich", "kiểm tra XSTK nhóm 4 và XSTK nhóm 5")
    assert "Mọi lớp" not in ph.noi_dung and "Tất cả lớp" not in ph.noi_dung
