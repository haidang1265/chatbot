"""Đăng ký học phần: (A) tài khoản và quyền, (B) luật đăng ký, (C) tranh chỗ cuối, (D) quản trị, (E) khớp với bot, (F) phiếu kết quả, (G) giao diện."""
import hashlib
import io
import re
import sqlite3
import threading
import zipfile
from xml.dom import minidom
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend.an_toan import bao_mat
from backend.dang_ky import kho as k
from test_ngoai_tuyen import phan_b, sync_api, trinh_duyet  # noqa: F401
from test_rieng_tu import MA, khoi, may_chu_khoa  # noqa: F401

SV1, SV2, AD = ("sinhvien1", "12345"), ("sinhvien2", "12345"), ("admin", "12345")
YC = "yeu-cau-0001"


@pytest.fixture
def goc():
    return bao_mat.mo_csdl_hoc_vu("sqlite:///chatbot.db")


@pytest.fixture
def kho(tmp_path, goc):
    return k.KhoDangKy(tmp_path / "dk.db", goc)


@pytest.fixture
def c(tmp_path, monkeypatch):
    with TestClient(khoi(tmp_path, monkeypatch).app) as c:
        yield c


def vao(c, tk):
    return {"X-Dang-Nhap": c.post("/dang-nhap", json={"ten": tk[0], "mat_khau": tk[1]}).json()["ma"]}


def cap_trung(kho):
    ds = list(kho.lop.values())
    return next((a, b) for a in ds for b in ds if a.ma_hoc_phan != b.ma_hoc_phan and k._trung(a, b))


def con(kho, ma):
    return kho.tinh_trang(ma)["con"]


def xep(c, h=None, cau=("mình khóa 2023 kỳ 5 hướng AI", "xếp thời khóa biểu giúp mình")):
    pid = None
    for x in cau:
        r = c.post("/chat", json={"cau": x, "phien_id": pid}, headers=h or {}).json()
        pid = r["phien_id"]
    return pid, r


# =============================================================== A. tài khoản và quyền
def test_dang_nhap_va_mat_khau_khong_luu_chu_thuong(c, tmp_path):
    for tk, vai in ((SV1, "sinh_vien"), (SV2, "sinh_vien"), (AD, "admin")):
        d = c.post("/dang-nhap", json={"ten": tk[0].upper(), "mat_khau": tk[1]}).json()
        assert d["vai_tro"] == vai and c.get("/toi", headers={"X-Dang-Nhap": d["ma"]}).json()["nguoi"]["ten"] == tk[0]
    tep = b"".join(p.read_bytes() for p in tmp_path.glob("dang_ky.db*"))
    assert tep and not any(tk[1].encode() in tep for tk in (SV1, SV2, AD))
    h = {"X-Dang-Nhap": d["ma"]}
    assert c.post("/dang-xuat", headers=h).status_code == 200 and c.get("/toi", headers=h).json()["nguoi"] is None


def test_sai_mat_khau_nhieu_lan_thi_bi_chan_tam(c):
    ma = [c.post("/dang-nhap", json={"ten": "admin", "mat_khau": "sai"}).status_code for _ in range(7)]
    assert ma == [401] * 5 + [429] * 2 and c.post("/dang-nhap", json={"ten": "admin", "mat_khau": AD[1]}).status_code == 429
    assert c.post("/dang-nhap", json={"ten": SV1[0], "mat_khau": SV1[1]}).status_code == 200                          # tài khoản khác không bị ảnh hưởng
    a, b = (c.post("/dang-nhap", json={"ten": t, "mat_khau": "sai"}).json() for t in ("sinhvien2", "khong-co-ai"))
    assert a == b                                                                                                    # không lộ tên nào có thật


def test_quyen_tung_vai(c):
    sv, ad = vao(c, SV1), vao(c, AD)
    quan_tri = [("GET", "/quan-tri/lop", None), ("GET", "/quan-tri/dang-ky", None), ("GET", "/quan-tri/thao-tac", None), ("POST", "/quan-tri/dot", {"mo": False}),
                ("POST", "/quan-tri/lop", {"ma_lop": "CSE3045", "dong": True}), ("POST", "/quan-tri/huy", {"id": 1, "ly_do": "thử"})]
    sinh_vien = [("GET", "/dang-ky", None), ("GET", "/dang-ky/mon-mo", None), ("GET", "/dang-ky/ket-qua", None), ("GET", "/dang-ky/word", None), ("POST", "/dang-ky/xem-truoc", {"lop": ["CSE3045"]}), ("POST", "/dang-ky/xac-nhan", {"lop": ["CSE3045"], "ma_yeu_cau": YC}),
                 ("POST", "/dang-ky/huy", {"ma_lop": "CSE3045"})]
    for ds, sai in ((quan_tri, sv), (sinh_vien, ad)):
        for m, d, b in ds:
            assert c.request(m, d, json=b).status_code == 401 and c.request(m, d, json=b, headers={"X-Dang-Nhap": "bia"}).status_code == 401, d
            assert c.request(m, d, json=b, headers=sai).status_code == 403, d
    assert c.app.state.kho.dot_mo() and c.app.state.kho.ds_lop()["so_luot"] == 0


def test_doi_mat_khau(kho):
    kho.doi_mat_khau("admin", "mật khẩu mới 1")
    with pytest.raises(k.LoiDangKy):
        kho.dang_nhap(*AD)
    assert kho.dang_nhap("admin", "mật khẩu mới 1")["vai_tro"] == "admin"


def test_may_dang_co_mat_khau_demo_cu_thi_tu_doi_con_mat_khau_tu_dat_thi_giu(tmp_path, goc):
    d = tmp_path / "dk.db"
    kho = k.KhoDangKy(d, goc)
    with kho._ghi() as c:                                                                                            # dựng lại file của bản trước
        c.execute("DELETE FROM cau_hinh WHERE khoa='mk_demo_moi'")
        for ten, mk in (("sinhvien1", k._MK_BAN_TRUOC["sinhvien1"]), ("admin", "tự đặt riêng 9")):
            c.execute("UPDATE tai_khoan SET muoi=?, bam=? WHERE ten=?", (b"m" * 16, k._bam(mk, b"m" * 16), ten))
    kho = k.KhoDangKy(d, goc)
    assert kho.dang_nhap("sinhvien1", "12345") and kho.dang_nhap("admin", "tự đặt riêng 9")
    for ten, mk in (("sinhvien1", k._MK_BAN_TRUOC["sinhvien1"]), ("admin", "12345")):
        with pytest.raises(k.LoiDangKy):
            kho.dang_nhap(ten, mk)


# =============================================================== B. luật đăng ký
def test_mon_duoc_dang_ky_dung_bang_mon_co_lop_ky_nay(kho):
    with sqlite3.connect("file:chatbot.db?mode=ro", uri=True) as db:
        that = {r[0]: r[1:] for r in db.execute("SELECT ma_lop, si_so_toi_da, da_dang_ky FROM lop_hoc_phan")}
    ds = kho.ds_lop()["lop"]
    assert len(ds) == 157 and {x["ma_lop"]: (x["si_so"], x["da_dang_ky"]) for x in ds} == that and len({x["ma_hoc_phan"] for x in ds}) == 51


def test_dang_ky_huy_va_so_cho(kho):
    truoc = con(kho, "CSE3045")
    p = kho.xac_nhan("sinhvien1", ["CSE3045"], YC)
    assert p["phieu"].startswith("DK-") and p["tong_tc"] == 3 and con(kho, "CSE3045") == truoc - 1
    assert kho.xac_nhan("sinhvien1", ["CSE3045"], YC) == p and con(kho, "CSE3045") == truoc - 1                      # gửi lại do mất mạng
    with pytest.raises(k.LoiDangKy, match="Không có lớp nào mới"):
        kho.xac_nhan("sinhvien1", ["CSE3045"], "yeu-cau-0002")
    kho.huy("sinhvien1", "CSE3045")
    d = kho.cua_toi("sinhvien1")
    assert con(kho, "CSE3045") == truoc and d["hien_tai"] == [] and len(d["da_huy"]) == 1
    assert kho.xac_nhan("sinhvien1", ["CSE3045"], "yeu-cau-0003")["phieu"] != p["phieu"]                             # hủy rồi đăng ký lại được
    with pytest.raises(k.LoiDangKy):
        kho.huy("sinhvien2", "CSE3045")                                                                              # không hủy được của người khác


def test_mot_lop_hong_thi_khong_ghi_lop_nao_va_noi_ro_ly_do(kho):
    a, b = cap_trung(kho)
    with pytest.raises(k.LoiDangKy) as e:
        kho.xac_nhan("sinhvien1", [a.ma_lop, b.ma_lop, "KHONG-CO"], YC)
    ly_do = [x["ly_do"] for x in e.value.chi_tiet]
    assert ly_do[0] == "" and k._trung(a, b) in ly_do[1] and a.ten in ly_do[1] and "không có lớp này" in ly_do[2]
    assert kho.lop_cua("sinhvien1") == [] and kho.ds_thao_tac() == []
    kho.xac_nhan("sinhvien1", [a.ma_lop], YC)
    with pytest.raises(k.LoiDangKy) as e:
        kho.xac_nhan("sinhvien1", [b.ma_lop], "yeu-cau-0002")
    assert "bạn đã đăng ký" in e.value.chi_tiet[0]["ly_do"] and [x["ma_lop"] for x in kho.xem_truoc("sinhvien1", [b.ma_lop])["huy"]] == [a.ma_lop]                              # so cả với lớp đã đăng ký từ trước


def test_moi_mon_mot_lop(kho):
    a, b = [l for l in kho.lop.values() if l.ma_hoc_phan == "GDTC00"][:2]
    kho.xac_nhan("sinhvien1", [a.ma_lop], YC)
    with pytest.raises(k.LoiDangKy) as e:
        kho.xac_nhan("sinhvien1", [b.ma_lop], "yeu-cau-0002")
    assert "Hủy lớp đó trước" in e.value.chi_tiet[0]["ly_do"] and [x["ma_lop"] for x in kho.xem_truoc("sinhvien1", [b.ma_lop])["huy"]] == [a.ma_lop]
    ten = [l.nhan for l in kho.lop.values() if l.ma_hoc_phan == "GDTC00"]
    assert len(set(ten)) == len(ten) and all(t.startswith("PES") for t in ten)                                      # thể chất: nhãn không lẫn dù cùng số nhóm


def test_moi_lich_ngau_nhien_ghi_nhan_deu_khong_trung(kho, goc):
    """Bấm bừa 400 lần: những gì được ghi luôn qua kiểm chứng SQL độc lập."""
    import random
    from sqlalchemy.orm import Session
    rd, ma = random.Random(3), list(kho.lop)
    for i in range(400):
        ten = rd.choice(["sinhvien1", "sinhvien2"])
        try:
            kho.huy(ten, rd.choice(kho.lop_cua(ten) or ["x"])) if rd.random() < .4 else kho.xac_nhan(ten, rd.sample(ma, rd.randint(1, 3)), f"ngau-nhien-{i}")
        except k.LoiDangKy:
            pass
        with Session(goc) as s:
            assert bao_mat.kiem_chung_lop(s, kho.lop_cua(ten)) == []
    assert sum(len(kho.lop_cua(t)) for t in ("sinhvien1", "sinhvien2")) > 6 and all(x["da_dang_ky"] <= x["si_so"] for x in kho.ds_lop()["lop"])


# =============================================================== C. tranh chỗ cuối
@pytest.mark.parametrize("so_cho", [1, 5])
def test_nhieu_nguoi_cung_bam_thi_khong_vuot_si_so(kho, so_cho):
    ma = next(x["ma_lop"] for x in kho.ds_lop()["lop"] if x["con"] >= so_cho)
    kho.sua_lop("admin", ma, si_so=kho.tinh_trang(ma)["da_dang_ky"] + so_cho)
    ten = [f"thu{i}" for i in range(40)]
    with kho._ghi() as c:
        c.executemany("INSERT INTO tai_khoan VALUES(?,?,?,?,?)", [(t, "sinh_vien", t, b"x", b"x") for t in ten])
    cung_luc = threading.Barrier(20, timeout=15)

    def bam(t):
        cung_luc.wait()
        try:
            return kho.xac_nhan(t, [ma], "yeu-cau-" + t)["phieu"]
        except k.LoiDangKy as e:
            return e.chi_tiet[0]["ly_do"]
    with ThreadPoolExecutor(20) as ex:
        kq = list(ex.map(bam, ten))
    assert sum(x.startswith("DK-") for x in kq) == so_cho and sum("hết chỗ" in x for x in kq) == 40 - so_cho
    assert kho.tinh_trang(ma)["con"] == 0


def test_bam_hai_lan_lien_tiep_chi_mot_phieu(kho):
    with ThreadPoolExecutor(8) as ex:
        kq = list(ex.map(lambda _: kho.xac_nhan("sinhvien1", ["CSE3045"], YC)["phieu"], range(8)))
    assert len(set(kq)) == 1 and kho.lop_cua("sinhvien1") == ["CSE3045"]


# =============================================================== D. quản trị
def test_admin_dot_si_so_dong_lop_huy(c):
    sv, ad = vao(c, SV1), vao(c, AD)
    dk = lambda ma, yc: c.post("/dang-ky/xac-nhan", json={"lop": [ma], "ma_yeu_cau": yc}, headers=sv)
    assert dk("CSE3045", "yeu-cau-a1").status_code == 200
    c.post("/quan-tri/dot", json={"mo": False}, headers=ad)
    assert "đang đóng" in dk("CSE3065", "yeu-cau-a2").json()["detail"] and c.post("/dang-ky/huy", json={"ma_lop": "CSE3045"}, headers=sv).status_code == 409
    c.post("/quan-tri/dot", json={"mo": True}, headers=ad)
    x = next(x for x in c.get("/quan-tri/lop", headers=ad).json()["lop"] if x["ma_lop"] == "CSE3045")
    assert x["tai_day"] == 1
    assert "không thể nhỏ hơn" in c.post("/quan-tri/lop", json={"ma_lop": "CSE3045", "si_so": x["da_dang_ky"] - 1}, headers=ad).json()["detail"]
    assert c.post("/quan-tri/lop", json={"ma_lop": "CSE3045", "si_so": x["da_dang_ky"]}, headers=ad).json()["con"] == 0
    assert "hết chỗ" in c.post("/dang-ky/xem-truoc", json={"lop": ["CSE3045"]}, headers=vao(c, SV2)).json()["lop"][0]["ly_do"]
    c.post("/quan-tri/lop", json={"ma_lop": "CSE3065", "dong": True}, headers=ad)
    assert "Lớp đang đóng" in dk("CSE3065", "yeu-cau-a3").json()["lop"][0]["ly_do"]
    luot = c.get("/quan-tri/dang-ky", headers=ad, params={"ma_lop": "CSE3045"}).json()
    assert [l["ten_dang_nhap"] for l in luot] == ["sinhvien1"]
    assert c.post("/quan-tri/huy", json={"id": luot[0]["id"], "ly_do": "  "}, headers=ad).status_code == 422                # phải có lý do
    assert c.post("/quan-tri/huy", json={"id": luot[0]["id"], "ly_do": "Lớp chuyển phòng"}, headers=ad).status_code == 200
    assert c.get("/dang-ky", headers=sv).json()["da_huy"][0]["ly_do"] == "Lớp chuyển phòng"
    viec = " | ".join(x["viec"] for x in c.get("/quan-tri/thao-tac", headers=ad).json())
    assert all(s in viec for s in ("Đóng đợt", "Mở đợt", "Đổi sĩ số", "Đóng lớp", "Lý do: Lớp chuyển phòng", "phiếu DK-"))


# =============================================================== E. khớp với bot
def test_chat_khong_bao_gio_tu_dang_ky_chi_mo_bang(c):
    sv = vao(c, SV1)
    pid, r = xep(c, sv)
    assert r["goi_y"][0] == "Đăng ký lịch này"
    for cau in ("đăng ký lịch này", "xác nhận đăng ký", "đăng ký luôn đi"):
        r = c.post("/chat", json={"cau": cau, "phien_id": pid}, headers=sv).json()
        assert r["y_dinh"] == "xin_dang_ky" and "chưa môn nào được đăng ký" in r["tra_loi"], cau
    assert c.get("/dang-ky", headers=sv).json()["hien_tai"] == []
    d = c.post("/dang-ky/xem-truoc", json={"phien_id": pid}, headers=sv).json()
    assert [x["ma_lop"] for x in d["lop"]] == c.get(f"/phien/{pid}").json()["bot_dang_nho"]["lop_chon"] and {x["trang_thai"] for x in d["lop"]} == {"duoc"}
    p = c.post("/dang-ky/xac-nhan", json={"lop": [x["ma_lop"] for x in d["lop"]], "ma_yeu_cau": YC}, headers=sv).json()
    assert p["tong_tc"] == d["tong_tc"] and len(c.get("/dang-ky", headers=sv).json()["hien_tai"]) == len(d["lop"])


def test_chua_co_lich_thi_moi_xep_truoc(c):
    r = c.post("/chat", json={"cau": "xác nhận đăng ký"}).json()
    assert "chưa có lịch nào" in r["tra_loi"] and c.post("/dang-ky/xem-truoc", json={"phien_id": r["phien_id"]}, headers=vao(c, SV1)).json()["lop"] == []
    assert c.post("/chat", json={"cau": "mình muốn đăng ký môn học"}).json()["y_dinh"] != "xin_dang_ky"


@pytest.mark.parametrize("cau", ["đồng ý", "ok", "ok bạn", "vâng ạ", "được rồi", "chốt", "chốt lịch này", "xác nhận", "mình đồng ý với lịch này", "ok mình lấy lịch này", "đồng ý đăng ký", "uk đăng ký đi"])
def test_vua_thay_lich_ma_dong_y_thi_mo_cua_so_dang_ky(c, cau):
    pid, _ = xep(c)
    r = c.post("/chat", json={"cau": cau, "phien_id": pid}).json()
    assert r["y_dinh"] == "xin_dang_ky" and "tích sẵn" in r["tra_loi"]


def test_dong_y_khong_dung_luc_hoac_khong_phai_dong_y_thi_khong_mo(c):
    pid, _ = xep(c)
    for cau in ("không đồng ý", "chưa đăng ký vội", "mình đã đăng ký rồi", "ok nhưng bỏ Khoa học dữ liệu", "lịch này có trùng không"):
        assert c.post("/chat", json={"cau": cau, "phien_id": xep(c)[0]}).json()["y_dinh"] != "xin_dang_ky", cau
    c.post("/chat", json={"cau": "Giải tích 1 còn lớp nào không?", "phien_id": pid})
    assert c.post("/chat", json={"cau": "ok", "phien_id": pid}).json()["y_dinh"] != "xin_dang_ky"                    # đã nói sang chuyện khác
    assert c.post("/chat", json={"cau": "đồng ý"}).json()["y_dinh"] != "xin_dang_ky"                                # chưa có lịch nào


def test_bot_thay_so_cho_moi_va_khong_bao_nguoi_da_lay_cho_cuoi_la_het_cho(c):
    sv1, sv2 = vao(c, SV1), vao(c, SV2)
    kho = c.app.state.kho
    x = next(x for x in kho.ds_lop()["lop"] if x["con"] == 1 and sum(y["ma_hoc_phan"] == x["ma_hoc_phan"] for y in kho.ds_lop()["lop"]) == 1)
    hoi = lambda h: c.post("/chat", json={"cau": f"{x['ten']} còn lớp nào không?"}, headers=h).json()["tra_loi"]
    assert "còn 1 chỗ" in hoi({})
    assert c.post("/dang-ky/xac-nhan", json={"lop": [x["ma_lop"]], "ma_yeu_cau": YC}, headers=sv1).status_code == 200
    assert "đã đầy" in hoi(sv2) and "đã đầy" in hoi({}) and "còn 1 chỗ" in hoi(sv1) and "đã đầy" in hoi(sv2)
    c.post("/dang-ky/huy", json={"ma_lop": x["ma_lop"]}, headers=sv1)
    assert "còn 1 chỗ" in hoi(sv2)


def test_dong_lop_thi_bot_khong_goi_y_va_mo_lai_thi_tro_ve_nhu_cu(c):
    ad = vao(c, AD)
    hoi = lambda: c.post("/chat", json={"cau": "Phân tích và thiết kế hệ thống còn lớp nào không?"}).json()["tra_loi"]
    truoc, ds = hoi(), [x["ma_lop"] for x in c.app.state.kho.ds_lop()["lop"] if x["ma_hoc_phan"] == "CSE3065"]
    for m in ds:
        c.post("/quan-tri/lop", json={"ma_lop": m, "dong": True}, headers=ad)
    assert k.TB_DONG in hoi()
    for m in ds:
        c.post("/quan-tri/lop", json={"ma_lop": m, "dong": False}, headers=ad)
    assert hoi() == truoc


def test_khoi_dong_lai_van_con_va_du_lieu_goc_khong_doi(tmp_path, monkeypatch):
    bam = lambda: hashlib.sha256(open("chatbot.db", "rb").read()).hexdigest()
    truoc = bam()
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        c.post("/dang-ky/xac-nhan", json={"lop": ["CSE3045"], "ma_yeu_cau": YC}, headers=vao(c, SV1))
        con1 = c.app.state.kho.tinh_trang("CSE3045")["con"]
    with TestClient(khoi(tmp_path, monkeypatch).app) as c:
        assert c.get("/suc-khoe").json()["che_do_an_toan"] is False                                                  # số chỗ đổi không bị nhầm là dữ liệu bị sửa
        assert [x["ma_lop"] for x in c.get("/dang-ky", headers=vao(c, SV1)).json()["hien_tai"]] == ["CSE3045"]
        assert f"còn {con1} chỗ" in c.post("/chat", json={"cau": "CSE3045 còn lớp nào không?"}).json()["tra_loi"]
    assert bam() == truoc


# =============================================================== F. phiếu kết quả
def test_mon_mo_du_157_lop_khong_lo_so_lieu_quan_tri_va_co_phong(c):
    d = c.get("/dang-ky/mon-mo", headers=vao(c, SV1)).json()
    assert len(d["lop"]) == 157 and d["dot_mo"] is True and not {"si_so_goc", "tai_day"} & set(d["lop"][0])
    assert all(len(x["buoi"]) == len(x["phong"]) for x in d["lop"]) and next(x for x in d["lop"] if x["ma_lop"] == "AET2013 (BCSE2025)")["phong"] == ["QG-GD3105"]


def test_phieu_word_khop_dang_ky_va_ghi_ten_he_thong(c):
    sv = vao(c, SV1)
    assert c.get("/dang-ky/word", headers=sv).status_code == 409                                                     # chưa đăng ký gì thì không có phiếu
    dk = [x.ma_lop for x in c.app.state.kho.lop.values() if len(x.buoi) == 2][:1] + ["AET2013 (BCSE2025)", "AET2021 1 (ESCT2025)"]
    assert c.post("/dang-ky/xac-nhan", json={"lop": dk, "ma_yeu_cau": YC}, headers=sv).status_code == 200
    d, r = c.get("/dang-ky/ket-qua", headers=sv).json(), c.get("/dang-ky/word", headers=sv)
    assert "Ket_qua_dang_ky_sinhvien1.docx" in r.headers["content-disposition"] and len(d["lop"]) == 3
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None and [minidom.parseString(z.read(n)) for n in z.namelist()]
        chu = " | ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", z.read("word/document.xml").decode())).replace("&amp;", "&")
    for x in d["lop"]:
        assert all(s in chu for s in (x["ma_hoc_phan"], x["ten"], x["nhan"], *x["phong"])), x["ten"]
    assert "HỆ THỐNG ĐĂNG KÝ HỌC" in chu and "ĐỒ ÁN MÔN HỌC" in chu and d["phieu"][0] in chu and f"Tổng | {d['tong_tc']}" in chu
    assert "CỘNG HÒA" not in chu and "PHÒNG ĐÀO TẠO" not in chu                                                      # không giống giấy tờ thật của trường
    assert "sinhvien2" not in chu and c.get("/dang-ky/word", headers=vao(c, SV2)).status_code == 409


def test_ten_co_ky_tu_dac_biet_khong_lam_hong_file_word(kho):
    from backend.dang_ky.xuat_word import phieu_word
    kho.xac_nhan("sinhvien1", ["CSE3045"], YC)
    b = phieu_word({**kho.ket_qua({"ten": "sinhvien1", "ho_ten": 'A <b> & "c" \x01'})})
    assert "A &lt;b&gt; &amp;" in zipfile.ZipFile(io.BytesIO(b)).read("word/document.xml").decode() and minidom.parseString(zipfile.ZipFile(io.BytesIO(b)).read("word/document.xml"))


# =============================================================== G. giao diện
def _mo(tab, url):
    loi = []
    tab.on("pageerror", lambda e: loi.append(str(e)))
    tab.goto(f"{url}/#ma={MA}")
    return loi


def _vao_ui(tab, tk):
    tab.fill("#dn-ten", tk[0])
    tab.fill("#dn-mk", tk[1])
    tab.click("#nut-dn")


@phan_b
def test_dang_nhap_chat_tich_san_xac_nhan_xuat_word(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, _ = may_chu_khoa
    nc = trinh_duyet.new_context_that(accept_downloads=True)
    sv, cho = nc.new_page(), sync_api.expect
    loi = _mo(sv, url)
    sv.wait_for_selector("#man-dn:visible")                                                                          # mở trang là gặp màn hình đăng nhập
    _vao_ui(sv, (SV1[0], "sai mật khẩu"))
    cho(sv.locator("#loi-dn")).to_contain_text("không đúng")
    _vao_ui(sv, SV1)
    cho(sv.locator("#man-dn")).to_be_hidden()
    for cau in ("mình khóa 2023 kỳ 5 hướng AI", "xếp thời khóa biểu giúp mình", "đồng ý"):
        sv.fill("#o", cau)
        sv.press("#o", "Enter")
        sv.wait_for_timeout(900)
    sv.wait_for_selector("#trang-dk:visible")
    lich = sv.evaluate("fetch('/phien/' + sessionStorage.getItem('phien_id')).then(r => r.json()).then(d => d.bot_dang_nho.lop_chon)")
    tich = lambda: sv.eval_on_selector_all("#dk-mo input:checked", "ds => ds.map(x => x.value)")                     # noqa: E731
    assert sorted(tich()) == sorted(lich) and sv.locator("#dk-mo tr:not(.trong)").count() == 157
    n = len(lich)
    cho(sv.locator("#dk-chon .chon")).to_have_count(n)
    sv.locator("#dk-chon .nut-xoa").first.click()                                                                    # xóa ở khung bên phải thì ô ở bảng cũng bỏ tích
    cho(sv.locator("#dk-chon .chon")).to_have_count(n - 1)
    assert len(tich()) == n - 1 and f"Sau khi xác nhận: {n - 1} môn" in sv.inner_text("#dk-tong")
    sv.click("#dk-gui")
    cho(sv.locator("#dk-bao")).to_contain_text("Mã phiếu DK-")
    cho(sv.locator("#dk-chon .co")).to_have_count(n - 1)
    sv.click("#dk-xem-kq")
    cho(sv.locator(".to-giay tbody tr")).to_have_count(n)                                                            # n - 1 môn và hàng tổng
    with sv.expect_download() as tai:
        sv.click("#kq-word")
    assert tai.value.suggested_filename == "Ket_qua_dang_ky_sinhvien1.docx" and zipfile.is_zipfile(tai.value.path())
    sv.click("#kq-luoi")
    cho(sv.locator("#kq-than .tkb")).to_be_visible()
    sv.click("#dong-kq")
    sv.click("#mo-dk")
    sv.locator("#dk-chon .co .nut-xoa").first.click()                                                                # bỏ tích môn đã đăng ký: chỉ là dự định, còn đổi ý được
    cho(sv.locator("#dk-chon .huy")).to_have_count(1)
    cho(sv.locator("#dk-gui")).to_have_text("Xác nhận hủy 1 môn")
    sv.click("#dk-hoan-tac")
    cho(sv.locator("#dk-chon .co")).to_have_count(n - 1)
    sv.locator("#dk-mo input:checked").first.uncheck()                                                               # bỏ tích ở bảng cũng như vậy
    sv.click("#dk-gui")
    cho(sv.locator("#dk-bao")).to_contain_text("Đã hủy 1 môn")
    cho(sv.locator("#dk-chon .co")).to_have_count(n - 2)
    sv.click("#dong-dk")
    cho(sv.locator("#log")).to_be_visible()
    sv.click("#tai-khoan")
    sv.wait_for_selector("#man-dn:visible")
    _vao_ui(sv, SV2)                                                                                                 # người sau không thấy cuộc trò chuyện hay môn đang chọn của người trước
    sv.click("#mo-dk")
    cho(sv.locator("#dk-chon .trong")).to_be_visible()
    assert tich() == [] and sv.locator(".luot.toi").count() == 0 and loi == []


@phan_b
def test_tich_mon_trung_gio_doi_nhom_va_mat_cho_cuoi(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    kho, cho = api.app.state.kho, sync_api.expect
    a, b = cap_trung(kho)
    m = [l for l in kho.lop.values() if l.ma_hoc_phan == "CSE3034"]
    sv = trinh_duyet.new_context_that().new_page()
    loi = _mo(sv, url)
    _vao_ui(sv, SV1)
    sv.click("#mo-dk")
    o = lambda ma: sv.locator(f'#dk-mo input[value="{ma}"]')                                                         # noqa: E731
    o(a.ma_lop).check()
    assert o(b.ma_lop).is_disabled() and a.ten in sv.locator(f'#dk-mo tr:has(input[value="{b.ma_lop}"]) .tt').inner_text()
    o(a.ma_lop).uncheck()
    assert o(b.ma_lop).is_enabled()
    o(m[0].ma_lop).check()
    o(m[1].ma_lop).check()                                                                                           # chọn nhóm khác của cùng môn là đổi nhóm
    assert not o(m[0].ma_lop).is_checked() and sv.locator("#dk-chon .chon").count() == 1
    kho.sua_lop("admin", m[1].ma_lop, si_so=kho.tinh_trang(m[1].ma_lop)["da_dang_ky"])                               # trong lúc đó lớp vừa hết chỗ
    sv.click("#dk-gui")
    cho(sv.locator("#dk-bao")).to_contain_text("hết chỗ")
    assert kho.lop_cua("sinhvien1") == [] and not o(m[1].ma_lop).is_checked() and loi == []


@phan_b
def test_sinh_vien_dang_ky_roi_admin_huy(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, _ = may_chu_khoa
    ngu_canh, loi = trinh_duyet.new_context(), []
    sv = ngu_canh.new_page()
    sv.on("pageerror", lambda e: loi.append(str(e)))
    sv.goto(f"{url}/#ma={MA}")
    sv.wait_for_selector(".dau-trang")
    for cau in ("mình khóa 2023 kỳ 5 hướng AI", "xếp thời khóa biểu giúp mình"):
        sv.fill("#o", cau)
        sv.press("#o", "Enter")
        sv.wait_for_timeout(900)
    sv.click("#nhanh button:has-text('Đăng ký lịch này')")
    _vao_ui(sv, SV1)
    sv.wait_for_selector("#trang-dk:visible")                                                                            # đăng nhập xong mở tiếp đúng trang, vẫn tích sẵn
    so = sv.locator("#dk-chon .chon").count()
    sv.locator("#dk-mo input:checked").first.uncheck()
    assert so > 3 and f"Sau khi xác nhận: {so - 1} môn" in sv.inner_text("#dk-tong")
    sv.click("#dk-gui")
    sv.wait_for_selector("#dk-bao:has-text('Mã phiếu DK-')")
    sv.click("#dong-dk")
    ad = ngu_canh.new_page()                                                                                         # thẻ khác, tài khoản khác, không đè lên nhau
    ad.on("pageerror", lambda e: loi.append(str(e)))
    ad.goto(url + "/quan-tri")
    ad.fill("#ten", AD[0])
    ad.fill("#mk", AD[1])
    ad.click("#vao button")
    ad.wait_for_selector("#dot-so:has-text('1 sinh viên')")
    ad.click("button:has-text('Lượt đăng ký')")
    sync_api.expect(ad.locator("#b-luot tr")).to_have_count(so - 1)
    ad.locator("#b-luot button").first.click()
    ad.fill("#ly-do", "Trùng phòng học")
    ad.click("#form-huy button[type=submit]")
    sync_api.expect(ad.locator("#b-luot tr")).to_have_count(so - 2)
    sv.click("#mo-dk")
    sv.wait_for_selector("#dk-huy:has-text('Trùng phòng học')")
    assert sv.locator("#dk-chon .co").count() == so - 2 and sv.inner_text("#ten-dn") == "Sinh viên 1"
    sv.click("#dong-dk")
    sv.click("#tai-khoan")
    sv.wait_for_selector("#man-dn:visible")
    assert sv.locator(".luot.toi").count() == 0 and loi == []                                                         # đăng xuất: người sau không thấy cuộc trò chuyện trước


@phan_b
def test_thanh_ben_dong_mo_nho_trang_thai_va_ngan_keo_dien_thoai(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, _ = may_chu_khoa
    cho = sync_api.expect
    t = trinh_duyet.new_context(viewport={"width": 1280, "height": 800}).new_page()
    loi = _mo(t, url)
    rong = lambda: round(t.locator("#ben").bounding_box()["width"])                                                  # noqa: E731
    cho(t.locator("#nho")).to_be_visible()
    t.click("#dong-mo")
    t.wait_for_timeout(500)
    assert rong() < 70 and t.get_attribute("#dong-mo", "aria-expanded") == "false"
    cho(t.locator("#nho")).to_be_hidden()
    t.hover("#mo-dk")
    cho(t.locator("#meo")).to_have_text("Đăng ký học phần")
    t.reload()                                                                                                       # tải lại vẫn thu gọn
    t.wait_for_selector(".dau-trang")
    assert rong() < 70
    t.click("#nut-nho")                                                                                              # bấm biểu tượng là mở ra đúng mục đó
    cho(t.locator("#nho")).to_be_visible()
    t.wait_for_timeout(500)
    assert rong() > 250
    t.click("#nut-nho")
    cho(t.locator("#nho")).to_be_hidden()
    d = trinh_duyet.new_context(viewport={"width": 390, "height": 844}).new_page()
    loi += _mo(d, url)
    d.wait_for_selector(".dau-trang")
    cho(d.locator("#ben")).to_be_hidden()
    d.click("#mo-ngan")
    cho(d.locator("#mo-dk")).to_be_visible()
    d.keyboard.press("Escape")
    cho(d.locator("#ben")).to_be_hidden()
    d.click("#mo-ngan")
    d.click("#moi")                                                                                                  # chọn một chức năng thì ngăn tự đóng
    cho(d.locator("#ben")).to_be_hidden()
    d.fill("#o", "xin chào")                                                                                         # khung chat dùng lại được ngay
    d.click("#gui")
    d.wait_for_selector(".luot.toi")
    assert loi == [] and d.evaluate("document.documentElement.scrollWidth") <= 390
