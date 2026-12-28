"""Lịch do Gemini đề xuất: (A) máy kiểm và chốt, (B) phần chữ và xuống dòng, (C) qua API và nút "Dùng lịch này", (D) lưới trên giao diện."""
import json
import random
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.gemini import agent as ag
from backend.an_toan import bao_mat
from backend.gemini import lich_gemini as lg
from backend.gemini import viet_tra_loi as v
from backend.hoi_thoai import HoiThoai, PhienChat
from backend.du_lieu.models import LopHocPhan
from backend.hieu_cau.rut_thong_tin import chuan_hoa
from test_agent import tra
from test_ngoai_tuyen import phan_b, trinh_duyet  # noqa: F401
from test_rieng_tu import MA, khoi, may_chu_khoa  # noqa: F401
from test_viet import HaiBuoc, lam  # noqa: F401

XEP = "xếp thời khóa biểu giúp mình"
HO_SO = dict(khoa=2023, hoc_ky=3, huong="AI_DS")
TRUNG = [("VJU2002", "1"), ("CSE1004", "1")]


def ra(lich, noi="Mình đã xếp lịch theo yêu cầu của bạn.", nguon="du_lieu"):
    return json.dumps({"nguon": nguon, "tra_loi": noi, "lich": [{"mon": m, "nhom": n} for m, n in lich]}, ensure_ascii=False)


@pytest.fixture(scope="module")
def de(lam):  # noqa: F811
    return lam(XEP, "xep_thoi_khoa_bieu", **HO_SO)


def hai_lop_trung(de):
    ds = [l for ma in sorted(de.mon) for l in lg._cac_lop(de, ma) if l.con > 0]
    return next((a, b) for a in ds for b in ds if a.ma < b.ma and lg._trung(a.buoi, b.buoi))


def hop_le_bang_sql(ds_lop):
    with Session(bao_mat.mo_csdl_hoc_vu("sqlite:///chatbot.db")) as s:
        return bao_mat.kiem_chung_lop(s, [l.ma_lop for l in ds_lop])


# =============================================================== A. kiểm và chốt
def test_chi_cau_xep_lich_moi_xin_danh_sach_lop(lam, de):  # noqa: F811
    assert de.can_lich and not lam("Giải tích 1 còn lớp nào không?", "hoi_lop_mo", **HO_SO).can_lich
    can = lambda c, p=None: HoiThoai._can_lich(p or PhienChat(), chuan_hoa(c), "khac")
    assert all(can(c) for c in ("lịch như trên nhưng không có thực tập", "xếp lịch khoảng 24 tín cho mình", "có thể xếp lịch giúp mình không"))
    assert not any(can(c) for c in ("lịch thi khi nào có", "kiểm tra trùng lịch", "lộ trình kỳ 6", "Giải tích 1 còn lớp nào không", "thêm môn học máy"))
    assert can("thêm môn học máy", PhienChat(lich_cho=["x"])) and not can("học máy là môn gì", PhienChat(lich_cho=["x"]))


def test_trung_lich_bi_bat_va_goi_y_nhom_khac(de):
    a, b = hai_lop_trung(de)
    loi = " ".join(lg.kiem(de, [(a.ma, a.nhom), (b.ma, b.nhom)]))
    assert "trùng nhau" in loi and re.search(r"đổi .+ sang nhóm|phải bỏ một", loi)
    assert hop_le_bang_sql(lg.chot(de, [(a.ma, a.nhom), (b.ma, b.nhom)]).lop) == []


def test_mon_bia_nhom_bia_va_ma_the_chat(de):
    assert "không tồn tại" in lg.kiem(de, [("ABC1234", "1")])[0] and lg.chot(de, [("ABC1234", "1")]).lop == []
    assert "không có nhóm 99" in lg.kiem(de, [("VJU2002", "99")])[0]
    k = lg.chot(de, [("VJU2002", "99")])
    assert len(k.lop) == 1 and "nhóm không có thật" in k.chinh[0]
    chua_mo = next(m for m in de.mon if not de.mon[m]["lop"])
    k = lg.chot(de, [("CSE3045", "1"), (chua_mo, "1"), ("ABC1234", "1")])
    assert [l.ma for l in k.lop] == ["CSE3045"] and k.chinh == [f"Bỏ {de.mon[chua_mo]['ten']}: kỳ này chưa mở lớp.", "Bỏ một môn không có trong dữ liệu của trường."]
    ma, dau = lg._tim_mon(de, "PES1003")
    assert (ma, dau) == ("GDTC00", "PES1003")


def test_moi_de_xuat_ngau_nhien_deu_ra_lich_hop_le(lam):  # noqa: F811
    """4.000 đề xuất bừa (kể cả nhóm, môn không có thật, giờ cần tránh): lịch vẽ ra không bao giờ trùng, đầy hay rơi vào giờ tránh."""
    rd, so_chinh = random.Random(7), 0
    with Session(bao_mat.mo_csdl_hoc_vu("sqlite:///chatbot.db")) as s:
        for tranh in ([], [[2, 1, 10]], [[3, 1, 5], [5, 6, 10]]):
            de = lam(XEP, "xep_thoi_khoa_bieu", tranh=tranh, **HO_SO)
            mon = [m for m in de.mon if de.mon[m]["lop"]]
            for _ in range(1334):
                dx = [(m, rd.choice([*de.mon[m]["lop"], "88"])) for m in rd.sample(mon, rd.randint(1, 10))] + ([("XXX0000", "1")] if rd.random() < .1 else [])
                k = lg.chot(de, dx)
                assert bao_mat.kiem_chung_lop(s, [l.ma_lop for l in k.lop]) == []
                assert not any(lg._cham_gio_tranh(de, l) for l in k.lop) and len({l.ma for l in k.lop}) == len(k.lop)
                assert {l.ma for l in k.lop} <= {m for m, _ in dx}
                if not lg.kiem(de, dx):                          # đề xuất đúng thì giữ nguyên từng nhóm
                    assert k.chinh == [] and [(l.ma, l.nhom) for l in k.lop] == dx
                else:
                    so_chinh += 1
    assert so_chinh > 1000


def test_trung_thi_giu_mon_hoc_lai(lam):  # noqa: F811
    goc = lam(XEP, "xep_thoi_khoa_bieu", **HO_SO)
    cap = next((a, b) for m1 in sorted(goc.mon) for a in lg._cac_lop(goc, m1) for m2 in sorted(goc.mon) for b in lg._cac_lop(goc, m2)
               if m1 != m2 and len(lg._cac_lop(goc, m1)) == len(lg._cac_lop(goc, m2)) == 1 and a.con > 0 and b.con > 0 and lg._trung(a.buoi, b.buoi))
    de = lam(XEP, "xep_thoi_khoa_bieu", mon_chua_dat=[cap[1].ma], **HO_SO)
    k = lg.chot(de, [(cap[0].ma, cap[0].nhom), (cap[1].ma, cap[1].nhom)])
    assert [l.ma for l in k.lop] == [cap[1].ma] and k.chinh[0].startswith("Bỏ " + de.mon[cap[0].ma]["ten"])


# =============================================================== B. phần chữ
def test_dong_lich_dung_dang_giao_dien_ve_va_tong_tin_chi_do_may_cong(de):
    k = lg.chot(de, [("VJU2002", "2"), ("CSE3045", "1")])
    t = lg.viet(de, k, 24)
    dong = [d for d in t.split("\n") if d.startswith("- ")]
    assert len(dong) == 2 and all(re.fullmatch(r"- .+ \([A-Z0-9]+, nhóm \d+\): (?:thứ \d tiết \d+–\d+(?:; )?)+", d) for d in dong)
    tc = de.mon["VJU2002"]["tc"] + de.mon["CSE3045"]["tc"]
    assert f"Tổng: {tc} TC, 2 môn. Thấp hơn {24 - tc} TC" in t


def test_bo_phan_chu_trung_voi_luoi(de):
    k = lg.chot(de, [("VJU2002", "2")])
    t = lg.don_chu(de, "Mình đã bỏ môn bạn không muốn.\n- Giải tích 1 nhóm 2: thứ 5 tiết 3–5\nTổng cộng 24 tín chỉ. Bạn nhớ xem lại môn bắt buộc.", k)
    assert t == "Mình đã bỏ môn bạn không muốn.\nBạn nhớ xem lại môn bắt buộc."


@pytest.mark.parametrize("vao,co", [
    ("Bạn nên học: - Giải tích 1 (2 TC). - Toán rời rạc (3 TC). Tổng cộng 5 TC.", "Bạn nên học:\n- Giải tích 1 (2 TC).\n- Toán rời rạc (3 TC).\nTổng cộng 5 TC."),
    ("Các bước: 1. Xem lộ trình. 2. Chọn lớp.", "Các bước:\n1. Xem lộ trình.\n2. Chọn lớp."),
    ("Xác suất - Thống kê là môn bắt buộc.", "Xác suất - Thống kê là môn bắt buộc."),
    ("Môn này 3 TC. Bạn học được.", "Môn này 3 TC. Bạn học được."),
    ("- Môn A\n- Môn B", "- Môn A\n- Môn B")])
def test_xuong_dong_cho_danh_sach(vao, co):
    assert v._xuong_dong(vao) == co


def test_dau_ra_lich_sai_kieu_khong_lam_hong(de):
    doc = lambda d: lg.doc_dau_ra(json.dumps(d))
    assert doc({"nguon": "du_lieu", "tra_loi": "Chào bạn.", "lich": "x"})[2] == []
    assert doc({"nguon": "du_lieu", "tra_loi": "Chào bạn."})[2] == []
    assert doc({"nguon": "du_lieu", "tra_loi": "", "lich": [{"mon": "CSE3045", "nhom": 1}, 5, {"mon": 3}]})[2] == [("CSE3045", "1")]


# =============================================================== C. qua API
def chay(c, api, g, cau=XEP, phien_id=None, dau=None):
    api.app.state.agent = api.app.state.ht.agent = ag.Agent(g, ag.doc_kien_thuc("data/kien_thuc.json"))
    if phien_id is None:
        phien_id = c.post("/chat", json={"cau": "mình khóa 2023 kỳ 3 hướng AI"}).json()["phien_id"]
    r = c.post("/chat", json={"cau": cau, "phien_id": phien_id}, headers=dau).json()
    return r, c.post("/chat/gemini", json={"phien_id": phien_id, "luot_id": r["luot_id"], "dong_y": True}, headers=dau).json()


def nho(c, pid):
    return c.get(f"/phien/{pid}").json()["bot_dang_nho"]


def test_lich_dung_ngay_thi_ve_mot_luoi_va_chi_thay_khi_bam_nut(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        g = HaiBuoc(tra("xep_thoi_khoa_bieu"), ra([("VJU2002", "2"), ("CSE3045", "1")]))
        r, k = chay(c, api, g)
        cua_bot = nho(c, r["phien_id"])["lop_chon"]
        assert len(g.viet) == 1 and k["tra_loi"].count(lg.MO_DAU) == 1 and "Kết quả hệ thống đã tính" not in k["tra_loi"]
        assert k["goi_y"][:2] == ["Đăng ký lịch này", lg.CAU_DUNG_LICH] and cua_bot and cua_bot != ["VJU2002 2 (BCSE2026)", "CSE3045"]
        d = c.post("/chat", json={"cau": lg.CAU_DUNG_LICH, "phien_id": r["phien_id"]}).json()
        assert d["y_dinh"] == "dung_lich" and "2 môn" in d["tra_loi"] and d["xin_gemini"] is None
        assert nho(c, r["phien_id"])["lop_chon"] == ["VJU2002 2 (BCSE2026)", "CSE3045"]
        s = c.post("/chat", json={"cau": "bỏ Giải tích 1 khỏi lịch", "phien_id": r["phien_id"]}).json()       # sửa tiếp từ lịch vừa nhận
        assert nho(c, r["phien_id"])["lop_chon"] == ["CSE3045"], s["tra_loi"]
        lai = c.post("/chat", json={"cau": lg.CAU_DUNG_LICH, "phien_id": r["phien_id"]}).json()
        assert "Chưa có lịch nào của Gemini" in lai["tra_loi"]


def test_dong_y_voi_lich_cua_gemini_thi_mo_cua_so_dang_ky_dung_lich_do(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        r, _ = chay(c, api, HaiBuoc(tra("xep_thoi_khoa_bieu"), ra([("VJU2002", "2"), ("CSE3045", "1")])))
        d = c.post("/chat", json={"cau": "đồng ý", "phien_id": r["phien_id"]}).json()
        assert d["y_dinh"] == "hoi_dang_ky" and "So với lịch trước" in d["tra_loi"] and nho(c, r["phien_id"])["lop_chon"] == ["VJU2002 2 (BCSE2026)", "CSE3045"]


def test_trung_lich_thi_hoi_lai_mot_lan_roi_may_tu_chinh(tmp_path, monkeypatch, de):
    a, b = hai_lop_trung(de)
    trung = [(a.ma, a.nhom), (b.ma, b.nhom)]
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        g = HaiBuoc(tra("xep_thoi_khoa_bieu"), ra(trung), ra([(a.ma, a.nhom)]))
        k = chay(c, api, g)[1]
        assert len(g.viet) == 2 and "trùng nhau" in g.viet[1] and "Mình đã chỉnh" not in k["tra_loi"]
        g = HaiBuoc(tra("xep_thoi_khoa_bieu"), ra(trung))
        k = chay(c, api, g)[1]
        assert len(g.viet) == 2 and "Mình đã chỉnh đề xuất của Gemini" in k["tra_loi"] and "trùng lịch với" in k["tra_loi"]


def test_noi_da_xep_ma_khong_co_lop_dung_duoc_thi_hoi_lai_roi_bao_that(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        for lich in ([], [("ABC1234", "1")]):
            g = HaiBuoc(tra("xep_thoi_khoa_bieu"), ra(lich))
            k = chay(c, api, g)[1]
            assert len(g.viet) == 2 and lg.CAU_KHONG_CO_LICH in k["tra_loi"] and lg.MO_DAU not in k["tra_loi"] and lg.CAU_DUNG_LICH not in k["goi_y"]
        g = HaiBuoc(tra("xep_thoi_khoa_bieu"), ra([], "Bạn cho mình biết khoảng bao nhiêu tín chỉ nhé."))     # không cần lịch: trả lời chữ như thường
        k = chay(c, api, g)[1]
        assert len(g.viet) == 1 and lg.CAU_KHONG_CO_LICH not in k["tra_loi"]


def test_trang_thai_la_khong_lot_vao_lich_cho():
    assert bao_mat.lam_sach_trang_thai({"lich_cho": [1, None, "CSE3045"]})["lich_cho"] == ["CSE3045"]
    assert PhienChat.from_dict(bao_mat.lam_sach_trang_thai({"lich_cho": "x"})).lich_cho == []


def test_lop_day_hoac_trung_luc_bam_nut_thi_khong_nhan(de):
    a, b = hai_lop_trung(de)
    e = create_engine("sqlite://")
    with e.connect() as moi, sqlite3.connect("file:chatbot.db?mode=ro", uri=True) as cu:
        cu.backup(moi.connection.driver_connection)
        with Session(bind=moi) as s:
            p = PhienChat(lich_cho=[a.ma_lop, b.ma_lop], lop_chon=["CSE3045"])
            assert "không còn hợp lệ" in HoiThoai._dung_lich(None, s, p).noi_dung and p.lop_chon == ["CSE3045"]
            lop = s.get(LopHocPhan, a.ma_lop)
            lop.da_dang_ky = lop.si_so_toi_da
            s.flush()
            p = PhienChat(lich_cho=[a.ma_lop], lop_chon=["CSE3045"])
            assert "không còn hợp lệ" in HoiThoai._dung_lich(None, s, p).noi_dung and p.lop_chon == ["CSE3045"]


# =============================================================== D. giao diện
@phan_b
def test_luoi_hien_va_nut_dung_lich_bam_duoc(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    api.app.state.agent = api.app.state.ht.agent = ag.Agent(HaiBuoc(tra("xep_thoi_khoa_bieu"), ra([("VJU2002", "2"), ("CSE3045", "1")])), {})
    page = trinh_duyet.new_context().new_page()
    page.goto(f"{url}/#ma={MA}")
    page.wait_for_selector(".dau-trang")
    for cau in ("mình khóa 2023 kỳ 3 hướng AI", XEP):
        page.fill("#o", cau)
        page.press("#o", "Enter")
        page.wait_for_timeout(900)
    truoc = page.locator(".tkb").count()
    page.click("button.xin-gemini.gon")
    page.click(".xin-gemini button:has-text('Đồng ý gửi')")
    page.wait_for_selector(f".nd:has-text('{lg.MO_DAU[:20]}')")
    assert page.locator(".tkb").count() == truoc + 1 and "nhóm 2, tiết" in page.locator(".tkb").last.inner_text()
    page.click(f"button:has-text('{lg.CAU_DUNG_LICH}')")
    page.wait_for_selector(".nd:has-text('Mình đã ghi nhận lịch này')")
