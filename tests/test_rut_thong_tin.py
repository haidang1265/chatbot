"""Kiểm thử bộ rút thông tin: (1) các ca viết tay, (2) sinh lại câu từ mẫu câu NLU với giá trị điền đã biết rồi so sánh."""
import random
import sys
from pathlib import Path

import pytest

from backend.hieu_cau.rut_thong_tin import TuDien, chuan_hoa, rut_thong_tin

GOC = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def td():
    return TuDien.tu_xlsx(str(GOC / "data/BCSE_du_lieu.xlsx"))


def ma(tt):
    return [m.ma_hoc_phan for m in tt.mon]


# ---------------------------------------------------------------- ca viết tay
def test_chuan_hoa_bo_dau_va_ky_hieu():
    assert chuan_hoa("Triết học Mác – Lênin") == "triet hoc mac lenin"
    assert chuan_hoa("Đại số  tuyến-tính!") == "dai so tuyen tinh"


def test_mon_theo_ma_ten_viet_tat_va_khong_dau(td):
    assert ma(rut_thong_tin("CSE3050 có lớp không", td)) == ["CSE3050"]
    assert ma(rut_thong_tin("cse 3050 co lop khong", td)) == ["CSE3050"]
    assert ma(rut_thong_tin("mình qua XSTK rồi", td)) == ["CSE3004"]
    assert ma(rut_thong_tin("CTDL mấy tín", td)) == ["CSE3034"]
    assert ma(rut_thong_tin("minh rot toan roi rac", td)) == ["CSE3003"]


def test_ten_dai_thang_ten_ngan_hon(td):
    # "học máy" là con của "học máy trong kinh tế và tài chính": phải ra môn dài, không ra 2 môn
    assert ma(rut_thong_tin("mình học xong học máy trong kinh tế và tài chính", td)) == ["CSE3067"]
    assert ma(rut_thong_tin("mình học xong học máy", td)) == ["CSE3057"]


def test_giai_tich_co_so_la_chinh_xac_con_khong_so_la_mo_ho(td):
    tt = rut_thong_tin("mình rớt giải tích 1 và Giải tích 2", td)
    assert ma(tt) == ["VJU2002", "CSE3001"] and all(m.do_chac == "chinh_xac" for m in tt.mon)
    tt = rut_thong_tin("giải tích có mở lớp không", td)
    assert tt.mon[0].do_chac == "mo_ho" and set(tt.mon[0].ung_vien) == {"VJU2002", "CSE3001"}
    assert tt.ma_chac_chan() == [] and len(tt.mo_ho()) == 1          # bot phải hỏi lại, không đoán


def test_nhom_di_kem_mon(td):
    tt = rut_thong_tin("Giải tích 1 nhóm 2 và vật lý 1 nhóm 1 có trùng không", td)
    assert [(m.ma_hoc_phan, m.nhom) for m in tt.mon] == [("VJU2002", "2"), ("VJU2005", "1")]
    assert rut_thong_tin("nhóm 3 thì sao", td).nhom_roi == ["3"]


def test_hoc_ky_khoa_nam(td):
    tt = rut_thong_tin("mk hoc nam 2 ky 3 k2023", td)
    assert (tt.hoc_ky, tt.khoa, tt.nam) == (3, 2023, 2)
    assert rut_thong_tin("em học khóa 2024 học kỳ 5", td).khoa == 2024
    assert rut_thong_tin("nhập học năm 2025, năm nhất", td).nam == 1
    assert rut_thong_tin("sinh viên năm ba", td).nam == 3
    assert rut_thong_tin("kì này mình nên học gì", td).hoc_ky is None        # "kì này" không có số


def test_ma_mon_khong_bi_doc_thanh_khoa(td):
    tt = rut_thong_tin("CSE3050 và VJU2002", td)
    assert tt.khoa is None and ma(tt) == ["CSE3050", "VJU2002"]


def test_ngoai_pham_vi_duoc_ghi_canh_bao(td):
    tt = rut_thong_tin("mình học khóa 2019 kỳ 12", td)
    assert (tt.khoa, tt.hoc_ky) == (2019, 12) and len(tt.canh_bao) == 2
    tt = rut_thong_tin("cse9999 có lớp không", td)
    assert tt.ma_la == ["CSE9999"] and tt.mon == []


def test_ma_lop_the_chat_pes_quy_ve_gdtc(td):
    tt = rut_thong_tin("mình chọn PES1003 nhóm 3", td)
    assert [(m.ma_hoc_phan, m.nhom, m.do_chac) for m in tt.mon] == [("GDTC00", "3", "gan_dung")]


def test_huong_va_cac_tu_de_nham(td):
    assert rut_thong_tin("mình theo hướng AI", td).huong == "AI_DS"
    assert rut_thong_tin("mình học AI", td).huong == "AI_DS"                       # viết HOA nên nhận
    assert rut_thong_tin("ai biết không", td).huong is None                      # "ai" = who
    assert rut_thong_tin("mình se hoc ky 3", td).huong is None                   # "se" = sẽ
    assert rut_thong_tin("mình chọn hướng se", td).huong == "SE"                  # có dấu hiệu "hướng"
    assert rut_thong_tin("so sánh hướng SE và hướng IoT", td).huong_ds == ["SE", "IOT"]


def test_cong_nghe_tai_chinh_la_huong_hay_la_mon(td):
    t1 = rut_thong_tin("mình theo hướng công nghệ tài chính", td)
    assert t1.huong == "FINTECH" and t1.mon == []
    t2 = rut_thong_tin("công nghệ tài chính mấy tín chỉ", td)
    assert ma(t2) == ["CSE3042"] and t2.huong is None


def test_tri_tue_nhan_tao_la_huong_hay_la_mon(td):
    assert rut_thong_tin("mình chọn hướng trí tuệ nhân tạo", td).huong == "AI_DS"
    t = rut_thong_tin("trí tuệ nhân tạo học kỳ mấy", td)
    assert ma(t) == ["CSE3050"] and t.huong is None


def test_go_sai_chinh_ta_nhe_la_gan_dung(td):
    tt = rut_thong_tin("xac xuat thong ke co lop khong", td)
    assert ma(tt) == ["CSE3004"] and tt.mon[0].do_chac == "gan_dung"
    tt = rut_thong_tin("mình học đại số tuyến tính 1", td)         # chỉ có "…tuyến tính 2" trong chương trình
    assert ma(tt) == ["VJU2030"] and tt.mon[0].do_chac == "gan_dung"


def test_cau_khong_co_thong_tin_thi_trong(td):
    for c in ["xin chào", "cảm ơn bạn", "hôm nay thời tiết thế nào", ""]:
        assert rut_thong_tin(c, td).trong(), c


# ---------------------------------------------------------------- sinh lại câu từ mẫu NLU, biết trước đáp án
MON_MA = {
    "Giải tích 1": "VJU2002", "giải tích 2": "CSE3001", "xác suất thống kê": "CSE3004", "XSTK": "CSE3004",
    "Toán rời rạc": "CSE3003", "cấu trúc dữ liệu": "CSE3034", "CTDL": "CSE3034", "kiến trúc máy tính": "CSE3032",
    "mạng máy tính": "CSE3030", "khoa học dữ liệu": "CSE3040", "trí tuệ nhân tạo": "CSE3050", "CSE3050": "CSE3050",
    "lập trình nâng cao": "CSE3010", "nhập môn lập trình": "AET2014", "vật lý 1": "VJU2005",
    "đại số tuyến tính": "VJU2030", "tiếng Anh B1": "FLF1107", "triết học Mác Lênin": "PHI1006", "học máy": "CSE3057",
    "điện toán đám mây": "CSE3059", "công nghệ phần mềm": "CSE3041", "cơ sở dữ liệu": "CSE3012",
    "hệ điều hành": "CSE3033", "thiết kế luận lý số": "CSE3036", "AET2014": "AET2014",
    "tư tưởng Hồ Chí Minh": "POL1001", "phát triển ứng dụng web": "CSE3052", "an ninh thông tin": "CSE3031",
    "thị giác máy tính": "CSE3062", "kinh tế lượng": "INE1052",
}
HUONG_MA = {"AI": "AI_DS", "trí tuệ nhân tạo": "AI_DS", "SE": "SE", "kỹ thuật phần mềm": "SE", "IoT": "IOT",
            "vi mạch": "IC", "fintech": "FINTECH", "công nghệ tài chính": "FINTECH"}


def _sinh(mau, nlu, rng):
    """Điền chỗ trống như tao_y_dinh.dien nhưng ghi lại giá trị đã điền."""
    thuc = {"mon": [], "hk": None, "khoa": None, "nam": None, "huong": None}
    while "{mon}" in mau:
        m = rng.choice([x for x in nlu.MON if x not in thuc["mon"]])
        thuc["mon"].append(m)
        mau = mau.replace("{mon}", m, 1)
    if "{hk}" in mau:
        thuc["hk"] = rng.randint(1, 8)
        mau = mau.replace("{hk}", str(thuc["hk"]))
    if "{khoa}" in mau:
        thuc["khoa"] = int(rng.choice(nlu.KHOA))
        mau = mau.replace("{khoa}", str(thuc["khoa"]))
    if "{nam}" in mau:
        thuc["nam"] = rng.randint(1, 4)
        mau = mau.replace("{nam}", str(thuc["nam"]))
    if "{huong}" in mau:
        thuc["huong"] = rng.choice(nlu.HUONG)
        mau = mau.replace("{huong}", thuc["huong"])
    return mau, thuc


def test_tren_cau_sinh_tu_mau_nlu(td):
    nlu_dir = GOC / "nlu"
    if not (nlu_dir / "tao_y_dinh.py").exists():
        pytest.skip("không có nlu/tao_y_dinh.py")
    sys.path.insert(0, str(nlu_dir))
    try:
        import tao_y_dinh as nlu
    finally:
        sys.path.remove(str(nlu_dir))
    rng = random.Random(7)
    sai, tong = [], 0
    for y_dinh, ds_mau in nlu.MAU.items():
        for mau in ds_mau:
            for kieu in ("chuan", "khong_dau", "viet_tat"):
                cau, thuc = _sinh(mau, nlu, rng)
                if kieu == "khong_dau":
                    cau = nlu.bo_dau(cau)
                elif kieu == "viet_tat":
                    cau = nlu.viet_tat(cau, rng)
                tt = rut_thong_tin(cau, td)
                tong += 1
                dung = (
                    ma(tt) == [MON_MA[m] for m in thuc["mon"]]
                    and tt.hoc_ky == thuc["hk"] and tt.khoa == thuc["khoa"] and tt.nam == thuc["nam"]
                    and tt.huong == (HUONG_MA[thuc["huong"]] if thuc["huong"] else None)
                )
                if not dung:
                    sai.append((cau, thuc, ma(tt), tt.hoc_ky, tt.khoa, tt.nam, tt.huong))
    ti_le = 1 - len(sai) / tong
    assert ti_le >= 0.97, f"{ti_le:.1%} đúng; ví dụ sai: {sai[:8]}"
