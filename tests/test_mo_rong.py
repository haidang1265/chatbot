"""Gemini trả lời mọi câu (có đối chiếu, không chặn cả câu), và 25 tình huống bot từng hiểu sai, tìm được khi rà ngày 27/12/2026."""
import json
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.gemini import agent as ag
from backend import hoi_thoai as h
from backend.gemini import viet_tra_loi as v
from backend.hoi_thoai import PhienChat
from backend.du_lieu.models import HocPhan, LopHocPhan
from backend.hieu_cau.rut_thong_tin import rut_thong_tin
from test_agent import tra
from test_cau_kho import bot, de_bai  # noqa: F401
from test_rieng_tu import khoi  # noqa: F401
from test_viet import HaiBuoc, viet

SV = "mình khóa 2023 kỳ 5 hướng SE"


# =============================================================== A. bot không được ghi sai mà không báo
@pytest.mark.parametrize("cau,ky", [("mình muốn đăng ký 6 tín chỉ học kỳ này", None), ("tôi muốn đăng ký 25 tín chỉ học kỳ này", None), ("đăng ký 5 môn", None),
                                    ("đăng ký kỳ 6", 6), ("đăng ký học kỳ 3", 3), ("mình học kỳ 4", 4)])
def test_dang_ky_n_tin_khong_phai_hoc_ky_n(bot, cau, ky):
    assert rut_thong_tin(cau, bot.td).hoc_ky == ky if "5 môn" not in cau else rut_thong_tin(cau, bot.td).hoc_ky is None


@pytest.mark.parametrize("cau,dat,chua", [
    ("mình không rớt giải tích 1", ["VJU2002"], []), ("mình chưa bị trượt môn giải tích 1", ["VJU2002"], []),
    ("mình qua hết rồi trừ giải tích 1", [], ["VJU2002"]), ("mình đạt hết ngoại trừ giải tích 1 và toán rời rạc", [], ["CSE3003", "VJU2002"]),
    ("mình học lại giải tích 1 rồi và đã qua", ["VJU2002"], []), ("mình rớt giải tích 1", [], ["VJU2002"]), ("mình đang học lại giải tích 1", [], ["VJU2002"]),
])
def test_ghi_dung_mon_dat_va_chua_dat(bot, cau, dat, chua):
    p, _ = bot(SV, cau)
    assert (sorted(p.mon_dat), sorted(p.mon_chua_dat)) == (dat, chua)


@pytest.mark.parametrize("cau", ["AI với SE hướng nào hợp với mình hơn", "bạn dùng AI gì", "so sánh hướng AI và IoT"])
def test_hoi_ve_huong_khong_bi_ghi_thanh_da_chon(bot, cau):
    assert bot(cau)[0].huong is None


# =============================================================== B. sửa lịch vừa xếp
def mon_trong_lich(bot, p):
    with Session(bot.engine) as s:
        return {s.get(LopHocPhan, m).ma_hoc_phan: s.get(LopHocPhan, m).nhom for m in p.lop_chon}


def test_bo_them_doi_nhom_giu_phan_con_lai_cua_lich(bot):
    goc = mon_trong_lich(bot, bot(SV, "xếp lịch đi")[0])
    p, ph = bot(SV, "xếp lịch đi", "bỏ môn Mô phỏng toán học ra khỏi lịch")
    assert "Mình đã bỏ Mô phỏng toán học" in ph.noi_dung and "AET2017" in goc and "AET2017" not in mon_trong_lich(bot, p) and len(p.lop_chon) >= len(goc) - 1
    p, ph = bot(SV, "xếp lịch đi", "thêm Trí tuệ nhân tạo vào lịch")
    assert "CSE3050" in mon_trong_lich(bot, p) and len(p.lop_chon) == len(goc) + 1
    p, ph = bot(SV, "xếp lịch đi", "chuyển lập trình nâng cao sang nhóm 1")
    assert goc["CSE3010"] == "2" and mon_trong_lich(bot, p)["CSE3010"] == "1"
    p, ph = bot(SV, "xếp lịch đi", "chuyển lập trình nâng cao sang nhóm 1", "xếp lịch tránh thứ 2")
    assert mon_trong_lich(bot, p)["CSE3010"] == "1"                                      # nhóm đã tự chọn được giữ ở lần xếp sau
    p, ph = bot(SV, "xếp lịch đi", "chuyển lập trình nâng cao sang nhóm 9")
    assert "không có nhóm 9" in ph.noi_dung and mon_trong_lich(bot, p) == goc


def test_sua_lich_them_cac_cach_noi_khac(bot):
    p, ph = bot(SV, "xếp lịch đi", "thay Mô phỏng toán học bằng Trí tuệ nhân tạo")
    assert "CSE3050" in mon_trong_lich(bot, p) and "AET2017" not in mon_trong_lich(bot, p)
    _, ph = bot(SV, "xếp lịch đi", "thay Mô phỏng toán học bằng Tương tác người và máy")
    assert "Mình đã thay Mô phỏng toán học bằng Tương tác người và máy" in ph.noi_dung
    assert "Mình đã" not in bot(SV, "xếp lịch đi", "bỏ Mô phỏng toán học có sao không")[1].noi_dung
    assert "POL1001" not in mon_trong_lich(bot, bot(SV, "xếp lịch đi", "không học Tư tưởng Hồ Chí Minh nữa")[0])
    assert "GDTC00" not in mon_trong_lich(bot, bot(SV, "xếp lịch đi", "bỏ thể dục đi")[0])
    _, ph = bot(SV, "xếp lịch đi", "mình muốn học thêm Giải tích 1 nhóm 2")
    assert "Thiết kế luận lý số không còn trong lịch" in ph.noi_dung and "có môn bắt buộc" in ph.noi_dung
    p, _ = bot(SV, "không muốn học môn nào vào thứ 7")
    assert p.tranh == [[7, 1, 16]] and p.lop_chon


@pytest.mark.parametrize("cau,ky", [("mình học hết năm 2 rồi, giờ học gì", 5), ("em là tân sinh viên khóa 2025 nên đăng ký gì ạ", 1)])
def test_suy_ra_hoc_ky(bot, cau, ky):
    p, ph = bot(cau)
    assert p.hoc_ky == ky and f"Học kỳ {ky} – gợi ý" in ph.noi_dung


def test_bo_mon_bat_buoc_thi_nhac(bot):
    assert "là môn bắt buộc" in bot(SV, "xếp lịch đi", "bỏ Khoa học dữ liệu khỏi lịch")[1].noi_dung


def test_phuong_an_khac_khac_that_va_khong_lap_lai(bot):
    a = bot(SV, "xếp lịch đi")[0].lop_chon
    b = bot(SV, "xếp lịch đi", "xếp lại phương án khác")[0].lop_chon
    c = bot(SV, "xếp lịch đi", "xếp lại phương án khác", "cho mình phương án khác nữa")[0].lop_chon
    assert len({tuple(sorted(x)) for x in (a, b, c)}) == 3 and len(b) == len(a)


def test_hoi_ve_lich_dang_xep(bot):
    for cau in ("tổng bao nhiêu tín", "lịch này học mấy ngày"):
        p, ph = bot(SV, "xếp lịch đi", cau)
        with Session(bot.engine) as s:
            tc = sum(s.get(HocPhan, m).so_tin_chi for m in mon_trong_lich(bot, p))
        assert f"tổng {tc} TC" in ph.noi_dung and "6 ngày một tuần" in ph.noi_dung


# =============================================================== C. gợi ý theo số tín chỉ
def test_25_tin_chon_mon_tu_chon_sat_muc_va_xep_duoc_that(bot):
    p, ph = bot("Mình khóa 2023, kỳ 5 nên học gì?", "tôi muốn đăng ký 25 tín chỉ học kỳ này")
    assert p.hoc_ky == 5 and "nằm ngoài khoảng" not in ph.noi_dung
    assert "tổng 25 TC" in ph.noi_dung and "không trùng lịch" in ph.noi_dung and "cao hơn nhiều so với lộ trình chuẩn" in ph.noi_dung
    p, _ = bot("Mình khóa 2023, kỳ 5 nên học gì?", "tôi muốn đăng ký 25 tín chỉ học kỳ này", "xếp lịch đi")
    with Session(bot.engine) as s:
        assert sum(s.get(HocPhan, m).so_tin_chi for m in mon_trong_lich(bot, p)) == 25


@pytest.mark.parametrize("ky,tc", [(k, t) for k in (1, 3, 5, 7) for t in (16, 20, 24)])
def test_goi_y_tin_chi_noi_xep_duoc_thi_xep_duoc(bot, ky, tc):
    _, ph = bot(f"mình học kỳ {ky} hướng AI", f"mình muốn học {tc} tín")
    m = re.search(r"tổng (\d+) TC\. Các môn này xếp được", ph.noi_dung)
    if m:
        p, _ = bot(f"mình học kỳ {ky} hướng AI", f"mình muốn học {tc} tín", "xếp lịch đi")
        with Session(bot.engine) as s:
            assert sum(s.get(HocPhan, x).so_tin_chi for x in mon_trong_lich(bot, p)) == int(m.group(1)) <= tc


# =============================================================== D. các câu từng trả lời lệch ý
@pytest.mark.parametrize("cac,co", [
    ((SV, "nên học gì", "môn đầu tiên học thứ mấy"), "Lập trình nâng cao"), (("Giải tích 1 còn lớp nào không", "nhóm nào còn nhiều chỗ nhất"), "Nhiều chỗ nhất là nhóm 2, còn 27 chỗ"),
    (("CSE3003 1 với VJU2002 2 có trùng không",), "không trùng lịch"), (("Trí tuệ nhân tạo học kỳ mấy",), "khung xếp từ học kỳ 5"),
    (("Trí tuệ nhân tạo cần học trước môn gì",), "không có môn tiên quyết bắt buộc"), (("học máy là gì",), "Học máy (CSE3057)"), (("gt1 con lop k",), "Giải tích 1 (VJU2002): kỳ này có"),
    ((SV, "kỳ sau học gì"), "kỳ sau là kỳ 6"), ((SV, "mình đã có 60 tín rồi"), "còn 92 TC"), ((SV, "mình còn thiếu bao nhiêu tín để ra trường"), "giả định"),
    (("mình sinh viên năm ba",), "kỳ 5 hay kỳ 6"), (("mình k68 kỳ 3",), "K68 ứng với năm nhập học nào"), (("môn CSE9999 là gì",), "không thấy mã CSE9999"),
    ((SV, "xếp lịch không có lớp trước 9 giờ"), "không ghi giờ đồng hồ"), ((SV, "lịch chỉ học 3 ngày một tuần"), "chưa xếp được theo số ngày"),
    (("mình muốn đăng ký 6 tín chỉ học kỳ này",), "kỳ mấy"), ((SV, "kỳ này nên học gì và giải tích 1 còn chỗ không"), "Giải tích 1 (VJU2002): kỳ này có 9 lớp"),
    (("thứ 7 có lớp nào của hướng AI không",), "hướng AI_DS"),
])
def test_tra_loi_dung_y(bot, cac, co):
    assert co in bot(*cac)[1].noi_dung


def test_khong_con_hieu_nham(bot):
    assert "học phí" not in bot(SV, "nên học gì", "môn đầu tiên học thứ mấy")[1].noi_dung
    assert "Học máy" not in bot(SV, "lịch này học mấy ngày")[1].noi_dung
    assert bot(SV, "nên học gì", "môn đó khó không")[1].y_dinh != "tu_choi_tkb" and bot(SV, "nên học gì", "thôi không")[1].y_dinh == "tu_choi_tkb"


def test_sang_mai_doi_thanh_thu_cua_ngay_mai(monkeypatch):
    class Ngay(h.datetime.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 27)                                                     # Chủ nhật
    monkeypatch.setattr(h.datetime, "date", Ngay)
    assert h._doi_ngay("sáng mai có lớp không") == "sáng thứ 2 có lớp không" and h._doi_ngay("hôm nay có lớp gì") == "chủ nhật có lớp gì"
    assert h._doi_ngay("sau này mai mốt") == "sau này mai mốt"


# =============================================================== E. Gemini trả lời mọi câu
@pytest.mark.parametrize("cau", ["mình chán học quá", "học phí bao nhiêu", "học máy khác học sâu chỗ nào", "bạn là ai", "một tín chỉ học bao nhiêu tiết", "what should I take in semester 5",
                                 "giá vàng hôm nay", "muốn làm lập trình viên game thì học môn gì", "vì sao"])
def test_cau_nao_gemini_cung_tra_loi_va_ghi_ro_nguon(tmp_path, monkeypatch, cau):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        g = HaiBuoc(tra("ngoai_pham_vi", chac=0.2), viet("Nói chung chuyện này khá phổ biến, bạn thử chia nhỏ việc ra theo từng tuần nhé.", "chung"))
        api.app.state.agent = api.app.state.ht.agent = ag.Agent(g, {})
        r = c.post("/chat", json={"cau": cau}).json()
        assert r["xin_gemini"] == cau
        k = c.post("/chat/gemini", json={"phien_id": r["phien_id"], "luot_id": r["luot_id"], "dong_y": True}).json()
        assert k["tra_loi"].startswith("Nói chung chuyện này") and k["tra_loi"].endswith(v.LUU_Y_CHUNG)


def test_gemini_hieu_ngu_canh_cac_cau_truoc(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        g = HaiBuoc(tra("ngoai_pham_vi"), viet("Học máy thường cần nền tảng xác suất và đại số tuyến tính.", "ca_hai"), viet("Nói chung bạn nên ôn đạo hàm trước.", "chung"))
        api.app.state.agent = api.app.state.ht.agent = ag.Agent(g, {})
        r = c.post("/chat", json={"cau": "học máy là gì, mail mình an@vnu.edu.vn"}).json()
        r = c.post("/chat", json={"cau": "thế môn đó có khó không", "phien_id": r["phien_id"]}).json()
        assert "học máy là gì" in r["xin_gemini_gan_day"]                                  # người dùng thấy trước các câu gửi kèm
        gui = {"phien_id": r["phien_id"], "dong_y": True}
        c.post("/chat/gemini", json={**gui, "luot_id": r["luot_id"]})
        assert "<cuoc_tro_chuyen>\nSinh viên: học máy là gì" in g.viet[0] and "an@vnu.edu.vn" not in g.viet[0]
        r = c.post("/chat", json={"cau": "vậy nên ôn gì trước", "phien_id": r["phien_id"]}).json()
        c.post("/chat/gemini", json={**gui, "luot_id": r["luot_id"]})
        assert "nền tảng xác suất và đại số" in g.viet[1]                                  # nhớ cả câu Gemini vừa trả lời


def test_khai_thong_tin_ma_bot_khong_hieu_thi_gemini_tra_loi_kem_nut_ghi_nho(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        g = HaiBuoc(tra("khai_bao_mon_chua_dat"), viet("Mình hiểu là bạn còn vướng vài môn, cứ từ từ gỡ từng môn một nhé.", "chung"))
        api.app.state.agent = api.app.state.ht.agent = ag.Agent(g, {})
        r = c.post("/chat", json={"cau": "môn nào dễ qua nhất"}).json()
        k = c.post("/chat/gemini", json={"phien_id": r["phien_id"], "luot_id": r["luot_id"], "dong_y": True}).json()
        assert "bạn bấm “Khai báo môn chưa đạt”" in k["tra_loi"] and k["goi_y"][0] == "Khai báo môn chưa đạt"
        assert c.get("/phien/" + r["phien_id"]).json()["bot_dang_nho"]["mon_chua_dat"] == []


@pytest.fixture(scope="module")
def de(bot):
    return de_bai(bot, "tôi muốn đăng ký 25 tín chỉ học kỳ này", "goi_y_lo_trinh", khoa=2023, hoc_ky=5)


@pytest.mark.parametrize("cau", [
    "Mức này cao hơn lộ trình chuẩn (14 TC).", "Các môn bắt buộc theo lộ trình (14 TC): Lập trình nâng cao, Khoa học dữ liệu.", "Bạn có 14 TC bắt buộc và cần thêm 11 TC tự chọn để đạt 25 TC.",
    "Thường thì 1 tín chỉ tương đương 15 tiết lý thuyết, nên 25 TC là khoảng 375 tiết.", "Nói chung mỗi TC cần 2–3 giờ tự học một tuần.", "Bạn nên thử cả Trí tuệ nhân tạo nếu thích hướng AI.",
    "Ở các trường khác, môn Toán cao cấp thường dạy trước.", "Học phí thì mình chưa có dữ liệu, bạn hỏi phòng đào tạo nhé.",
])
def test_kien_thuc_chung_va_loi_khuyen_khong_bi_chan(de, cau):
    assert v.loi_nang(de, cau) == []


@pytest.mark.parametrize("cau", [
    "Bạn nên học Blockchain ứng dụng (3 TC).", "Lập trình nâng cao có 5 TC.", "Lập trình nâng cao nhóm 1 học thứ 3 tiết 2–5.", "Trí tuệ nhân tạo nhóm 1 còn 40 chỗ.", "Khoa học dữ liệu kỳ này không có lớp.",
    "Trí tuệ nhân tạo nhóm 1 học phòng QG-GD9999.", "Bạn phải học xong Giải tích 1 thì mới được học Giải tích 2.", "Mình đã đăng ký giúp bạn rồi.",
])
def test_noi_sai_du_lieu_cua_truong_van_bi_bat(de, cau):
    assert v.loi_nang(de, cau)


def test_chi_luoc_dung_y_sai(de):
    dung = ["Mức 25 TC khá nặng so với lộ trình chuẩn của kỳ này.", "- Lập trình nâng cao (3 TC) là môn bắt buộc.", "- Bạn nên chừa thời gian tự học mỗi tuần."]
    noi, bo = v.luoc_y_sai(de, "\n".join([dung[0], "- Trí tuệ nhân tạo nhóm 1 còn 40 chỗ.", dung[1], "- Lập trình nâng cao nhóm 1 học thứ 3 tiết 2–5.", dung[2]]))
    assert noi == "\n".join(dung) and bo == 2
    assert "đã lược 2 ý" in v.luu_y(de, noi, "du_lieu", bo) and "375" in v.luu_y(de, "Khoảng 375 tiết học.", "ca_hai", 0)


def test_dau_ra_bo_duong_dan_va_ky_hieu_la():
    n, t = v.doc_dau_ra(json.dumps({"nguon": "chung", "tra_loi": "## Tóm tắt\n* xem [trang này](https://abc.xyz/a) nhé\n* hoặc https://bia.dat/x"}))
    assert n == "chung" and "http" not in t and t == "Tóm tắt\n- xem trang này nhé\n- hoặc"
    for sai in ('{"nguon": "la", "tra_loi": "a"}', '{"nguon": "chung", "tra_loi": " "}', "[]"):
        with pytest.raises(ValueError):
            v.doc_dau_ra(sai)


def test_nhan_dien_gui_kem_ngay_va_tong_tin_chi(de):
    assert "Hôm nay là" in de.du_lieu and "đã đạt 78 TC, còn 74 TC" in de.du_lieu
