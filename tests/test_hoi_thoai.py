"""Kiểm thử bộ quản lý hội thoại. Dùng mô hình nhận diện GIẢ (chọn sẵn ý định) để chỉ thử logic hội thoại, không phụ thuộc độ chính xác NLU."""
import numpy as np
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.du_lieu import load_data
from backend.hoi_thoai import PhienChat, HoiThoai, sinh_vien_ao, trang_thai_theo_mon
from backend.tu_van.luat import buoi_trung_nhau
from backend.du_lieu.models import Base, HocPhan, LopHocPhan, SinhVienMau
from backend.hieu_cau.nhan_dien import NhanDien
from backend.hieu_cau.rut_thong_tin import TuDien, rut_thong_tin

NHAN = ["goi_y_lo_trinh", "hoi_lop_mo", "hoi_ly_do", "hoi_thong_tin_mon", "hoi_tu_chon", "khai_bao_mon_chua_dat",
        "khai_bao_mon_da_dat", "khai_bao_thong_tin", "kiem_tra_lich", "ngoai_pham_vi", "sua_loi", "xa_giao", "xep_thoi_khoa_bieu"]


class Kich(NhanDien):
    """Mô hình giả: trả về ý định đã đặt (self.y) với độ tin cậy self.tin; phần còn lại chia đều cho các ý định khác theo self.phu."""
    def __init__(self):
        super().__init__(NHAN, 0.8, "kich")
        self.y, self.tin, self.phu = "xa_giao", 0.95, []

    def dat(self, y, tin=0.95, phu=()):
        self.y, self.tin, self.phu = y, tin, list(phu)
        return self

    def xac_suat(self, cau):
        p = np.full(len(NHAN), 0.0)
        p[NHAN.index(self.y)] = self.tin
        con = 1 - self.tin
        for i, y in enumerate(self.phu):
            p[NHAN.index(y)] = con * (0.7 if i == 0 else 0.3 / max(len(self.phu) - 1, 1))
        rest = [i for i in range(len(NHAN)) if p[i] == 0]
        p[rest] = max(1 - p.sum(), 0) / len(rest)
        return p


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


def hoi(ht, s, phien, nd, y, cau, tin=0.95, phu=()):
    return ht.tra_loi(s, phien, cau) if nd.dat(y, tin, phu) else None


# ---------------------------------------------------------------- gán trạng thái theo từng môn
def test_trang_thai_tung_mon_trong_mot_cau(td):
    c = "mình rớt giải tích 1 và đã qua XSTK"
    tt = rut_thong_tin(c, td)
    assert trang_thai_theo_mon(c, tt) == {0: "chua_dat", 1: "dat"}


def test_trang_thai_ke_thua_khi_noi_bang_va(td):
    c = "mình đã qua giải tích 1 và vật lý 1"
    assert set(trang_thai_theo_mon(c, rut_thong_tin(c, td)).values()) == {"dat"}
    c = "mình rớt giải tích 1, đã qua XSTK và CTDL"
    assert list(trang_thai_theo_mon(c, rut_thong_tin(c, td)).values()) == ["chua_dat", "dat", "dat"]


def test_trang_thai_tu_khoa_dung_sau_mon(td):
    c = "giải tích 1 mình chưa đạt còn XSTK thì xong rồi"
    assert list(trang_thai_theo_mon(c, rut_thong_tin(c, td)).values()) == ["chua_dat", "dat"]


# ---------------------------------------------------------------- hội thoại
def test_khai_bao_mon_lan_lon_trong_mot_cau(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "khai_bao_mon_da_dat", "mình rớt giải tích 1 và đã qua XSTK")
    assert p.mon_chua_dat == ["VJU2002"] and p.mon_dat == ["CSE3004"]
    assert "Chưa đạt: Giải tích 1" in ph.noi_dung and "Đã đạt: Xác suất" in ph.noi_dung


def test_khai_bao_doi_y_chuyen_tu_dat_sang_chua_dat(s, ht, nd):
    p = PhienChat()
    hoi(ht, s, p, nd, "khai_bao_mon_da_dat", "mình qua giải tích 1")
    hoi(ht, s, p, nd, "khai_bao_mon_chua_dat", "à nhầm, mình rớt giải tích 1")
    assert p.mon_dat == [] and p.mon_chua_dat == ["VJU2002"]


def test_goi_y_thieu_hoc_ky_thi_hoi_roi_lam_tiep(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "goi_y_lo_trinh", "kỳ này mình nên học gì")
    assert "kỳ mấy" in ph.noi_dung and p.cho_hoi["loai"] == "thieu_hoc_ky"
    ph = hoi(ht, s, p, nd, "khai_bao_thong_tin", "kỳ 3")
    assert p.hoc_ky == 3 and "gợi ý theo lộ trình" in ph.noi_dung and "Xác suất – Thống kê" in ph.noi_dung
    assert "giả định" in ph.noi_dung and p.cho_hoi["loai"] == "xac_nhan_tkb"      # nhắc giả định + mời xếp lịch


def test_vua_khai_bao_vua_hoi_thi_lam_ca_hai(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "khai_bao_thong_tin", "kỳ này mình nên học gì, mình khóa 2024 học kỳ 3")
    assert (p.khoa, p.hoc_ky) == (2024, 3) and "Đã ghi nhận" in ph.noi_dung and "gợi ý theo lộ trình" in ph.noi_dung


def test_mon_da_bao_chua_dat_duoc_goi_y_hoc_lai(s, ht, nd):
    p = PhienChat()
    hoi(ht, s, p, nd, "khai_bao_thong_tin", "mình học kỳ 3")
    hoi(ht, s, p, nd, "khai_bao_mon_chua_dat", "mình rớt giải tích 1")
    ph = hoi(ht, s, p, nd, "goi_y_lo_trinh", "gợi ý môn đi")
    assert "[Học lại] Giải tích 1" in ph.noi_dung


def test_dong_y_xep_tkb_sau_goi_y(s, ht, nd):
    p = PhienChat()
    hoi(ht, s, p, nd, "goi_y_lo_trinh", "nên học gì")
    hoi(ht, s, p, nd, "khai_bao_thong_tin", "kỳ 2")
    ph = hoi(ht, s, p, nd, "xa_giao", "ok xếp đi")                   # ý định giả sai nhưng câu trả lời cho câu hỏi chờ vẫn được hiểu
    assert "Thời khóa biểu gợi ý" in ph.noi_dung and p.lop_chon
    p.cho_hoi = {"loai": "xac_nhan_tkb"}
    ph = hoi(ht, s, p, nd, "xa_giao", "thôi không cần")
    assert "Được nhé" in ph.noi_dung and p.cho_hoi is None


def test_mon_mo_ho_hoi_roi_chon_so(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "hoi_lop_mo", "giải tích có lớp không")
    assert "1. Giải tích 1" in ph.noi_dung and p.cho_hoi["loai"] == "chon_mon"
    ph = hoi(ht, s, p, nd, "xa_giao", "1")
    assert "Giải tích 1 (VJU2002)" in ph.noi_dung and "nhóm" in ph.noi_dung


def test_hoi_lop_mo_mon_khong_co_lop_ra_thong_bao(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "hoi_lop_mo", "PHI1002 có lớp không")
    assert "chưa thấy lớp mở" in ph.noi_dung or "kì thứ 2" in ph.noi_dung or "không có lớp" in ph.noi_dung


def _cap_trung(s):
    """Hai lớp của hai môn khác nhau (nhóm duy nhất trong môn) trùng lịch nhau."""
    lop = [l for l in s.scalars(select(LopHocPhan)) if l.ma_hoc_phan != "GDTC00"]
    dem = {}
    for l in lop:
        dem.setdefault((l.ma_hoc_phan, l.nhom), []).append(l)
    lop = [v[0] for v in dem.values() if len(v) == 1]
    for i, a in enumerate(lop):
        for b in lop[i + 1:]:
            if a.ma_hoc_phan != b.ma_hoc_phan and buoi_trung_nhau(a, b):
                return a, b
    pytest.skip("không có cặp lớp trùng")


def test_kiem_tra_trung_lich_co_giai_thich_va_goi_y_thay_the(s, ht, nd):
    a, b = _cap_trung(s)
    cau = f"{a.ma_hoc_phan} nhóm {a.nhom} và {b.ma_hoc_phan} nhóm {b.nhom} có trùng không"
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "kiem_tra_lich", cau)
    assert "Trùng lịch" in ph.noi_dung and set(p.lop_chon) == {a.ma_lop, b.ma_lop}
    ph2 = hoi(ht, s, p, nd, "hoi_ly_do", "vì sao")
    assert "Căn cứ" in ph2.noi_dung and "Trùng lịch" in ph2.noi_dung


def test_kiem_tra_thieu_nhom_thi_hoi_nhom(s, ht, nd):
    p = PhienChat()
    a, b = _cap_trung(s)
    # môn có nhiều nhóm mà người dùng không nói nhóm
    nhieu = next(m for m in {l.ma_hoc_phan for l in s.scalars(select(LopHocPhan))}
                 if m != "GDTC00" and len(list(s.scalars(select(LopHocPhan).where(LopHocPhan.ma_hoc_phan == m)))) > 1)
    ph = hoi(ht, s, p, nd, "kiem_tra_lich", f"{nhieu} và {a.ma_hoc_phan} nhóm {a.nhom} có trùng không")
    assert p.cho_hoi and p.cho_hoi["loai"] == "chon_nhom" and "nhóm nào" in ph.noi_dung


def test_kiem_tra_chua_du_hai_lop_thi_xin_them(s, ht, nd):
    a, _ = _cap_trung(s)
    ph = hoi(ht, s, PhienChat(), nd, "kiem_tra_lich", f"{a.ma_hoc_phan} nhóm {a.nhom} có trùng không")
    assert "ít nhất hai lớp" in ph.noi_dung


def test_khong_chac_thi_dua_lua_chon_roi_chon_so(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "goi_y_lo_trinh", "cái kia giúp mình", tin=0.4, phu=["xep_thoi_khoa_bieu", "hoi_lop_mo"])
    assert ph.can_hoi_lai and ph.y_dinh == "CAN_HOI_LAI" and len(ph.goi_y) == 3
    assert "Gợi ý môn học cho mình" in ph.noi_dung and "Xếp thời khóa biểu cho mình" in ph.noi_dung
    nhan = p.cho_hoi["nhan"]
    p.hoc_ky = 2
    ph = hoi(ht, s, p, nd, "xa_giao", str(nhan.index("Gợi ý môn học cho mình") + 1))     # chọn theo số thứ tự hiển thị
    assert "gợi ý theo lộ trình" in ph.noi_dung and p.cho_hoi["loai"] == "xac_nhan_tkb"


def test_hoi_lai_nhieu_lan_thi_khuyen_hoi_phong_dao_tao(s, ht, nd):
    p = PhienChat()
    for _ in range(3):
        ph = hoi(ht, s, p, nd, "goi_y_lo_trinh", "xyz", tin=0.3, phu=["hoi_lop_mo"])
    assert ph.chuyen_nguoi and "phòng đào tạo" in ph.noi_dung


def test_sua_loi_lam_lai_viec_cu_voi_thong_tin_moi(s, ht, nd):
    p = PhienChat()
    hoi(ht, s, p, nd, "goi_y_lo_trinh", "nên học gì")
    hoi(ht, s, p, nd, "khai_bao_thong_tin", "kỳ 2")
    ph = hoi(ht, s, p, nd, "sua_loi", "không phải, mình nói kỳ 4")
    assert p.hoc_ky == 4 and "cập nhật lại" in ph.noi_dung and "Học kỳ 4" in ph.noi_dung


def test_sua_loi_khong_co_thong_tin_thi_hoi_va_den_lan_hai_khuyen_phong_dao_tao(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "sua_loi", "sai rồi")
    assert not ph.chuyen_nguoi and len(ph.goi_y) == 4
    ph = hoi(ht, s, p, nd, "sua_loi", "không đúng")
    assert ph.chuyen_nguoi


def test_hoi_ly_do_goi_y_co_nguon_va_giai_thich_mon_khong_duoc_goi(s, ht, nd):
    p = PhienChat(hoc_ky=3, huong="SE")
    hoi(ht, s, p, nd, "goi_y_lo_trinh", "gợi ý đi")
    ph = hoi(ht, s, p, nd, "hoi_ly_do", "vì sao bạn gợi ý vậy")
    assert "Căn cứ" in ph.noi_dung and "Khung chương trình 152 TC" in ph.noi_dung
    ph = hoi(ht, s, p, nd, "hoi_ly_do", "tại sao không gợi ý học máy")                       # môn AI_DS, mình theo SE
    assert "khác hướng SE" in ph.noi_dung
    ph = hoi(ht, s, p, nd, "hoi_ly_do", "tại sao không gợi ý đồ án chuyên ngành")            # môn kỳ 6, đang kỳ 3
    assert "học kỳ 6" in ph.noi_dung


def test_hoi_ly_do_ve_mot_mon_sau_khi_xep_lich_van_giai_thich_mon_do(s, ht, nd):
    p = PhienChat(hoc_ky=3, mon_chua_dat=["VJU2002"])
    hoi(ht, s, p, nd, "goi_y_lo_trinh", "gợi ý đi")
    hoi(ht, s, p, nd, "xep_thoi_khoa_bieu", "xếp lịch giúp mình")
    ph = hoi(ht, s, p, nd, "hoi_ly_do", "tại sao lại gợi ý giải tích 1")
    assert "Học lại: Giải tích 1" in ph.noi_dung and "Căn cứ" in ph.noi_dung


def test_hoi_ly_do_khi_chua_co_gi_de_giai_thich(s, ht, nd):
    ph = hoi(ht, s, PhienChat(), nd, "hoi_ly_do", "vì sao")
    assert "chưa đưa ra" in ph.noi_dung


def test_thong_tin_mon_va_huong(s, ht, nd):
    ph = hoi(ht, s, PhienChat(), nd, "hoi_thong_tin_mon", "CSE3050 mấy tín chỉ")
    assert "Trí tuệ nhân tạo" in ph.noi_dung and "3 TC" in ph.noi_dung and "AI_DS" in ph.noi_dung
    ph = hoi(ht, s, PhienChat(), nd, "hoi_tu_chon", "hướng AI học những môn gì")
    assert "Trí tuệ nhân tạo" in ph.noi_dung and "★" in ph.noi_dung


def test_khoa_ngoai_pham_vi_khong_duoc_ghi_nhan(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "khai_bao_thong_tin", "mình khóa 2019 kỳ 3")
    assert p.khoa is None and p.hoc_ky == 3 and "2022–2025" in ph.noi_dung


def test_dang_ky_ho_thi_tu_choi_lich_su(s, ht, nd):
    ph = hoi(ht, s, PhienChat(), nd, "ngoai_pham_vi", "đăng ký giúp mình luôn đi")
    assert "không đăng ký thay" in ph.noi_dung


def test_nut_bam_nhanh_khong_can_mo_hinh(s, ht, nd):
    p = PhienChat(hoc_ky=2)
    nd.dat("xa_giao")                                              # mô hình sẽ đoán sai, nhưng nút bấm được ưu tiên
    ph = ht.tra_loi(s, p, "Gợi ý môn học cho mình")
    assert ph.y_dinh == "goi_y_lo_trinh" and "gợi ý theo lộ trình" in ph.noi_dung


# ---------------------------------------------------------------- an toàn dữ liệu và độ bền
def test_sinh_vien_ao_khong_ghi_vao_csdl(s):
    p = PhienChat(hoc_ky=4, mon_chua_dat=["VJU2002"])
    with sinh_vien_ao(s, p) as ma:
        assert s.get(SinhVienMau, ma).hoc_ky_hien_tai == 4
    assert s.scalar(select(SinhVienMau).where(SinhVienMau.ma == ma)) is None


def test_trang_thai_phien_luu_va_doc_lai(s, ht, nd):
    p = PhienChat()
    hoi(ht, s, p, nd, "khai_bao_thong_tin", "mình khóa 2024 kỳ 3 hướng AI")
    q = PhienChat.from_dict(p.to_dict())
    assert (q.khoa, q.hoc_ky, q.huong) == (2024, 3, "AI_DS")


@pytest.mark.parametrize("y", NHAN)
@pytest.mark.parametrize("cau", ["", "xyz", "giải tích 1", "CSE3050 nhóm 1 và XSTK", "kỳ 3 khóa 2024 hướng AI"])
def test_moi_y_dinh_deu_tra_loi_khong_loi(s, ht, nd, y, cau):
    ph = hoi(ht, s, PhienChat(), nd, y, cau)
    assert ph.noi_dung.strip()


def test_nam_hai_ky_mot_la_hoc_ky_ba(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "khai_bao_thong_tin", "mình năm 2 kỳ 1")
    assert p.hoc_ky == 3 and "học kỳ 3" in ph.noi_dung
    p = PhienChat()
    hoi(ht, s, p, nd, "khai_bao_thong_tin", "năm 3 kỳ 2")
    assert p.hoc_ky == 6
    p = PhienChat()
    hoi(ht, s, p, nd, "khai_bao_thong_tin", "năm 2 kỳ 4")          # kỳ 3–8 đã là số thứ tự chương trình, không đổi
    assert p.hoc_ky == 4
    p = PhienChat()
    hoi(ht, s, p, nd, "khai_bao_thong_tin", "mình học kỳ 1")        # không nhắc năm thì giữ nguyên
    assert p.hoc_ky == 1


def test_bao_chua_dat_mon_cua_ky_hien_tai_thi_nhac_kiem_tra_lai_hoc_ky(s, ht, nd):
    p = PhienChat(hoc_ky=1)
    ph = hoi(ht, s, p, nd, "khai_bao_mon_chua_dat", "mình rớt giải tích 1")
    assert "đang ở học kỳ 1" in ph.noi_dung
    p = PhienChat(hoc_ky=3)
    ph = hoi(ht, s, p, nd, "khai_bao_mon_chua_dat", "mình rớt giải tích 1")           # môn kỳ 1, đang kỳ 3: bình thường
    assert "đang ở học kỳ" not in ph.noi_dung
    p = PhienChat(mon_chua_dat=["VJU2002"])
    hoi(ht, s, p, nd, "khai_bao_thong_tin", "kỳ 1")
    ph = hoi(ht, s, p, nd, "goi_y_lo_trinh", "gợi ý đi")
    assert "chưa đúng" in ph.noi_dung


def test_tra_loi_nam_ky_khi_bot_dang_hoi_ky_cung_duoc_doi_dung(s, ht, nd):
    p = PhienChat()
    hoi(ht, s, p, nd, "goi_y_lo_trinh", "nên học gì")
    ph = hoi(ht, s, p, nd, "khai_bao_thong_tin", "năm 2 kỳ 1")
    assert p.hoc_ky == 3 and "là học kỳ 3" in ph.noi_dung and "Học kỳ 3 – gợi ý" in ph.noi_dung


# ---------------------------------------------------------------- vá sau lần đọc hội thoại thật số 2
def test_dong_y_ngan_khong_bi_coi_la_sua_loi(s, ht, nd):
    p = PhienChat(khoa=2023, hoc_ky=5)
    ph = hoi(ht, s, p, nd, "sua_loi", "đúng rồi")
    assert "xin lỗi" not in ph.noi_dung.lower() and "học kỳ 5" in ph.noi_dung
    assert p.so_lan_hieu_sai == 0


def test_do_tin_cay_thap_van_luu_thong_tin_khoa_ky(s, ht, nd):
    p = PhienChat()
    hoi(ht, s, p, nd, "xa_giao", "mình là khóa 2023")
    ph = hoi(ht, s, p, nd, "xa_giao", "tôi muốn đăng ký môn học cho kỳ 1 năm 3", tin=0.2,
             phu=["khai_bao_thong_tin", "goi_y_lo_trinh", "hoi_lop_mo"])
    assert p.hoc_ky == 5 and p.khoa == 2023          # năm 3 kỳ 1 = HK5, không bị mất
    assert "Học kỳ 5" in ph.noi_dung                  # và được tư vấn luôn, không hỏi lại từ đầu


def test_tom_tat_gon_chi_mot_dong_moi_khoi_tu_chon(s, ht, nd):
    p = PhienChat(khoa=2023, hoc_ky=5)
    ph = hoi(ht, s, p, nd, "goi_y_lo_trinh", "nên học gì")
    dong_tu_chon = [d for d in ph.noi_dung.split("\n") if d.startswith("- ")]
    assert len(dong_tu_chon) <= 6 and "TC bắt buộc" in ph.noi_dung


def test_tkb_bac_uu_tien_mon_bat_buoc_khong_bi_nhuong_cho_tu_chon(s):
    from backend.tu_van.tu_van import tu_van, xep_thoi_khoa_bieu
    with sinh_vien_ao(s, PhienChat(khoa=2023, hoc_ky=5)) as ma:
        kq = tu_van(s, ma)
        uu = {l.ma_hoc_phan: l.muc_uu_tien for l in kq.loi_khuyen}
        ds = [l.ma_hoc_phan for l in kq.loi_khuyen]
        khong_xep = {m["ma_hoc_phan"] for m in xep_thoi_khoa_bieu(s, ds, uu).mon_khong_xep}
        khong_xep_cu = {m["ma_hoc_phan"] for m in xep_thoi_khoa_bieu(s, ds).mon_khong_xep}
    bb = {m for m in ds if uu[m] <= 4}                 # mọi bậc trừ tự chọn
    assert (khong_xep & bb) <= (khong_xep_cu & bb)     # không bao giờ tệ hơn cách xếp cũ ở các môn bắt buộc


# ---------------------------------------------------------------- vá sau lần đọc giao diện web (số 3)
def test_nhan_so_tin_chi_va_goi_y_du_tc_khi_do_tin_cay_thap(s, ht, nd):
    p = PhienChat(khoa=2023, hoc_ky=4)
    ph = hoi(ht, s, p, nd, "xa_giao", "tôi muốn đăng ký khoảng 20 tín chỉ kì này bạn gợi ý được không?", tin=0.2,
             phu=["hoi_ly_do", "khai_bao_thong_tin"])
    assert p.tc_muon == 20 and "Về số tín chỉ" in ph.noi_dung and ph.y_dinh == "goi_y_lo_trinh"
    assert not ph.can_hoi_lai


def test_tin_chi_it_hon_bat_buoc_thi_noi_ro_khong_ep(s, ht, nd):
    p = PhienChat(khoa=2023, hoc_ky=5)
    ph = hoi(ht, s, p, nd, "goi_y_lo_trinh", "kỳ này mình chỉ muốn học 10 tín chỉ thôi")
    assert "bắt buộc theo lộ trình đã" in ph.noi_dung and "không giới hạn" in ph.noi_dung


def test_menu_hoi_lai_luon_du_3_lua_chon(s, ht, nd):
    p = PhienChat()
    ph = hoi(ht, s, p, nd, "hoi_ly_do", "ờ thì cái đó đó", tin=0.2, phu=["hoi_ly_do"])
    assert ph.can_hoi_lai and len(ph.goi_y) == 3


def test_giai_thich_khong_lap_va_dien_dat_lai_thong_bao_khong_lop(s, ht, nd):
    p = PhienChat(khoa=2023, hoc_ky=4)
    hoi(ht, s, p, nd, "goi_y_lo_trinh", "gợi ý kỳ 4")
    ph = hoi(ht, s, p, nd, "hoi_ly_do", "tại sao gợi ý vậy")
    assert ph.noi_dung.count("kì thứ 2") <= 1 and "do đó là học phần" not in ph.noi_dung


def test_tkb_gop_cac_mon_cung_ly_do_chua_xep_duoc(s, ht, nd):
    p = PhienChat(khoa=2023, hoc_ky=4)
    hoi(ht, s, p, nd, "goi_y_lo_trinh", "gợi ý kỳ 4")
    ph = hoi(ht, s, p, nd, "xep_thoi_khoa_bieu", "xếp thời khóa biểu cho mình")
    assert ph.noi_dung.count("kì thứ 2") <= 1


def test_khai_huong_iot_roi_goi_y_thi_cau_tra_loi_co_doi(s, ht, nd):
    p = PhienChat(khoa=2023, hoc_ky=5)
    nd.dat("goi_y_lo_trinh")
    truoc = ht.tra_loi(s, p, "gợi ý môn học giúp mình nhé").noi_dung
    p.huong = "IOT"
    sau = ht.tra_loi(s, p, "gợi ý môn học giúp mình nhé").noi_dung
    assert "Lưu ý về hướng IOT" in sau and "hướng" not in truoc
    m2 = next(d for d in sau.split("\n") if d.startswith("- M2"))
    assert m2.index("Thí nghiệm trong KH&KT 1 (2 TC, đúng hướng IOT)") < m2.index("Mô phỏng toán học (2 TC)")
