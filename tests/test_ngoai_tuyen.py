"""Kiểm thử khả năng chạy khi mất mạng / máy chủ không chạy.

Phần A (luôn chạy): máy chủ KHÔNG cần Internet; nạp mô hình luôn offline và tự lùi về TF-IDF khi PhoBERT hỏng.
Phần B (cần trình duyệt Playwright; tự bỏ qua nếu máy chưa cài): giao diện giữ tin nhắn khi mất kết nối, tự gửi lại khi có mạng
         lại mà KHÔNG bị xử lý hai lần, hiện bản lưu và mở được trang khi máy chủ tắt hẳn.
"""
import importlib
import json
import os
import socket
import threading
import time

import pytest

os.environ["CHATBOT_NLU"] = "tfidf"
from fastapi.testclient import TestClient

from backend.hieu_cau import nhan_dien


# =============================================================== A. không cần Internet
def test_may_chu_chay_tron_ven_khi_chan_moi_ket_noi_mang(tmp_path, monkeypatch):
    noi_bo = ("127.0.0.1", "::1", "localhost")                              # vòng lặp sự kiện của asyncio cần kết nối nội bộ (đặc biệt trên Windows)

    def chan(goc):
        def thay(*a, **k):
            diem = a[1] if goc in (socket.socket.connect, socket.socket.connect_ex) else a[0]
            host = diem[0] if isinstance(diem, tuple) else diem
            if host in noi_bo:
                return goc(*a, **k)
            raise OSError(f"mạng bị chặn trong bài test: {host}")
        return thay
    for ten in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, ten, chan(getattr(socket.socket, ten)))
    monkeypatch.setattr(socket, "getaddrinfo", chan(socket.getaddrinfo))
    monkeypatch.setattr(socket, "create_connection", chan(socket.create_connection))
    monkeypatch.setenv("CHATBOT_LOG_DB", f"sqlite:///{tmp_path / 'nk.db'}")
    monkeypatch.setenv("CHATBOT_MANIFEST", str(tmp_path / "m.json"))
    from backend import api
    importlib.reload(api)
    with TestClient(api.app) as c:
        a = c.post("/chat", json={"cau": "mình khóa 2023 kỳ 5 nên học gì"}).json()
        assert a["tra_loi"] and "Học kỳ 5" in a["tra_loi"]
        b = c.post("/chat", json={"cau": "xếp thời khóa biểu giúp mình", "phien_id": a["phien_id"]}).json()
        assert "Lịch này chưa được đăng ký" in b["tra_loi"]
        assert c.get("/thong-ke").json()["so_luot"] == 2 and c.get("/suc-khoe").json()["ok"]


@pytest.fixture
def thu_muc_phobert_gia(tmp_path):
    (tmp_path / "cau_hinh.json").write_text(json.dumps({"nhan": ["a"], "nguong": 0.5}), encoding="utf-8")
    return tmp_path


def test_phobert_hong_thi_che_do_auto_lui_ve_tfidf(thu_muc_phobert_gia, monkeypatch):
    class Hong:
        def __init__(self, *a, **k):
            raise OSError("file mô hình bị hỏng")
    monkeypatch.setattr(nhan_dien, "NhanDienPhoBERT", Hong)
    assert nhan_dien.tao_nhan_dien("auto", thu_muc_phobert_gia).ten == "tfidf"
    with pytest.raises(OSError):
        nhan_dien.tao_nhan_dien("phobert", thu_muc_phobert_gia)          # chọn rõ PhoBERT thì phải báo lỗi thật, không im lặng đổi mô hình


def test_thieu_thu_vien_phobert_thi_auto_lui_ve_tfidf_con_phobert_ro_thi_bao_loi(thu_muc_phobert_gia, monkeypatch):
    class ThieuLib:
        def __init__(self, *a, **k):
            raise ImportError("No module named 'torch'")
    monkeypatch.setattr(nhan_dien, "NhanDienPhoBERT", ThieuLib)
    assert nhan_dien.tao_nhan_dien("auto", thu_muc_phobert_gia).ten == "tfidf"
    with pytest.raises(RuntimeError, match="pip install"):
        nhan_dien.tao_nhan_dien("phobert", thu_muc_phobert_gia)


def test_nap_phobert_luon_dat_che_do_offline_truoc_khi_nhap_thu_vien(thu_muc_phobert_gia, monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("TRANSFORMERS_OFFLINE", raising=False)
    try:
        nhan_dien.NhanDienPhoBERT(thu_muc_phobert_gia)
    except Exception:
        pass                                                              # thư mục giả không phải mô hình thật, chỉ cần xem cờ đã đặt
    assert os.environ.get("HF_HUB_OFFLINE") == "1" and os.environ.get("TRANSFORMERS_OFFLINE") == "1"
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("TRANSFORMERS_OFFLINE", raising=False)


def test_service_worker_va_trang_chu_phuc_vu_dung(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATBOT_LOG_DB", f"sqlite:///{tmp_path / 'nk.db'}")
    monkeypatch.setenv("CHATBOT_MANIFEST", str(tmp_path / "m.json"))
    from backend import api
    importlib.reload(api)
    with TestClient(api.app) as c:
        r = c.get("/sw.js")
        assert r.status_code == 200 and "javascript" in r.headers["content-type"] and r.headers["cache-control"] == "no-cache"
        ma = r.text.split("*/", 1)[1]                                         # bỏ phần chú thích đầu file
        assert 'u.pathname === "/" || u.pathname.startsWith("/static/")' in ma
        assert "/chat" not in ma and "/phien" not in ma                       # API không bao giờ bị lưu đệm
        assert 'id="mat-mang"' in c.get("/").text and "Trong lúc chờ, bạn có thể tự làm" in c.get("/").text


# =============================================================== B. giao diện trong trình duyệt thật
try:
    from playwright import sync_api
except ImportError:                                                           # máy chưa cài: chỉ bỏ qua phần B, phần A vẫn chạy
    sync_api = None
phan_b = pytest.mark.skipif(sync_api is None, reason="chưa cài playwright (pip install playwright, rồi playwright install chromium)")


@pytest.fixture(scope="module")
def may_chu(tmp_path_factory):
    import uvicorn
    tmp = tmp_path_factory.mktemp("ui")
    mp = pytest.MonkeyPatch()
    mp.setenv("CHATBOT_LOG_DB", f"sqlite:///{tmp / 'nk.db'}")
    mp.setenv("CHATBOT_MANIFEST", str(tmp / "m.json"))
    from backend import api
    importlib.reload(api)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    cong = s.getsockname()[1]
    s.close()
    sv = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=cong, log_level="warning"))
    th = threading.Thread(target=sv.run, daemon=True)
    th.start()
    for _ in range(100):
        if sv.started:
            break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{cong}", api, sv, th
    sv.should_exit = True
    th.join(timeout=10)
    mp.undo()


@pytest.fixture
def trinh_duyet():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:
            pytest.skip(f"chưa cài trình duyệt cho Playwright: {e}")
        moi = b.new_context

        def khach(**kw):                                       # các test hội thoại vào thẳng khung chat như người chưa đăng nhập
            ctx = moi(**kw)
            ctx.add_init_script("sessionStorage.setItem('vao_khong_dang_nhap', '1')")
            return ctx
        b.new_context, b.new_context_that = khach, moi         # new_context_that: mở trang như lần đầu, thấy màn hình đăng nhập
        yield b
        b.close()


def so_luot_server(api):
    from sqlalchemy.orm import Session
    from backend.an_toan import nhat_ky
    with Session(api.app.state.engine_nk) as nk:
        return nk.query(nhat_ky.LuotChat).count()


@phan_b
def test_mat_mang_giu_tin_nhan_roi_tu_gui_lai_dung_mot_lan(may_chu, trinh_duyet):
    url, api, _, _ = may_chu
    ctx = trinh_duyet.new_context()
    page = ctx.new_page()
    page.goto(url)
    page.wait_for_selector("#o")
    truoc = so_luot_server(api)
    ctx.set_offline(True)
    page.fill("#o", "mình khóa 2023, kỳ 5 nên học gì?")
    page.press("#o", "Enter")
    page.wait_for_selector("#mat-mang:not([hidden])", timeout=20000)             # trình duyệt báo offline là hiện ngay
    page.wait_for_selector(".luot.toi.chua-gui", timeout=20000)                  # hết 3 lần tự thử lại thì tin được đánh dấu "chưa gửi"
    assert page.locator(".luot.toi.chua-gui").count() == 1
    assert "Trong lúc chờ" in page.inner_text("#mat-mang")
    assert so_luot_server(api) == truoc
    ctx.set_offline(False)                                                         # trình duyệt báo "online": giao diện tự kiểm tra và gửi lại
    page.wait_for_selector(".luot.bot .nd:has-text('Học kỳ 5')", timeout=15000)
    assert page.locator("#mat-mang").is_hidden() and page.locator(".luot.toi.chua-gui").count() == 0
    assert so_luot_server(api) == truoc + 1                                       # đúng một lượt, không nhân đôi
    ctx.close()


@phan_b
def test_phan_hoi_bi_mat_giua_duong_khong_nhan_doi_luot(may_chu, trinh_duyet):
    """Máy chủ ĐÃ xử lý nhưng phản hồi không về tới trình duyệt: giao diện thử lại cùng mã yêu cầu, máy chủ trả kết quả cũ."""
    url, api, _, _ = may_chu
    ctx = trinh_duyet.new_context()
    page = ctx.new_page()
    page.goto(url)
    page.wait_for_selector("#o")
    truoc = so_luot_server(api)
    dem = {"n": 0}

    def cat_phan_hoi(route):
        dem["n"] += 1
        if dem["n"] == 1:
            route.fetch()                                                         # máy chủ nhận và xử lý xong...
            route.abort("connectionreset")                                        # ...nhưng trình duyệt không nhận được phản hồi
        else:
            route.continue_()
    page.route("**/chat", cat_phan_hoi)
    page.fill("#o", "mình khóa 2024, kỳ 3 nên học gì?")
    page.press("#o", "Enter")
    page.wait_for_selector(".luot.bot .nd:has-text('Học kỳ 3')", timeout=20000)
    assert dem["n"] >= 2 and so_luot_server(api) == truoc + 1
    ctx.close()


@phan_b
def test_nut_xoa_cuoc_tro_chuyen_xoa_o_may_chu_va_giao_dien_ve_man_hinh_dau(may_chu, trinh_duyet):
    url, api, _, _ = may_chu
    page = trinh_duyet.new_context(viewport={"width": 1280, "height": 800}).new_page()
    page.goto(url)
    page.wait_for_selector(".ghi-rieng-tu:not([hidden])", timeout=10000)
    assert "đã che" in page.inner_text(".ghi-rieng-tu") and "ngày" in page.inner_text(".ghi-rieng-tu")
    truoc = so_luot_server(api)
    page.fill("#o", "mình khóa 2023, kỳ 5 nên học gì?")
    page.press("#o", "Enter")
    page.wait_for_selector(".luot.bot .nd:has-text('Học kỳ 5')", timeout=20000)
    assert so_luot_server(api) == truoc + 1
    page.click("#xoa-phien")                                                      # lần 1: chỉ hỏi lại, chưa xóa
    assert "Bấm lần nữa" in page.inner_text("#xoa-phien") and so_luot_server(api) == truoc + 1
    page.click("#xoa-phien")                                                      # lần 2: xóa thật
    page.wait_for_selector(".dau-trang", timeout=10000)
    assert so_luot_server(api) == truoc
    assert page.locator(".luot.toi").count() == 0 and page.evaluate("sessionStorage.getItem('phien_id')") is None



@phan_b
def test_may_chu_tat_han_van_mo_duoc_trang_va_xem_lai_hoi_thoai(may_chu, trinh_duyet):
    url, api, sv, th = may_chu
    ctx = trinh_duyet.new_context()
    page = ctx.new_page()
    page.goto(url)
    page.fill("#o", "mình khóa 2023, kỳ 5 nên học gì?")
    page.press("#o", "Enter")
    page.wait_for_selector(".luot.bot .nd:has-text('Học kỳ 5')", timeout=15000)
    page.wait_for_function("navigator.serviceWorker.controller !== null || true")
    page.evaluate("navigator.serviceWorker.ready.then(() => true)")
    page.reload()                                                                  # để service worker nắm quyền trang
    page.wait_for_selector(".luot.bot .nd:has-text('Học kỳ 5')")
    sv.should_exit = True                                                          # tắt máy chủ
    th.join(timeout=10)
    page.reload()                                                                  # trang vẫn mở được nhờ bản đệm
    page.wait_for_selector("#mat-mang:not([hidden])", timeout=15000)
    assert page.locator(".luot.bot .nd:has-text('Học kỳ 5')").count() >= 1         # hội thoại cũ hiện từ bản lưu trên máy
    assert "Trong lúc chờ" in page.inner_text("#mat-mang")
    ctx.close()

