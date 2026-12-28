"""Kiểm thử backend bằng TestClient (không cần chạy server)."""
import os

import pytest

os.environ["CHATBOT_NLU"] = "tfidf"
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATBOT_LOG_DB", f"sqlite:///{tmp_path / 'nk.db'}")
    monkeypatch.setenv("CHATBOT_MANIFEST", str(tmp_path / "toan_ven.json"))
    import importlib
    from backend import api
    importlib.reload(api)
    with TestClient(api.app) as c:
        yield c


def chat(c, cau, phien_id=None):
    r = c.post("/chat", json={"cau": cau, "phien_id": phien_id, "nguoi_thu": "tester1"})
    assert r.status_code == 200, r.text
    return r.json()


def test_suc_khoe(client):
    assert client.get("/suc-khoe").json()["ok"]


def test_chat_giu_phien_va_nho_thong_tin(client):
    a = chat(client, "mình là sinh viên khóa 2023")
    pid = a["phien_id"]
    b = chat(client, "kỳ 5 nên học gì", pid)
    assert b["phien_id"] == pid and "Học kỳ 5" in b["tra_loi"]
    ct = client.get(f"/phien/{pid}").json()
    assert ct["bot_dang_nho"]["khoa"] == 2023 and ct["bot_dang_nho"]["hoc_ky"] == 5
    assert [x["cau"] for x in ct["lich_su"]] == ["mình là sinh viên khóa 2023", "kỳ 5 nên học gì"]


def test_hai_phien_doc_lap(client):
    a, b = chat(client, "khóa 2022 kỳ 3"), chat(client, "khóa 2025 kỳ 1")
    assert a["phien_id"] != b["phien_id"]
    assert client.get(f"/phien/{a['phien_id']}").json()["bot_dang_nho"]["khoa"] == 2022
    assert client.get(f"/phien/{b['phien_id']}").json()["bot_dang_nho"]["khoa"] == 2025


def test_phien_la_bi_tu_choi_va_cau_rong_bi_loi(client):
    assert client.post("/chat", json={"cau": "xin chào", "phien_id": "khong-co"}).status_code == 404
    assert client.post("/chat", json={"cau": ""}).status_code == 422
    assert client.post("/chat", json={"cau": "   "}).status_code == 422


def test_phan_hoi_va_ket_thuc_va_thong_ke(client):
    a = chat(client, "khóa 2023 kỳ 5 nên học gì")
    assert client.post("/phan-hoi", json={"luot_id": a["luot_id"], "huu_ich": True, "hieu_giai_thich": True}).status_code == 200
    assert client.post("/phan-hoi", json={"luot_id": 9999, "huu_ich": True}).status_code == 404
    assert client.post(f"/phien/{a['phien_id']}/ket-thuc", json={"ket_qua": "thanh_cong"}).status_code == 200
    assert client.post(f"/phien/{a['phien_id']}/ket-thuc", json={"ket_qua": "linh_tinh"}).status_code == 422
    tk = client.get("/thong-ke").json()
    assert tk["so_phien"] == 1 and tk["so_luot"] == 1 and tk["ty_le_phien_thanh_cong"] == 1.0
    assert tk["ty_le_huu_ich"] == 1.0 and tk["do_tre_ms"]["dat_duoi_2s"] == 1.0
    assert tk["ty_le_hieu_giai_thich"] in (1.0, None)


def test_xuat_log_csv_co_dau_tieng_viet(client):
    chat(client, "khóa 2023 kỳ 5 nên học gì")
    t = client.get("/xuat-log").text
    assert t.startswith("﻿") and "nên học gì" in t and "y_dinh_dung" in t.splitlines()[0]


def test_phien_duoc_luu_ben_vung_qua_khoi_dong_lai(tmp_path, monkeypatch):
    import importlib
    from backend import api
    monkeypatch.setenv("CHATBOT_LOG_DB", f"sqlite:///{tmp_path / 'nk.db'}")
    monkeypatch.setenv("CHATBOT_MANIFEST", str(tmp_path / "toan_ven.json"))
    importlib.reload(api)
    with TestClient(api.app) as c1:
        pid = chat(c1, "mình khóa 2024")["phien_id"]
    importlib.reload(api)
    with TestClient(api.app) as c2:
        assert chat(c2, "kỳ 3 nên học gì", pid)["phien_id"] == pid
        assert c2.get(f"/phien/{pid}").json()["bot_dang_nho"]["khoa"] == 2024


def test_trang_chu_va_truong_co_giai_thich(client):
    r = client.get("/")
    assert r.status_code == 200 and "Hệ thống đăng ký học cho sinh viên BCSE" in r.text
    a = chat(client, "khóa 2023 kỳ 5 nên học gì")
    assert "co_giai_thich" in a
