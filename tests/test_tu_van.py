import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from backend.du_lieu import load_data
from backend.tu_van.giai_thich import tra_loi_tu_van, viet_loi_khuyen
from backend.tu_van.luat import hop_le
from backend.du_lieu.models import Base, BuoiHoc, HocPhan, LopHocPhan, SinhVienMau, SinhVienMon
from backend.tu_van.tu_van import loi_khuyen, tu_van, xep_thoi_khoa_bieu


@pytest.fixture(scope="module")
def goc():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    with Session(e) as ses:
        load_data.nap_hoc_phan(ses)
        load_data.nap_lop_mo(ses)
        load_data.nap_mon_khong_lop(ses)
        load_data.nap_sinh_vien_mau(ses)
        ses.commit()
    return e


@pytest.fixture
def s(goc):
    with Session(goc) as ses:
        yield ses
        ses.rollback()


def theo_ma(ds, ma):
    return [x for x in ds if x.ma_hoc_phan == ma]


def ma_quy_tac(ds, ma_hp):
    return {x.ma_quy_tac for x in theo_ma(ds, ma_hp)}


# ---------------------------------------------------------------- dữ liệu sinh viên mẫu
def test_nap_8_sinh_vien_mau_co_nhan_mo_phong(s):
    sv = list(s.scalars(select(SinhVienMau)))
    assert len(sv) == 8 and all(x.mo_ta.startswith("[MÔ PHỎNG]") for x in sv)
    assert {x.trang_thai for x in s.scalars(select(SinhVienMon))} == {"dat", "chua_dat"}


def test_phan_lon_sinh_vien_o_ky_le(s):
    ky = [x.hoc_ky_hien_tai for x in s.scalars(select(SinhVienMau))]
    assert sum(k % 2 == 1 for k in ky) >= 6


# ---------------------------------------------------------------- từng tình huống
def test_tan_sinh_vien_ky_1_nhan_du_9_mon_bat_buoc(s):
    ds = loi_khuyen(s, "SV_MAU_02")
    bat_buoc = [x for x in ds if x.ma_quy_tac == "KN-03"]
    assert len(bat_buoc) == 9 and sum(x.tin_chi for x in bat_buoc) == 25
    assert not [x for x in ds if x.ma_quy_tac == "KN-04"]          # kỳ 1 chưa có môn tự chọn


def test_mon_chua_dat_duoc_uu_tien_hoc_lai_va_khong_chan_mon_sau(s):
    ds = loi_khuyen(s, "SV_MAU_03")
    assert ma_quy_tac(ds, "VJU2002") == {"KN-01"}                    # Giải tích 1 chưa đạt -> học lại
    assert ma_quy_tac(ds, "CSE3001") == {"KN-02"}                    # Giải tích 2 chưa học -> học bù, không bị chặn
    assert ds[0].ma_quy_tac == "KN-01"                               # học lại đứng đầu


def test_mon_ky_chan_bao_khong_co_lop(s):
    ds = loi_khuyen(s, "SV_MAU_03")
    gt2 = theo_ma(ds, "CSE3001")[0]
    assert not gt2.lop_con_cho and "kì thứ 2" in gt2.thong_bao


def test_khuyen_nghi_hoc_truoc_la_loi_khuyen_mem(s):
    ds = loi_khuyen(s, "SV_MAU_04")                                 # chưa học AET2015 -> khuyến nghị trước Kiến trúc máy tính
    ktmt = theo_ma(ds, "CSE3032")[0]
    assert ktmt.bang_chung["khuyen_nghi_hoc_truoc"] == ["AET2015"]
    assert "không bắt buộc" in viet_loi_khuyen(ktmt)


def test_sinh_vien_cham_duoc_hoc_bu(s):
    ds = loi_khuyen(s, "SV_MAU_04")
    assert {x.ma_hoc_phan for x in ds if x.ma_quy_tac == "KN-02"} == {"VJU2032", "AET2015", "VJU2006", "CSE3001", "CSE3011"}


def test_hai_mon_chua_dat_va_mon_chua_hoc(s):
    ds = loi_khuyen(s, "SV_MAU_06")
    assert ma_quy_tac(ds, "CSE3004") == {"KN-01"} and ma_quy_tac(ds, "CSE3034") == {"KN-01"}
    assert ma_quy_tac(ds, "CSE3041") == {"KN-02"}


def test_tu_chon_theo_huong_va_theo_tin_chi_con_thieu(s):
    ds = loi_khuyen(s, "SV_MAU_07")                                 # hướng IOT, M5 đã có 11/21, M2 và M3 đã đủ
    tu_chon = [x for x in ds if x.ma_quy_tac == "KN-04"]
    assert {x.bang_chung["khoi"] for x in tu_chon} == {"M5"}
    assert all(x.bang_chung["tc_con_thieu"] == 10 and x.bang_chung["tc_da_co"] == 11 for x in tu_chon)
    assert {"CSE3069", "CSE3070"} <= {x.ma_hoc_phan for x in tu_chon}   # mon IOT có lớp được chọn
    assert sum(x.tin_chi for x in tu_chon) <= 12 + 3                 # không gợi ý quá nhiều trong một kỳ


def test_sinh_vien_co_huong_chi_duoc_goi_y_mon_cung_huong(s):
    ds = [x for x in loi_khuyen(s, "SV_MAU_06") if x.ma_quy_tac == "KN-04"]     # hướng SE, kỳ 5
    assert ds and all(x.bang_chung["khoi"] != "M5" or "SE" in x.bang_chung["huong_mon"] or not x.bang_chung["huong_mon"]
                      for x in ds)
    assert any(x.bang_chung["loc_theo_huong"] for x in ds if x.bang_chung["khoi"] == "M5")


def test_khoi_tu_chon_da_du_thi_khong_goi_y(s):
    ds = loi_khuyen(s, "SV_MAU_05")                                 # M2 và M3 đã đủ, kỳ 5 mới mở M5
    assert {x.bang_chung["khoi"] for x in ds if x.ma_quy_tac == "KN-04"} == {"M5"}


def test_ky_chan_phan_lon_mon_khong_co_lop(s):
    kq = tu_van(s, "SV_MAU_08")                                     # kỳ 2
    co_lop = [x for x in kq.loi_khuyen if x.lop_con_cho]
    khong_lop = [x for x in kq.loi_khuyen if not x.lop_con_cho]
    assert len(khong_lop) > len(co_lop)
    assert all("kì thứ 2" in x.thong_bao or "kỳ hè" in x.thong_bao for x in khong_lop)
    assert theo_ma(kq.loi_khuyen, "VJU2005")[0].ma_quy_tac == "KN-01"    # vẫn học lại được Vật lý 1 vì có lớp


def test_dieu_kien_tot_nghiep_goi_y_voi_nguoi_chua_dat(s):
    ds = loi_khuyen(s, "SV_MAU_03")
    gdqp = theo_ma(ds, "GDQPAN00")[0]
    assert gdqp.ma_quy_tac == "KN-05" and gdqp.bang_chung["da_qua_khung"] is True
    assert not theo_ma(loi_khuyen(s, "SV_MAU_05"), "GDTC00")         # đã đạt thì không gợi ý


# ---------------------------------------------------------------- yêu cầu chung cho cả 8 sinh viên
SV_IDS = [f"SV_MAU_0{i}" for i in range(1, 9)]


@pytest.mark.parametrize("ma", SV_IDS)
def test_moi_loi_khuyen_day_du_va_khong_lap_mon(s, ma):
    ds = loi_khuyen(s, ma)
    assert all(x.day_du() for x in ds)
    assert all(len(viet_loi_khuyen(x)) > 20 for x in ds)
    ma_mon = [x.ma_hoc_phan for x in ds]
    assert len(ma_mon) == len(set(ma_mon))
    dat = {m.ma_hoc_phan for m in s.scalars(select(SinhVienMon).where(SinhVienMon.ma_sv == ma, SinhVienMon.trang_thai == "dat"))}
    assert not (set(ma_mon) & dat)                                   # không gợi ý môn đã đạt


@pytest.mark.parametrize("ma", SV_IDS)
def test_thoi_khoa_bieu_goi_y_luon_hop_le(s, ma):
    kq = tu_van(s, ma)
    assert hop_le(kq.tkb.kiem_tra)                                   # không trùng lịch, không lớp đầy
    mon = [s.get(LopHocPhan, m).ma_hoc_phan for m in kq.tkb.lop_da_xep]
    assert len([m for m in mon if m != "GDTC00"]) == len(set(m for m in mon if m != "GDTC00"))   # mỗi môn một lớp
    xep = set(mon)
    for kx in kq.tkb.mon_khong_xep:
        assert kx["chi_tiet"] and kx["ma_hoc_phan"] not in xep
    assert len(tra_loi_tu_van(s, kq)) > 50


# ---------------------------------------------------------------- bộ xếp thời khóa biểu
def them_lop(s, ma, ma_hp, buoi, si_so=60, da_dk=10):
    s.add(LopHocPhan(ma_lop=ma, ma_hoc_phan=ma_hp, nhom="9", thuc_hanh=False, si_so_toi_da=si_so, da_dang_ky=da_dk))
    s.flush()
    for thu, bd, kt in buoi:
        s.add(BuoiHoc(ma_lop=ma, thu=thu, tiet_bd=bd, tiet_kt=kt, phong="TEST", online=False))
    s.flush()


def test_xep_chon_lop_khong_trung_de_xep_duoc_nhieu_mon_nhat(s):
    # CSE3050 có 2 lớp giả: X1 trùng với môn B, X2 không trùng -> phải chọn X2 để xếp được cả hai môn
    s.query(LopHocPhan).filter(LopHocPhan.ma_hoc_phan.in_(["CSE3050", "CSE3055"])).delete(synchronize_session=False)
    them_lop(s, "X1", "CSE3050", [(3, 2, 3)])
    them_lop(s, "X2", "CSE3050", [(5, 2, 3)])
    them_lop(s, "Y1", "CSE3055", [(3, 2, 3)])
    tkb = xep_thoi_khoa_bieu(s, ["CSE3055", "CSE3050"])
    assert sorted(tkb.lop_da_xep) == ["X2", "Y1"] and not tkb.mon_khong_xep


def test_mon_bi_trung_het_lop_duoc_giai_thich(s):
    s.query(LopHocPhan).filter(LopHocPhan.ma_hoc_phan.in_(["CSE3050", "CSE3055"])).delete(synchronize_session=False)
    them_lop(s, "X1", "CSE3050", [(3, 2, 3)])
    them_lop(s, "Y1", "CSE3055", [(3, 3, 4)])
    tkb = xep_thoi_khoa_bieu(s, ["CSE3055", "CSE3050"])
    assert tkb.lop_da_xep == ["Y1"]                                  # CSE3055 ưu tiên hơn nên giữ lại
    assert tkb.mon_khong_xep[0]["ma_hoc_phan"] == "CSE3050" and tkb.mon_khong_xep[0]["ly_do"] == "trung_lich"
    assert "CSE3055" in tkb.mon_khong_xep[0]["chi_tiet"]


def test_lop_day_khong_duoc_xep(s):
    s.query(LopHocPhan).filter(LopHocPhan.ma_hoc_phan == "CSE3050").delete(synchronize_session=False)
    them_lop(s, "X1", "CSE3050", [(3, 2, 3)], si_so=60, da_dk=60)
    tkb = xep_thoi_khoa_bieu(s, ["CSE3050"])
    assert tkb.lop_da_xep == [] and tkb.mon_khong_xep[0]["ly_do"] == "het_cho"


# ---------------------------------------------------------------- câu chữ và cách hiển thị
def test_khong_con_loi_lap_tu_nen_nen(s):
    for ma in SV_IDS:
        assert "nên nên" not in tra_loi_tu_van(s, tu_van(s, ma))


def test_thong_bao_cho_sinh_vien_khong_lo_chi_tiet_noi_bo(s):
    kq = tu_van(s, "SV_MAU_03")                                     # kỳ 3: PHI1002 kỳ lẻ nhưng chưa có lớp trong dữ liệu
    cau = tra_loi_tu_van(s, kq)
    assert "cần kiểm tra lại dữ liệu" not in cau and "phòng đào tạo" in cau


def test_nhan_lop_gon_khong_co_nhan_khoa_va_cat_cut(s):
    from backend.tu_van.giai_thich import nhan_lop
    assert nhan_lop("AET2017", "1", "AET2017 1 (BSE+MJM20") == "AET2017, nhóm 1"
    assert nhan_lop("CSE3004", "3", "CSE3013 3 (ESCT2025)") == "CSE3004, nhóm 3; hệ thống đăng ký ghi mã CSE3013"
    assert nhan_lop("GDTC00", "3", "PES1003 3 (VJU2026) (TH)") == "PES1003, nhóm 3"
    for ma in SV_IDS:                                                # không lớp nào còn hiện nhãn khóa/ngành thô
        cau = tra_loi_tu_van(s, tu_van(s, ma))
        assert "(ESCT" not in cau and "(BCSE" not in cau and "(BICA" not in cau and "mã lớp" not in cau


def _them_sv(s, huong, hk, dat=()):
    """Sinh viên đã đạt mọi môn bắt buộc của các kỳ trước (như chatbot giả định), cộng thêm các môn trong dat."""
    dat = [*dat, *s.scalars(select(HocPhan.ma_hoc_phan).where(HocPhan.loai_mon == "bat_buoc", HocPhan.hoc_ky_khuyen_nghi < hk))]
    s.add(SinhVienMau(ma="SV_HUONG", khoa=2023, hoc_ky_hien_tai=hk, huong=huong))
    s.flush()
    for m in dat:
        s.add(SinhVienMon(ma_sv="SV_HUONG", ma_hoc_phan=m, trang_thai="dat"))
    s.flush()
    return "SV_HUONG"


def test_huong_chua_co_mon_o_ky_nay_thi_noi_ro_thay_vi_im_lang(s):
    """Lỗi người dùng gặp: khai hướng IOT ở kỳ 5, danh sách M5 không đổi mà bot không giải thích."""
    kq = tu_van(s, _them_sv(s, "IOT", 5))
    assert kq.ghi_chu_huong.startswith("Lưu ý về hướng IOT: các môn M5 ở trên là gợi ý chung")
    assert "từ học kỳ 7: Phát triển ứng dụng IoT (3 TC), Mạng cảm biến không dây (3 TC)" in kq.ghi_chu_huong
    assert "chỉ có 6 TC trong khối M5 (cần 21 TC)" in kq.ghi_chu_huong and "đang có lớp còn chỗ" in kq.ghi_chu_huong
    for l in s.scalars(select(LopHocPhan).where(LopHocPhan.ma_hoc_phan.in_(["CSE3069", "CSE3070"]))):
        l.da_dang_ky = l.si_so_toi_da
    s.flush()
    assert "còn chỗ" not in tu_van(s, "SV_HUONG").ghi_chu_huong                   # lớp đầy thì không rủ học sớm


@pytest.mark.parametrize("huong,hk,co,khong", [
    ("SE", 5, None, None), ("AI_DS", 6, None, None), (None, 5, None, None),        # lọc bình thường hoặc chưa khai hướng: không cần nói
    ("FINTECH", 5, "từ học kỳ 6", "chỉ có"), ("IC", 7, "hướng IC chỉ có 3 TC", "gợi ý chung"),
    ("IOT", 3, "khung chương trình xếp", "ở trên"),                                # kỳ 3 chưa liệt kê môn M5 nào nên không được nói "ở trên"
])
def test_ghi_chu_huong_theo_tinh_huong(s, huong, hk, co, khong):
    g = tu_van(s, _them_sv(s, huong, hk)).ghi_chu_huong
    assert (g is None) if co is None else (co in g and khong not in g)


def test_ghi_chu_huong_tat_khi_da_hoc_het_mon_cua_huong(s):
    assert tu_van(s, _them_sv(s, "IOT", 7, ["CSE3069", "CSE3070"])).ghi_chu_huong is None


def test_no_rat_nhieu_mon_van_xep_nhanh_va_khong_trung_lich(s):
    """Nợ mọi môn bắt buộc 6 kỳ: trước đây dò tổ hợp mất hàng phút và giữ khóa của máy chủ."""
    import time
    s.add(SinhVienMau(ma="SV_NO", khoa=2022, hoc_ky_hien_tai=7, huong="IOT"))
    s.flush()
    t0 = time.perf_counter()
    kq = tu_van(s, "SV_NO")
    assert time.perf_counter() - t0 < 10                              # máy yếu cũng phải xong; máy thường khoảng 1 giây
    assert len(kq.tkb.lop_da_xep) >= 8 and hop_le(kq.tkb.kiem_tra)
    assert all(m["chi_tiet"] and "với: ." not in m["chi_tiet"] for m in kq.tkb.mon_khong_xep)
