"""Ba lớp riêng tư: (A) mã hóa nhật ký, (B) chỉ gửi Gemini khi người dùng đồng ý, (C) mã truy cập, (D) chay.py, (E) giao diện thật."""
import importlib
import json
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import chay
from backend.an_toan import mat_ma
from backend.an_toan import nhat_ky
from test_agent import Gia, tao, tra
from test_ngoai_tuyen import phan_b, sync_api, trinh_duyet  # noqa: F401  (trinh_duyet là fixture)

GOC = Path(__file__).resolve().parents[1]
MK = "mật khẩu thử 123"
CAU = "mình khóa 2023, kỳ 5 nên học gì?"
LA = "blorp zzqx vormax tindle"                       # câu vô nghĩa: bot chắc chắn phải hỏi lại


def khoi(tmp_path, monkeypatch, **env):
    monkeypatch.setenv("CHATBOT_NLU", "tfidf")
    monkeypatch.setenv("CHATBOT_LOG_DB", f"sqlite:///{tmp_path / 'nk.db'}")
    monkeypatch.setenv("CHATBOT_MANIFEST", str(tmp_path / "tv.json"))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from backend import api
    return importlib.reload(api)


def gan_agent(api, *kq, **kw):
    g = Gia(*kq)
    api.app.state.agent = api.app.state.ht.agent = tao(g, **kw)
    return g


def tep(tmp_path):
    return b"".join(p.read_bytes() for p in tmp_path.glob("nk.db*"))


# =============================================================== A. mã hóa nhật ký
def test_file_khong_con_chu_thuong_nhung_ung_dung_van_doc_duoc(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_MAT_KHAU=MK)
    with TestClient(api.app) as c:
        a = c.post("/chat", json={"cau": CAU, "nguoi_thu": "Người Thử Số Bảy"}).json()
        c.post(f"/phien/{a['phien_id']}/ket-thuc", json={"ket_qua": "thanh_cong", "ghi_chu": "ghi chú bí mật"})
        p = c.get("/phien/" + a["phien_id"]).json()
        assert p["lich_su"][0]["cau"] == CAU and p["lich_su"][0]["tra_loi"] == a["tra_loi"] and p["bot_dang_nho"]["hoc_ky"] == 5
        assert CAU in c.get("/xuat-log").text and c.get("/thong-ke").json()["ty_le_phien_thanh_cong"] == 1.0
        assert c.get("/suc-khoe").json()["ma_hoa"] is True
        b = c.post("/chat", json={"cau": "xếp thời khóa biểu giúp mình", "phien_id": a["phien_id"]}).json()
        assert "Thứ" in b["tra_loi"] or "tiết" in b["tra_loi"]                    # trạng thái phiên đọc lại đúng qua mã hóa
    tho = tep(tmp_path)
    for chu in (CAU, "Người Thử Số Bảy", "ghi chú bí mật", "Thời khóa biểu gợi ý", '"hoc_ky"', MK):
        assert chu.encode() not in tho, chu
    assert b"goi_y_lo_trinh" in tho                                                # cột số liệu vẫn để thường, có chủ đích


def test_bat_ma_hoa_cho_du_lieu_cu_va_khong_de_lai_dau_vet(tmp_path):
    url = f"sqlite:///{tmp_path / 'nk.db'}"
    e = nhat_ky.tao_engine(url)
    with Session(e) as nk:
        for i in range(60):
            nhat_ky.luu_phien(nk, f"p{i}", {"hoc_ky": 5}, "Lan")
            nk.add(nhat_ky.LuotChat(phien_id=f"p{i}", thu_tu=1, cau=f"CAU-CU-{i} " + "x" * 300, tra_loi="TRA-LOI-CU", thoi_gian_ms=1.0))
        nk.commit()
    e.dispose()
    con = sqlite3.connect(tmp_path / "nk.db")                                      # bản chatbot cũ xóa dòng khi chưa có secure_delete
    con.execute("PRAGMA secure_delete = OFF")
    con.execute("INSERT INTO luot_chat SELECT id + 1000, phien_id, 2, 'DA-XOA-' || cau, tra_loi, y_dinh, do_tin_cay, can_hoi_lai, "
                "chuyen_nguoi, co_giai_thich, thoi_gian_ms, thoi_diem, huu_ich, hieu_giai_thich, y_dinh_dung FROM luot_chat")
    con.commit()
    con.execute("DELETE FROM luot_chat WHERE id > 1000")
    con.commit()
    con.close()
    assert b"CAU-CU-7 " in tep(tmp_path) and b"DA-XOA-" in tep(tmp_path)
    e = nhat_ky.tao_engine(url, MK)
    with Session(e) as nk:
        assert nk.query(nhat_ky.LuotChat).count() == 60 and nk.query(nhat_ky.LuotChat).first().cau.startswith("CAU-CU-0")
        assert nk.get(nhat_ky.PhienLuu, "p3").nguoi_thu == "Lan" and nk.get(nhat_ky.PhienLuu, "p3").ghi_chu is None
    e.dispose()
    assert b"DA-XOA-" not in tep(tmp_path) and b"CAU-CU" not in tep(tmp_path) and b"TRA-LOI-CU" not in tep(tmp_path) and b"hoc_ky" not in tep(tmp_path)


def test_xoa_phien_khong_de_lai_noi_dung_trong_file_ke_ca_khi_khong_ma_hoa(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        a = c.post("/chat", json={"cau": "xin chào DAUVETRIENG nhé"}).json()
        assert b"DAUVETRIENG" in tep(tmp_path)
        c.delete("/phien/" + a["phien_id"])
        assert b"DAUVETRIENG" not in tep(tmp_path)


def test_sai_hoac_thieu_mat_khau_thi_khong_mo_duoc(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'nk.db'}"
    nhat_ky.tao_engine(url, MK).dispose()
    with pytest.raises(mat_ma.LoiMatKhau, match="Sai mật khẩu"):
        nhat_ky.tao_engine(url, MK + "x")
    with pytest.raises(mat_ma.LoiMatKhau, match="chay.py"):
        nhat_ky.tao_engine(url)
    api = khoi(tmp_path, monkeypatch)                                              # máy chủ không tự lùi về chế độ không mã hóa
    with pytest.raises(mat_ma.LoiMatKhau):
        with TestClient(api.app):
            pass


def test_mat_khau_yeu_bi_tu_choi_va_khong_ma_hoa_do_dang(tmp_path):
    url = f"sqlite:///{tmp_path / 'nk.db'}"
    for yeu in ("ngan", "aaaaaaaaaaaa"):
        with pytest.raises(mat_ma.LoiMatKhau):
            nhat_ky.tao_engine(url, yeu)
    assert not mat_ma.da_ma_hoa(nhat_ky.tao_engine(url))


def test_doi_mat_khau_giu_nguyen_du_lieu(tmp_path):
    url = f"sqlite:///{tmp_path / 'nk.db'}"
    e = nhat_ky.tao_engine(url, MK)
    with Session(e) as nk:
        nhat_ky.luu_phien(nk, "p", {}, "Lan")
        nk.commit()
    with pytest.raises(mat_ma.LoiMatKhau):
        mat_ma.doi_mat_khau(e, "sai mật khẩu", "mật khẩu mới 456")
    mat_ma.doi_mat_khau(e, MK, "mật khẩu mới 456")
    with pytest.raises(mat_ma.LoiMatKhau):
        nhat_ky.tao_engine(url, MK)
    with Session(nhat_ky.tao_engine(url, "mật khẩu mới 456")) as nk:
        assert nk.get(nhat_ky.PhienLuu, "p").nguoi_thu == "Lan"


def test_o_bi_sua_hoac_trao_cot_bi_phat_hien_va_khong_lam_sap(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_MAT_KHAU=MK)
    with TestClient(api.app) as c:
        a = c.post("/chat", json={"cau": CAU}).json()
        con = sqlite3.connect(tmp_path / "nk.db")
        con.execute("UPDATE luot_chat SET tra_loi = cau")                          # chép ô mã hóa hợp lệ sang cột khác
        con.execute("UPDATE phien SET trang_thai = '{\"hoc_ky\": 8}'")             # chèn chữ thường vào file đã mã hóa
        con.commit()
        con.close()
        p = c.get("/phien/" + a["phien_id"]).json()
        assert p["lich_su"][0]["tra_loi"] == mat_ma.KHONG_DOC_DUOC and p["bot_dang_nho"] == {}
        assert c.post("/chat", json={"cau": "xin chào", "phien_id": a["phien_id"]}).status_code == 200


def test_hai_lan_ma_hoa_cung_cau_cho_ket_qua_khac_nhau_va_hop_khoa_khong_lo_khoa():
    h = mat_ma.HopKhoa(b"k" * 32)
    assert h.ma_hoa("a", "c") != h.ma_hoa("a", "c") and h.giai_ma(h.ma_hoa("a", "c"), "c") == "a" and repr(h) == "HopKhoa(***)"
    for hong in ("", "mh1:", "mh1:@@@", "mh1:AAAA", "chữ thường", "mh2:abc"):
        assert h.giai_ma(hong, "c") == mat_ma.KHONG_DOC_DUOC


def test_file_khong_ma_hoa_van_doc_dung_cau_giong_tien_to(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        a = c.post("/chat", json={"cau": "mh1:abcd"}).json()
        assert c.get("/phien/" + a["phien_id"]).json()["lich_su"][0]["cau"] == "mh1:abcd"


def test_don_nhat_ky_cu_chay_duoc_khi_dang_khoa(tmp_path):
    url = f"sqlite:///{tmp_path / 'nk.db'}"
    e = nhat_ky.tao_engine(url, MK)
    with Session(e) as nk:
        nhat_ky.luu_phien(nk, "p", {}, None)
        nk.commit()
    with Session(nhat_ky.tao_engine(url, cho_phep_khoa=True)) as nk:
        assert nk.get(nhat_ky.PhienLuu, "p").trang_thai == mat_ma.DA_KHOA
        nk.rollback()
        nhat_ky.xoa_nhat_ky_cu(nk, -1)
        assert nk.query(nhat_ky.PhienLuu.id).count() == 0


def test_loi_csdl_trong_log_khong_kem_noi_dung(tmp_path):
    e = nhat_ky.tao_engine(f"sqlite:///{tmp_path / 'nk.db'}")
    with Session(e) as nk, pytest.raises(Exception) as loi:
        nk.add(nhat_ky.LuotChat(phien_id="p", thu_tu=None, cau="CAU RIENG TU", tra_loi="x", thoi_gian_ms=1.0))
        nk.flush()
    assert "CAU RIENG TU" not in str(loi.value)


# =============================================================== B. chỉ gửi khi đồng ý
def test_chat_binh_thuong_khong_bao_gio_goi_gemini(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        g = gan_agent(api)
        coi = [c.post("/chat", json={"cau": x}).json() for x in (LA, CAU, "hết chỗ thì sao", "giá vàng hôm nay", "xin chào", "bạn là ai")]
        assert coi[0]["can_hoi_lai"] and coi[0]["xin_gemini"] == LA
        assert g.goi == []


def test_dong_y_thi_gui_dung_mot_cau_da_che_va_dung_mot_lan(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        g = gan_agent(api, tra("ngoai_pham_vi", "het_cho", 0.95))
        r = c.post("/chat", json={"cau": LA + " an@vnu.edu.vn"}).json()
        assert "an@vnu.edu.vn" not in r["xin_gemini"] and LA in r["xin_gemini"]
        goi = {"phien_id": r["phien_id"], "luot_id": r["luot_id"], "dong_y": True}
        k = c.post("/chat/gemini", json=goi).json()
        assert k["tra_loi"] == "NOI DUNG HET CHO" and k["y_dinh"] == "kien_thuc"
        assert all(f"<cau_hoi>{r['xin_gemini']}</cau_hoi>" in x["nguoi_dung"] for x in g.goi) and len(g.goi) == 2      # phân loại rồi viết, đúng câu người dùng đã thấy
        assert not any("an@vnu.edu.vn" in x["nguoi_dung"] for x in g.goi)
        assert c.post("/chat/gemini", json=goi).status_code == 409 and len(g.goi) == 2
        ls = c.get("/phien/" + r["phien_id"]).json()["lich_su"]
        assert [x["cau"] for x in ls][1] == api.CAU_DONG_Y                                       # có dấu vết đồng ý
        assert api.CAU_DONG_Y not in c.get("/xuat-log").text


def test_tu_choi_hoac_hoi_cau_khac_thi_loi_xin_phep_het_hieu_luc(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        g = gan_agent(api)
        r = c.post("/chat", json={"cau": LA}).json()
        goi = {"phien_id": r["phien_id"], "luot_id": r["luot_id"]}
        assert c.post("/chat/gemini", json={**goi, "dong_y": False}).json() is None
        assert c.post("/chat/gemini", json={**goi, "dong_y": True}).status_code == 409
        r = c.post("/chat", json={"cau": LA, "phien_id": r["phien_id"]}).json()
        moi = c.post("/chat", json={"cau": "Xếp thời khóa biểu cho mình", "phien_id": r["phien_id"]}).json()
        assert moi["xin_gemini"] == "Xếp thời khóa biểu cho mình"                                # câu mới không mang theo lời xin phép cũ
        assert c.post("/chat/gemini", json={"phien_id": r["phien_id"], "luot_id": r["luot_id"], "dong_y": True}).status_code == 409
        assert c.post("/chat/gemini", json={"phien_id": "x", "luot_id": 1, "dong_y": True}).status_code == 404
        assert g.goi == []


def test_khong_co_agent_thi_khong_moi_co_agent_thi_cau_nao_cung_hoi_duoc(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        assert c.post("/chat", json={"cau": LA}).json()["xin_gemini"] is None                    # không có khóa Gemini
        gan_agent(api)
        for cau in ("vì sao", "Xếp thời khóa biểu cho mình", "chào bạn", "học phí bao nhiêu"):                # có Gemini: câu nào cũng hỏi thêm được
            assert c.post("/chat", json={"cau": cau}).json()["xin_gemini"] == cau


def test_gemini_khong_giup_duoc_thi_noi_ro_va_giu_lua_chon_cu(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        gan_agent(api, "rác")
        r = c.post("/chat", json={"cau": LA}).json()
        k = c.post("/chat/gemini", json={"phien_id": r["phien_id"], "luot_id": r["luot_id"], "dong_y": True}).json()
        assert "chưa nhận được" in k["tra_loi"] and k["goi_y"] == r["goi_y"]
        assert k["xin_gemini"] == LA                                             # mời gửi lại, nhưng không tự gửi
        assert not c.post("/chat", json={"cau": "1", "phien_id": r["phien_id"]}).json()["can_hoi_lai"]    # gõ số vẫn chọn được


def test_gemini_cham_khong_chan_nguoi_khac_va_ket_qua_muon_bi_bo(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        vao, ra = threading.Event(), threading.Event()

        def cham(*a):
            vao.set()
            ra.wait(10)
            return tra("ngoai_pham_vi", "het_cho", 0.95)
        api.app.state.agent = api.app.state.ht.agent = tao(cham)
        r = c.post("/chat", json={"cau": LA}).json()
        kq = {}
        th = threading.Thread(target=lambda: kq.update(r=c.post("/chat/gemini", json={"phien_id": r["phien_id"], "luot_id": r["luot_id"], "dong_y": True})))
        th.start()
        assert vao.wait(5)
        t0 = time.perf_counter()
        assert c.post("/chat", json={"cau": "xin chào", "phien_id": r["phien_id"]}).status_code == 200
        assert time.perf_counter() - t0 < 5
        ra.set()
        th.join(10)
        assert kq["r"].status_code == 409                                        # đã sang câu khác: không chèn trả lời muộn


def test_bam_khong_cho_nua_thi_bo_ket_qua_va_hoi_tiep_duoc(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        vao, ra = threading.Event(), threading.Event()

        def cham(*a):
            vao.set()
            ra.wait(10)
            return tra("ngoai_pham_vi", "het_cho", 0.95)
        api.app.state.agent = api.app.state.ht.agent = tao(cham)
        r = c.post("/chat", json={"cau": LA}).json()
        goi, kq = {"phien_id": r["phien_id"], "luot_id": r["luot_id"]}, {}
        th = threading.Thread(target=lambda: kq.update(r=c.post("/chat/gemini", json={**goi, "dong_y": True})))
        th.start()
        assert vao.wait(5)
        assert c.post("/chat/gemini", json={**goi, "dong_y": False}).json() is None
        ra.set()
        th.join(10)
        assert kq["r"].status_code == 409 and api._DANG_HOI == {}
        assert len(c.get("/phien/" + r["phien_id"]).json()["lich_su"]) == 1       # trả lời muộn không chen vào lịch sử


def test_luot_gemini_khong_tinh_vao_chi_tieu_2_giay(tmp_path):
    with Session(nhat_ky.tao_engine(f"sqlite:///{tmp_path / 'nk.db'}")) as nk:
        nhat_ky.luu_phien(nk, "p", {}, None)
        for cau, ms in (("a", 100.0), ("b", 200.0), (nhat_ky.CAU_DONG_Y, 45_000.0)):
            nk.add(nhat_ky.LuotChat(phien_id="p", thu_tu=1, cau=cau, tra_loi="x", thoi_gian_ms=ms))
        nk.commit()
        t = nhat_ky.thong_ke(nk)
    assert t["do_tre_ms"]["dat_duoi_2s"] == 1.0 and t["do_tre_ms"]["toi_da"] == 200.0
    assert t["hoi_gemini"] == {"so_luot": 1, "do_tre_ms": {"p50": 45_000.0, "p95": 45_000.0, "toi_da": 45_000.0}}


def test_trang_thai_xin_phep_bi_sua_trong_file_duoc_lam_sach():
    from backend.an_toan import bao_mat
    sach = lambda x: bao_mat.lam_sach_trang_thai({"xin_gemini": x})["xin_gemini"]
    assert sach({"cau": "a" * 900, "cuu": 1, "la": 2}) == {"cau": "a" * 500, "cuu": False, "chac": False, "y_dinh": None, "ho_so": "", "gan_day": [], "ro": None}
    assert [sach(x) for x in (None, "x", {}, {"cau": 5}, {"cau": ""})] == [None] * 5


# =============================================================== C. mã truy cập
MA = "ma-thu-nghiem-rat-dai-0123456789"


def test_moi_duong_du_lieu_deu_can_ma(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_MA_TRUY_CAP=MA)
    with TestClient(api.app) as c:
        for r in [x for x in api.app.routes if hasattr(x, "path")] + api.duong_dan.router.routes:                                                 # quét toàn bộ route: thêm đường mới mà quên khóa là test đỏ
            duong = "/static/app.js" if r.path == "/static" else re.sub(r"\{[^}]+\}", "x", r.path)
            for m in getattr(r, "methods", None) or {"GET"}:
                kq = c.request(m, duong).status_code
                cong_khai = r.path in ("/", "/quan-tri", "/sw.js", "/suc-khoe", "/vao") or r.path == "/static"
                assert (kq != 401) if cong_khai else (kq == 401), (m, duong, kq)
        for duong in ("/static/../thong-ke", "//thong-ke", "/thong-ke/", "/STATIC/../xuat-log"):
            r = c.get(duong)
            assert "so_phien" not in r.text and "luot_id" not in r.text, duong


def test_nop_ma_lay_cookie_httponly_va_ma_sai_bi_tu_choi(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_MA_TRUY_CAP=MA)
    with TestClient(api.app) as c:
        assert c.get("/vao").json() == {"da_vao": False}
        assert c.post("/vao", json={"ma": MA[:-1]}).status_code == 403 and not c.cookies
        r = c.post("/vao", json={"ma": MA})
        ck = r.headers["set-cookie"].lower()
        assert "httponly" in ck and "samesite=strict" in ck and MA not in ck and MA not in r.text
        assert c.get("/vao").json() == {"da_vao": True} and c.post("/chat", json={"cau": "xin chào"}).status_code == 200
    with TestClient(api.app) as c:
        c.cookies.set(api.TEN_COOKIE, MA)                                        # dùng thẳng mã làm cookie cũng không được
        assert c.get("/thong-ke").status_code == 401
        assert c.get("/thong-ke", headers={"X-Ma-Truy-Cap": MA}).status_code == 200


def test_cookie_cu_het_hieu_luc_khi_doi_ma(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_MA_TRUY_CAP=MA)
    cu = api._cookie_dung()
    api = khoi(tmp_path, monkeypatch, CHATBOT_MA_TRUY_CAP=MA + "2")
    with TestClient(api.app, cookies={api.TEN_COOKIE: cu}) as c:
        assert c.post("/chat", json={"cau": "xin chào"}).status_code == 401


# =============================================================== D. chay.py
def test_lay_mat_khau_lan_dau_dat_moi_lan_sau_kiem_tra(tmp_path, monkeypatch, capsys):
    url = f"sqlite:///{tmp_path / 'nk.db'}"
    tl = iter(["ngan", MK, "go nham", MK, MK])
    assert chay.lay_mat_khau(url, hoi=lambda _: next(tl)) == MK
    tl = iter(["sai một", MK])
    assert chay.lay_mat_khau(url, hoi=lambda _: next(tl)) == MK
    with pytest.raises(mat_ma.LoiMatKhau):
        chay.lay_mat_khau(url, hoi=lambda _: "sai mãi mãi")
    assert MK not in capsys.readouterr().out


def test_chay_dung_lai_khi_loi_lien_tuc_va_khong_ghi_bi_mat_vao_log(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(chay, "FILE_LOG", tmp_path / "may_chu.log")
    assert chay.chay(1, MK, MA, False, nghi=0, lenh=[sys.executable, "-c", "print('lỗi khởi động'); raise SystemExit(3)"]) == 1
    log = (tmp_path / "may_chu.log").read_text(encoding="utf-8")
    assert log.count("Khởi động máy chủ") == 1 and "chưa kịp sẵn sàng" in log and "lỗi khởi động" in log
    assert MK not in log and MA not in log


def test_nap_cham_bao_lau_cung_doi_roi_moi_mo_trinh_duyet(tmp_path, monkeypatch, capsys):
    """Lỗi cũ: quá 90 giây là thôi đợi, không in đường dẫn và không mở trình duyệt. Rút ngắn thời gian để thử: máy chủ giả mất 4 giây mới trả lời."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        cong = s.getsockname()[1]
    gia = ("import time, http.server as h\ntime.sleep(4)\nclass K(h.BaseHTTPRequestHandler):\n def do_GET(self): self.send_response(200); self.end_headers()\n log_message = lambda *a: None\n"
           f"print('Application startup complete', flush=True)\ns = h.HTTPServer(('127.0.0.1', {cong}), K); s.timeout = 5\ns.handle_request()\ntime.sleep(1.5)\n")
    mo, that = [], chay._cho_san_sang
    monkeypatch.setattr(chay, "FILE_LOG", tmp_path / "may_chu.log")
    monkeypatch.setattr(chay.webbrowser, "open", lambda u: mo.append(u))
    monkeypatch.setattr(chay, "_cho_san_sang", lambda c, tt: that(c, tt, nhac=1))
    monkeypatch.setattr(chay.time, "sleep", (lambda ngu: lambda g: (_ for _ in ()).throw(KeyboardInterrupt) if g == 77 else ngu(g))(time.sleep))   # dừng sau lần chạy đầu
    with pytest.raises(KeyboardInterrupt):
        chay.chay(cong, MK, "K7P4-9QXM", True, nghi=77, lenh=[sys.executable, "-c", gia])
    ra = capsys.readouterr().out
    assert mo == [f"http://127.0.0.1:{cong}/#ma=K7P4-9QXM"] and "vẫn đang nạp" in ra and ra.index("Mã truy cập:    K7P4-9QXM") < ra.index("vẫn đang nạp") < ra.index("đã sẵn sàng") < ra.index("#ma=")              # đường dẫn chỉ hiện khi bấm vào đã mở được
    assert "K7P4" not in (tmp_path / "may_chu.log").read_text(encoding="utf-8")


def test_go_tay_ma_khong_can_dung_hoa_thuong_hay_gach_noi(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_MA_TRUY_CAP="K7P4-9QXM")
    for go in ("K7P4-9QXM", "k7p49qxm", " k7p4 9qxm "):
        with TestClient(api.app) as c:
            assert c.post("/vao", json={"ma": go}).status_code == 200 and c.get("/dang-ky").json()["detail"] == "Bạn cần đăng nhập."
    with TestClient(api.app) as c:
        assert c.post("/vao", json={"ma": "K7P4-9QXN"}).status_code == 403


def test_chia_se_trong_mang_nhan_dia_chi_ip_va_van_chan_ten_mien_la(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATBOT_HOST_CHO_PHEP", "")
    for bat in ("0", "1"):
        api = khoi(tmp_path, monkeypatch, CHATBOT_MA_TRUY_CAP=MA, CHATBOT_CHIA_SE=bat)
        with TestClient(api.app, base_url="http://127.0.0.1:8000") as c:
            for h in ("192.168.1.20:8000", "10.0.0.5:8000", socket.gethostname() + ":8000"):
                assert c.get("/", headers={"Host": h}).status_code == (200 if bat == "1" else 421), h
                assert c.get("/thong-ke", headers={"Host": h}).status_code == (401 if bat == "1" else 421)            # vẫn phải có mã truy cập
            for h in ("evil.example:8000", "192.168.1.20.evil.example", ""):
                assert c.get("/", headers={"Host": h}).status_code == 421, h
            assert c.post("/vao", json={"ma": MA}, headers={"Host": "192.168.1.20:8000", "Origin": "http://evil.example"}).status_code == (403 if bat == "1" else 421)


def test_admin_mat_khau_mau_khong_dang_nhap_duoc_tu_may_khac(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_CHIA_SE="1")
    ad = {"ten": "admin", "mat_khau": "12345"}
    with TestClient(api.app, base_url="http://192.168.1.20:8000", client=("192.168.1.33", 5000)) as xa:
        r = xa.post("/dang-nhap", json=ad)
        assert r.status_code == 403 and "mật khẩu mẫu" in r.json()["detail"] and "ma" not in r.json() and api.app.state.kho._phien == {}
        assert xa.post("/dang-nhap", json={"ten": "sinhvien1", "mat_khau": "12345"}).status_code == 200              # sinh viên thì vào được
        assert xa.get("/suc-khoe").json()["may_khac"] is True and xa.get("/thong-ke").status_code == 403
        api.app.state.kho.doi_mat_khau("admin", "mật khẩu riêng 9")
        assert xa.post("/dang-nhap", json={"ten": "admin", "mat_khau": "mật khẩu riêng 9"}).json()["vai_tro"] == "admin"
    with TestClient(khoi(tmp_path / "..", monkeypatch).app) as gan:
        assert gan.get("/suc-khoe").json()["may_khac"] is False


def test_soi_file_lech_ban(tmp_path, monkeypatch, capsys):
    import shutil
    assert chay.file_lech_ban() == []                                            # bộ mã hiện tại khớp nhau, không báo nhầm
    shutil.copytree(GOC / "backend", tmp_path / "backend", ignore=shutil.ignore_patterns("__pycache__"))

    def sua(ten, cu, moi):
        p = tmp_path / "backend" / ten
        p.write_text(p.read_text(encoding="utf-8").replace(cu, moi, 1) if cu.endswith("\n") else p.read_text(encoding="utf-8").replace(cu, moi), encoding="utf-8")
    sua("tu_van/giai_thich.py", "dien_giai_khong_lop", "ten_cu")
    sua("an_toan/bao_mat.py", "def kiem_chung_lop", "def ten_cu")
    sua("an_toan/nhat_ky.py", "from backend.an_toan import mat_ma\n", "from backend.an_toan import mat_ma\nfrom backend.an_toan import file_khong_co\n")
    loi = "\n".join(chay.file_lech_ban(tmp_path))
    assert "giai_thich.py là bản cũ (thiếu dien_giai_khong_lop, hoi_thoai.py cần)" in loi and "bao_mat.py là bản cũ (thiếu kiem_chung_lop" in loi
    assert "thiếu file backend/an_toan/file_khong_co.py" in loi
    monkeypatch.setattr(chay, "file_lech_ban", lambda: ["x.py là bản cũ"])
    monkeypatch.setattr(chay, "lay_mat_khau", lambda *_: pytest.fail("không được hỏi mật khẩu khi file lệch bản"))
    assert chay.main(["--khong-mo"]) == 1 and "x.py là bản cũ" in capsys.readouterr().out


def test_chay_that_tu_khoi_dong_lai_va_giu_nguyen_ma(tmp_path):
    """Chạy chay.py như người dùng, giết máy chủ giữa chừng, máy chủ sống lại với cùng mã."""
    import os
    import urllib.request
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        cong = s.getsockname()[1]
    env = {**os.environ, "CHATBOT_MAT_KHAU": MK, "CHATBOT_LOG_DB": f"sqlite:///{tmp_path / 'nk.db'}", "CHATBOT_NLU": "tfidf",
           "CHATBOT_MANIFEST": str(tmp_path / "tv.json"), "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "CHATBOT_HOST_CHO_PHEP": ""}
    ma_nguon = ("import chay, pathlib; chay.FILE_LOG = pathlib.Path(r'%s'); raise SystemExit(chay.main(['--khong-mo', '--cong', '%d']))"
                % (tmp_path / "may_chu.log", cong))
    p = subprocess.Popen([sys.executable, "-c", ma_nguon], cwd=GOC, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    dong = []
    threading.Thread(target=lambda: dong.extend(iter(p.stdout.readline, "")), daemon=True).start()

    def cho(dk, giay=60):
        het = time.time() + giay
        while time.time() < het:
            if dk():
                return True
            time.sleep(0.2)
        raise AssertionError("".join(dong))
    mo = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def thu(ma):
        try:
            return mo.open(urllib.request.Request(f"http://127.0.0.1:{cong}/thong-ke", headers={"X-Ma-Truy-Cap": ma}), timeout=2).status
        except urllib.error.HTTPError as e:
            return e.code
        except OSError:
            return 0
    try:
        cho(lambda: any("#ma=" in d for d in dong))
        ma = re.search(r"#ma=(\S+)", "".join(dong)).group(1)
        assert re.fullmatch(r"[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}", ma)
        dau = next(i for i, d in enumerate(dong) if ma in d)
        assert "Mã truy cập" in dong[dau] and dau < next(i for i, d in enumerate(dong) if "Started server process" in d)       # mã hiện ngay lúc bắt đầu, chưa cần nạp xong
        assert thu(ma) == 200 and thu("sai") == 401
        pid = int(re.search(r"Started server process \[(\d+)\]", "".join(dong)).group(1))
        os.kill(pid, 9)
        cho(lambda: "".join(dong).count("Started server process") == 2 and thu(ma) == 200)
        log = (tmp_path / "may_chu.log").read_text(encoding="utf-8")
        assert ma not in log and MK not in log
    finally:
        p.terminate()
        m = re.findall(r"Started server process \[(\d+)\]", "".join(dong))
        for x in m[-1:]:
            try:
                os.kill(int(x), 9)
            except OSError:
                pass


# =============================================================== E. giao diện thật
@pytest.fixture
def may_chu_khoa(tmp_path, monkeypatch):
    import uvicorn
    api = khoi(tmp_path, monkeypatch, CHATBOT_MA_TRUY_CAP=MA, CHATBOT_MAT_KHAU=MK)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        cong = s.getsockname()[1]
    sv = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=cong, log_level="warning"))
    th = threading.Thread(target=sv.run, daemon=True)
    th.start()
    while not sv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{cong}", api
    sv.should_exit = True
    th.join(10)


@phan_b
def test_giao_dien_mo_bang_duong_dan_co_ma_roi_dong_y_gui_gemini(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    g = gan_agent(api, tra("ngoai_pham_vi", "het_cho", 0.95))
    page = trinh_duyet.new_context().new_page()
    ngoai = []
    page.on("request", lambda r: None if r.url.startswith(url) or r.url.startswith("data:") else ngoai.append(r.url))
    page.goto(url)                                                               # không có mã: bị chặn bằng hộp nhập
    page.wait_for_selector("#hop-khoa[open]")
    page.keyboard.press("Escape")
    assert page.locator("#hop-khoa[open]").count() == 1
    page.fill("#ma-vao", "sai")
    page.click("#hop-khoa .chinh")
    page.wait_for_selector("#loi-khoa:has-text('không đúng')")
    page.fill("#ma-vao", f"{url}/#ma={MA}")                                      # dán cả đường dẫn cũng được
    page.click("#hop-khoa .chinh")
    page.wait_for_selector(".dau-trang")
    page.wait_for_selector(".ghi-rieng-tu:not([hidden])")
    assert "bấm đồng ý" in page.inner_text(".ghi-rieng-tu") and "mã hóa" in page.inner_text(".ghi-rieng-tu")

    page.fill("#o", LA)
    page.press("#o", "Enter")
    page.wait_for_selector(".xin-gemini")
    assert page.inner_text(".xin-gemini dd >> nth=0") == LA and g.goi == []
    page.reload()                                                                # tải lại trang: vẫn còn lời xin phép, vẫn chưa gửi
    page.wait_for_selector(".xin-gemini")
    assert g.goi == []
    page.click(".xin-gemini button:has-text('Đồng ý gửi')")
    page.wait_for_selector(".nd:has-text('NOI DUNG HET CHO')")
    assert len(g.goi) == 2
    page.fill("#o", LA + " hai")
    page.press("#o", "Enter")
    page.wait_for_selector(".xin-gemini")
    page.click(".xin-gemini button:has-text('Không gửi')")
    page.wait_for_timeout(300)
    assert len(g.goi) == 2
    page.fill("#o", CAU)                                                         # bot trả lời được: chỉ một nút nhỏ, bấm mới hiện câu sẽ gửi
    page.press("#o", "Enter")
    page.wait_for_selector(".luot.bot .nd:has-text('Học kỳ 5')")
    page.click("button.xin-gemini.gon")
    assert page.inner_text(".xin-gemini dd >> nth=0") == CAU and len(g.goi) == 2
    assert ngoai == []                                                           # trang không gọi ra bất kỳ máy nào khác (kể cả phông chữ)
    assert page.evaluate("document.fonts.check('16px \"Be Vietnam Pro\"')") and MA not in page.evaluate("document.cookie")


@phan_b
def test_giao_dien_ma_tren_thanh_dia_chi_bien_mat_va_tin_cho_duoc_gui_sau_khi_nhap_lai_ma(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    ctx = trinh_duyet.new_context()
    page = ctx.new_page()
    page.goto(f"{url}/#ma={MA}")
    page.wait_for_selector(".dau-trang")
    assert page.url == url + "/"
    ctx.clear_cookies()                                                          # như khi máy chủ chạy lại với mã mới
    page.fill("#o", CAU)
    page.press("#o", "Enter")
    page.wait_for_selector("#hop-khoa[open]")
    assert page.locator(".luot.toi.chua-gui").count() == 1
    page.fill("#ma-vao", MA)
    page.click("#hop-khoa .chinh")
    page.wait_for_selector(".luot.bot .nd:has-text('Học kỳ 5')", timeout=20000)
    assert page.locator(".luot.toi").count() == 1 and page.locator(".luot.toi.chua-gui").count() == 0


@phan_b
def test_giao_dien_cho_gemini_lau_hoi_cau_moi_thi_tra_loi_ngay(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    tha = threading.Event()

    def cham(*a):
        tha.wait(30)
        return tra("ngoai_pham_vi", "het_cho", 0.95)
    api.app.state.agent = api.app.state.ht.agent = tao(cham)
    page = trinh_duyet.new_context().new_page()
    page.goto(f"{url}/#ma={MA}")
    page.wait_for_selector(".dau-trang")
    try:
        for cach in ("nut", "cau moi"):
            page.fill("#o", LA)
            page.press("#o", "Enter")
            page.wait_for_selector(".xin-gemini button:has-text('Đồng ý gửi')")
            page.click(".xin-gemini button:has-text('Đồng ý gửi')")
            page.wait_for_selector(".dem-giay:has-text('Đã chờ')", timeout=8000)
            if cach == "nut":
                page.click("button:has-text('Không chờ nữa')")
            else:
                page.fill("#o", CAU)
                page.press("#o", "Enter")
                page.wait_for_selector(".luot.bot .nd:has-text('Học kỳ 5')", timeout=10000)
            page.wait_for_selector(".luot.bot .nd:has-text('Đã thôi chờ Gemini')")
            assert page.locator(".dem-giay").count() == 0
    finally:
        tha.set()
    page.wait_for_timeout(500)
    assert page.locator(".nd:has-text('NOI DUNG HET CHO')").count() == 0
