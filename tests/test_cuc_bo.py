"""Lớp bảo mật cho chế độ chạy cục bộ (127.0.0.1, không đưa lên web).

Mối nguy chính ở chế độ này không phải người lạ trên mạng, mà là TRANG WEB LẠ trong trình duyệt của bạn: trang đó có thể bảo
trình duyệt gọi tới http://127.0.0.1:8000 (gửi tin, xóa phiên, đọc lịch sử). Nên: chỉ nhận Host của chính máy, chỉ nhận yêu cầu
ghi cùng nguồn, cho người dùng tự xóa dữ liệu, và tự dọn nhật ký cũ.
"""
import datetime as dt
import importlib
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.an_toan import nhat_ky

TRANG_XAU = {"Origin": "https://trang-xau.example"}


def khoi(tmp_path, monkeypatch, **env):
    monkeypatch.setenv("CHATBOT_NLU", "tfidf")
    monkeypatch.setenv("CHATBOT_LOG_DB", f"sqlite:///{tmp_path / 'nk.db'}")
    monkeypatch.setenv("CHATBOT_MANIFEST", str(tmp_path / "toan_ven.json"))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from backend import api
    importlib.reload(api)
    return api


def so_luot(api):
    with Session(api.app.state.engine_nk) as nk:
        return nk.query(nhat_ky.LuotChat).count(), nk.query(nhat_ky.PhienLuu).count()


# ---------------------------------------------------------------- Host: chặn DNS rebinding
def test_host_la_bi_tu_choi_con_host_cua_may_thi_qua(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        for h in ("evil.example", "evil.example:8000", "127.0.0.1.evil.example", "localhost.evil.example:8000", ""):
            for duong in ("/", "/suc-khoe", "/static/app.js"):
                r = c.get(duong, headers={"Host": h})
                assert r.status_code == 421, (h, duong)
        for h in ("127.0.0.1:8000", "127.0.0.1", "localhost:8000", "LOCALHOST", "[::1]:8000"):
            assert c.get("/suc-khoe", headers={"Host": h}).status_code == 200, h


def test_host_bi_chan_thi_khong_cham_toi_du_lieu(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        r = c.post("/chat", json={"cau": "mình khóa 2023, kỳ 5 nên học gì?"}, headers={"Host": "evil.example:8000"})
        assert r.status_code == 421 and so_luot(api) == (0, 0)
        assert c.get("/phien/" + "a" * 8 + "-" + "b" * 27, headers={"Host": "evil.example"}).status_code == 421


def test_host_cho_phep_them_bang_bien_moi_truong(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_HOST_CHO_PHEP="may-toi.lan, khac.lan")
    with TestClient(api.app) as c:
        assert c.get("/suc-khoe", headers={"Host": "may-toi.lan:8000"}).status_code == 200
        assert c.get("/suc-khoe", headers={"Host": "la.example"}).status_code == 421


# ---------------------------------------------------------------- Origin: chặn trang lạ gọi yêu cầu ghi
def test_yeu_cau_ghi_tu_trang_web_khac_bi_tu_choi(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        for nguon in ("https://trang-xau.example", "null", "http://127.0.0.1:9999", "http://testserver.evil.example"):
            r = c.post("/chat", json={"cau": "xin chào"}, headers={"Origin": nguon})
            assert r.status_code == 403, nguon
        assert so_luot(api) == (0, 0)
        ok = c.post("/chat", json={"cau": "xin chào"}).json()                      # không có Origin: script/curl của bạn vẫn dùng được
        assert c.post("/chat", json={"cau": "xin chào"}, headers={"Origin": "http://testserver"}).status_code == 200   # cùng nguồn
        for m in ("post", "delete"):
            r = getattr(c, m)(f"/phien/{ok['phien_id']}" + ("/ket-thuc" if m == "post" else ""), headers=TRANG_XAU,
                              **({"json": {"ket_qua": "thanh_cong"}} if m == "post" else {}))
            assert r.status_code == 403
        assert c.get(f"/phien/{ok['phien_id']}").status_code == 200               # chưa bị xóa


def test_nguon_trong_cors_duoc_phep(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch, CHATBOT_CORS="https://tin-cay.example")
    with TestClient(api.app) as c:
        assert c.post("/chat", json={"cau": "xin chào"}, headers={"Origin": "https://tin-cay.example"}).status_code == 200
        assert c.post("/chat", json={"cau": "xin chào"}, headers=TRANG_XAU).status_code == 403


# ---------------------------------------------------------------- xóa phiên
def test_xoa_phien_xoa_het_va_khong_ton_thuong_phien_khac(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        a = c.post("/chat", json={"cau": "mình khóa 2023, kỳ 5 nên học gì?", "ma_yeu_cau": "ma-a-1"}).json()
        c.post("/chat", json={"cau": "xếp thời khóa biểu giúp mình", "phien_id": a["phien_id"], "ma_yeu_cau": "ma-a-2"})
        b = c.post("/chat", json={"cau": "xin chào", "ma_yeu_cau": "ma-b-1"}).json()
        assert so_luot(api) == (3, 2)
        r = c.delete("/phien/" + a["phien_id"])
        assert r.status_code == 200 and r.json() == {"ok": True, "da_xoa_luot": 2}
        assert so_luot(api) == (1, 1)
        assert c.get("/phien/" + a["phien_id"]).status_code == 404 and c.get("/phien/" + b["phien_id"]).status_code == 200
        assert c.delete("/phien/" + a["phien_id"]).status_code == 404                     # xóa lần hai
        assert not [v for v in api._DA_XU_LY.values() if v.phien_id == a["phien_id"]]     # kết quả đệm trong RAM cũng bị xóa
        lai = c.post("/chat", json={"cau": "mình khóa 2023, kỳ 5 nên học gì?", "ma_yeu_cau": "ma-a-1"}).json()
        assert lai["phien_id"] != a["phien_id"]                                           # gửi lại mã cũ không "sống lại" phiên đã xóa


@pytest.mark.parametrize("ma", ["không-phải-uuid", "..%2F..%2Fnhat_ky.db", "a" * 36, "00000000-0000-0000-0000-000000000000"])
def test_xoa_phien_id_la_khong_xoa_gi(tmp_path, monkeypatch, ma):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        c.post("/chat", json={"cau": "xin chào"})
        assert c.delete("/phien/" + ma).status_code in (404, 405)
        assert so_luot(api) == (1, 1)


# ---------------------------------------------------------------- tự dọn nhật ký cũ khi khởi động
def tao_phien_cu(tmp_path, so_ngay_truoc, pid):
    eng = nhat_ky.tao_engine(f"sqlite:///{tmp_path / 'nk.db'}")
    with Session(eng) as nk:
        p = nhat_ky.luu_phien(nk, pid, {}, None)
        nk.add(nhat_ky.LuotChat(phien_id=pid, thu_tu=1, cau="cũ", tra_loi="cũ", thoi_gian_ms=1.0))
        nk.commit()
        p.cap_nhat = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(days=so_ngay_truoc)
        nk.commit()
    eng.dispose()


@pytest.mark.parametrize("env,con_lai,giu", [
    ({"CHATBOT_GIU_NGAY": "30"}, {"p10"}, 30),
    ({"CHATBOT_GIU_NGAY": "0"}, {"p10", "p50", "p100"}, 0),
    ({"CHATBOT_GIU_NGAY": "abc"}, {"p10", "p50"}, 90),
    ({}, {"p10", "p50"}, 90),
])
def test_tu_xoa_nhat_ky_cu_khi_khoi_dong(tmp_path, monkeypatch, env, con_lai, giu):
    ids = {"p10": "10000000-0000-0000-0000-000000000000", "p50": "50000000-0000-0000-0000-000000000000",
           "p100": "00000000-0000-0000-0000-000000000100"}
    for ten, ngay in (("p10", 10), ("p50", 50), ("p100", 100)):
        tao_phien_cu(tmp_path, ngay, ids[ten])
    monkeypatch.delenv("CHATBOT_GIU_NGAY", raising=False)
    api = khoi(tmp_path, monkeypatch, **env)
    with TestClient(api.app) as c:
        assert c.get("/suc-khoe").json()["giu_ngay"] == giu
        for ten in ids:
            assert (c.get("/phien/" + ids[ten]).status_code == 200) == (ten in con_lai), ten


# ---------------------------------------------------------------- giao diện và cách chạy
def test_giao_dien_co_nut_xoa_khong_luu_ban_sao_o_localstorage_va_tat_nhat_ky_truy_cap():
    goc = Path(__file__).resolve().parents[1]
    app_js = (goc / "frontend" / "app.js").read_text(encoding="utf-8")
    html = (goc / "frontend" / "index.html").read_text(encoding="utf-8")
    assert 'id="xoa-phien"' in html and 'id="xoa-kt"' in html
    assert "localStorage.setItem(K_BANSAO" not in app_js and "sessionStorage.setItem(K_BANSAO" in app_js   # máy dùng chung không để lại hội thoại
    assert 'method: "DELETE"' in app_js and "giu_ngay" in app_js
    assert "--no-access-log" in (goc / "chay.py").read_text(encoding="utf-8")                # mã phiên nằm trong URL, không ghi vào may_chu.log
