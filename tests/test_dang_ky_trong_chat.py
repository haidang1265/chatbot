"""Đăng ký bằng câu chat: đúng cuộc trò chuyện thật ngày 28/12/2026, các cách nói khác, khóa chưa có khung, và danh sách lớp Gemini viết bằng chữ.
Nguyên tắc chung: chat chỉ xếp lịch, mở cửa sổ và tích sẵn; đăng ký chỉ có khi sinh viên bấm "Xác nhận đăng ký"."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.gemini import lich_gemini as lg
from backend.gemini import viet_tra_loi as v
from backend.hieu_cau.rut_thong_tin import chuan_hoa
from backend.hoi_thoai import NUT_DANG_KY, HoiThoai, PhienChat
from test_agent import tra
from test_cau_kho import bot  # noqa: F401
from test_lich_gemini import chay, ra
from test_rieng_tu import khoi  # noqa: F401
from test_viet import HaiBuoc, lam, viet  # noqa: F401

CUOC_THAT = ("tôi sinh viên năm 1 2026 tôi muốn đăng ký học", "kỳ 1", "đăng ký giúp tôi khoảng 24 tc cho kỳ 1 này nhé")


def test_cuoc_tro_chuyen_that_ra_lich_dung_roi_mo_cua_so(bot):  # noqa: F811
    p, ph = bot(*CUOC_THAT)
    assert ph.y_dinh == "xep_thoi_khoa_bieu" and NUT_DANG_KY in ph.goi_y and p.tc_muon == 24 and len(p.lop_chon) == 8
    assert "Tổng: 22 TC, 8 môn." in ph.noi_dung and "thấp hơn 2 TC" in ph.noi_dung and "không đăng ký thay bạn được" in ph.noi_dung
    p, ph = bot(*CUOC_THAT, "đăng ký ở cổng này đi")
    assert ph.y_dinh == "xin_dang_ky" and "tích sẵn 8 môn" in ph.noi_dung and "Xác nhận đăng ký" in ph.noi_dung


@pytest.mark.parametrize("cau", ["đăng ký ở cổng này đi", "đăng ký ở đây luôn", "đăng ký trên hệ thống này nhé", "mình muốn đăng ký môn học ở đây", "mở cửa sổ đăng ký",
                                 "mở trang đăng ký cho mình", "đăng ký tại đây", "đăng ký trên web này đi", "ok đăng ký đi", "đăng ký luôn", "tôi muốn đăng ký học ngay trên này"])
def test_noi_dang_ky_tai_day_thi_mo_cua_so_du_chua_co_lich(bot, cau):  # noqa: F811
    p, ph = bot(cau)
    assert ph.y_dinh == "xin_dang_ky" and not p.lop_chon and "đã đăng ký" not in ph.noi_dung


@pytest.mark.parametrize("cau", ["đăng ký ở đâu", "đăng ký môn học như thế nào", "cách đăng ký học phần", "làm sao để đăng ký", "đăng ký ở đây được không", "bạn đăng ký thay mình được không"])
def test_hoi_cach_dang_ky_thi_chi_dung_nut(bot, cau):  # noqa: F811
    _, ph = bot(cau)
    assert ph.y_dinh == "cach_dang_ky" and "Xác nhận đăng ký" in ph.noi_dung and "Đăng ký học phần" in ph.noi_dung


@pytest.mark.parametrize("cau", ["mình muốn đăng ký cho kỳ này", "nên đăng ký môn nào ở kỳ này", "mình muốn đăng ký 18 tín", "đăng ký môn nào thì tốt", "tư vấn giúp mình đăng ký môn",
                                 "nên đăng ký thế nào để ra trường sớm", "Giải tích 1 còn lớp nào không"])
def test_cau_xin_tu_van_khong_bi_mo_cua_so(bot, cau):  # noqa: F811
    assert bot(cau, hoc_ky=3)[1].y_dinh not in ("xin_dang_ky", "cach_dang_ky")


def test_nho_dang_ky_khi_chua_biet_ky_thi_hoi_ky_roi_lam_tiep(bot):  # noqa: F811
    _, ph = bot("đăng ký giúp mình khoảng 18 tín")
    assert "kỳ mấy" in ph.noi_dung
    p, ph = bot("đăng ký giúp mình khoảng 18 tín", "kỳ 3")
    assert ph.y_dinh == "xep_thoi_khoa_bieu" and p.tc_muon == 18 and p.lop_chon


def test_nho_dang_ky_dung_mot_lop_thi_tich_san_lop_do(bot):  # noqa: F811
    p, ph = bot("đăng ký giúp mình Toán rời rạc nhóm 1 luôn đi")
    assert ph.y_dinh == "xin_dang_ky" and len(p.lop_chon) == 1 and "thứ 3 tiết 2–5" in ph.noi_dung
    p, ph = bot("đăng ký giúp mình Toán rời rạc nhóm 99")
    assert ph.y_dinh == "cach_dang_ky" and not p.lop_chon and "không có nhóm 99" in ph.noi_dung
    p, _ = bot("mình kỳ 5", "xếp lịch đi")
    cu = list(p.lop_chon)
    p, ph = bot("mình kỳ 5", "xếp lịch đi", "đăng ký giúp mình Toán rời rạc nhóm 1")
    assert p.lop_chon == cu and "thứ 3 tiết 2–5" in ph.noi_dung              # đã có lịch thì không bị ghi đè


# =============================================================== khóa chưa có khung
def test_khoa_2026_duoc_nhac_o_moi_goi_y_va_khong_ap_khung(bot):  # noqa: F811
    p, ph = bot(*CUOC_THAT)
    assert p.khoa is None and p.khoa_khac == 2026 and "chưa có khung chương trình của khóa 2026" in ph.noi_dung
    assert "khóa 2026" in bot(CUOC_THAT[0], "kỳ 1", "gợi ý môn học cho mình")[1].noi_dung
    p, ph = bot(*CUOC_THAT, "mình khóa 2025", "xếp thời khóa biểu giúp mình")
    assert p.khoa == 2025 and p.khoa_khac is None and "2022–2025" not in ph.noi_dung


# =============================================================== Gemini
def _ds(de, trung: bool):
    """Danh sách bốn môn: có hoặc không có cặp trùng giờ, chọn bằng dữ liệu thật."""
    import itertools
    ma = ("PHI1006", "VJU2005", "VJU2002", "AET2014")
    cac = [[l for l in lg._cac_lop(de, m) if l.con > 0] for m in ma]
    for bo in itertools.product(*cac):
        if any(lg._trung(a.buoi, b.buoi) for a, b in itertools.combinations(bo, 2)) == trung:
            return "\n".join(f"- {de.mon[l.ma]['ten']} nhóm {l.nhom}" for l in bo), sum(de.mon[m]["tc"] for m in ma)
    raise AssertionError("không dựng được danh sách")


def test_danh_sach_chu_trung_gio_hoac_cong_sai_bi_bat(lam):  # noqa: F811
    de = lam("kỳ 1 học gì", "goi_y_lo_trinh", hoc_ky=1)
    tot, tc = _ds(de, False)
    xau, _ = _ds(de, True)
    dau = "Bạn có thể đăng ký các môn sau:\n"
    loi = lambda t: [l for l in v.loi_nang(de, t) if "danh sách" in l]
    assert loi(f"{dau}{tot}\nTổng cộng {tc} TC.") == []
    assert any("cộng lại là" in l for l in loi(f"{dau}{tot}\nTổng cộng {tc + 2} TC."))
    assert any(l.startswith(v.LOI_TRUNG_TRONG_DS) for l in loi(f"{dau}{xau}\nTổng cộng {tc} TC."))
    assert loi(f"{dau}{tot}\nTổng số tín chỉ bạn muốn là 24 TC.") == []
    assert loi(xau.replace("- ", "- Lớp ")) == []                              # chỉ liệt kê lớp để chọn, không nói đó là lịch


def test_gemini_van_viet_danh_sach_sai_thi_khong_con_trung_khi_hien(tmp_path, monkeypatch, lam):  # noqa: F811
    de = lam("kỳ 1 học gì", "goi_y_lo_trinh", hoc_ky=1)
    xau, tc = _ds(de, True)
    van = f"Bạn có thể đăng ký các môn sau nhé, đây là phương án mình thấy hợp với bạn:\n{xau}\nTổng cộng {tc + 5} TC."
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        pid = c.post("/chat", json={"cau": "mình khóa 2025 kỳ 1"}).json()["phien_id"]
        g = HaiBuoc(tra("goi_y_lo_trinh"), viet(van))
        _, k = chay(c, api, g, "kỳ này mình nên học gì", pid)
        phan_gemini = k["tra_loi"].split("Kết quả hệ thống đã tính")[0]
        assert len(g.viet) == 2 and f"{tc + 5} TC" not in phan_gemini and "khỏi danh sách của Gemini vì trùng giờ" in phan_gemini
        assert not [l for l in v.loi_nang(de, phan_gemini) if "danh sách" in l]


def test_nho_dang_ky_24_tin_qua_gemini_thi_ra_luoi_da_kiem_tra(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        pid = c.post("/chat", json={"cau": CUOC_THAT[0]}).json()["phien_id"]
        c.post("/chat", json={"cau": "kỳ 1", "phien_id": pid})
        g = HaiBuoc(tra("ngoai_pham_vi"), ra([("PHI1006", "1"), ("VJU2005", "1"), ("VJU2002", "1"), ("AET2014", "1")]))
        _, k = chay(c, api, g, CUOC_THAT[2], pid)
        assert lg.MO_DAU in k["tra_loi"] and re.search(r"Tổng: \d+ TC", k["tra_loi"]) and "chưa có khung chương trình của khóa 2026" in k["tra_loi"]
        d = c.post("/chat", json={"cau": "đăng ký ở cổng này đi", "phien_id": pid}).json()
        assert d["y_dinh"] == "hoi_dang_ky" and c.get("/dang-ky").status_code == 401         # nói khác gì rồi mới mở trang, chưa ghi gì


def test_gemini_biet_he_thong_co_dang_ky_va_khong_duoc_noi_da_dang_ky_xong(lam):  # noqa: F811
    assert "CÓ chức năng đăng ký" in v.CHI_DAN and "Xác nhận đăng ký" in v.CHI_DAN and "không bấm xác nhận thay" in v.CHI_DAN
    de = lam("đăng ký giúp mình", "ngoai_pham_vi", hoc_ky=1)
    assert "hứa đăng ký thay" in v.loi_nang(de, "Bạn đã đăng ký thành công 8 môn nhé.")
    assert v.loi_nang(de, "Bạn bấm “Đăng ký học phần” ở thanh bên, xem lại rồi tự bấm “Xác nhận đăng ký” nhé.") == []
    assert HoiThoai._can_lich(PhienChat(), chuan_hoa(CUOC_THAT[2]), "ngoai_pham_vi")


# =============================================================== lời trên giao diện
def test_khong_con_loi_mo_phong_hay_bao_sang_he_thong_khac():
    goc = Path(__file__).resolve().parents[1]
    for f in ("frontend/index.html", "frontend/dang-ky.js", "frontend/app.js", "backend/dang_ky/xuat_word.py", "data/kien_thuc.json"):
        t = (goc / f).read_text(encoding="utf-8").lower()
        assert not re.search(r"mô phỏng|chỉ tư vấn|chính thức trên hệ thống|hệ thống (?:đăng ký )?(?:chính thức )?của trường", t), f
    assert "Hệ thống đăng ký học cho sinh viên BCSE" in (goc / "frontend/index.html").read_text(encoding="utf-8")
