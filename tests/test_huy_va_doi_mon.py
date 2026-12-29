"""Hai cuộc trò chuyện thật chiều 28/12/2026: (A) đăng ký sau lịch của Gemini phải lấy đúng lịch đó, (B) thẻ hủy trong chat, (C) đổi môn trong một giao dịch,
(D) Gemini không được tự nhận đã làm, (E) trang đăng ký, (F) số chỗ tự cập nhật khi hai người tranh chỗ cuối. Chat chỉ mở trang và bỏ tích sẵn; chỉ nút xác nhận mới đăng ký hoặc hủy."""
import pytest
from fastapi.testclient import TestClient

from backend.dang_ky.kho import LoiDangKy
from backend.gemini import viet_tra_loi as v
from backend.hoi_thoai import KHONG_GUI_GEMINI
from test_agent import tra
from test_dang_ky import SV1, SV2, _mo, _vao_ui, goc, kho, vao  # noqa: F401
from test_lich_gemini import chay, nho, ra
from test_ngoai_tuyen import phan_b, trinh_duyet  # noqa: F401
from test_rieng_tu import khoi, may_chu_khoa  # noqa: F401
from test_viet import HaiBuoc, lam  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
POL, AET = "POL1001 1 (BJS2025)", "AET2017 1 (BSE+MJM20"
SAU_MON = ["CSE3010 1", "CSE3030 1", "CSE3036 1", "CSE3040 1", "CSE3050", "CSE3052"]
MOI = [("CSE3010", "1"), ("CSE3030", "1"), ("CSE3036", "1"), ("CSE3040", "1"), ("CSE3050", "1"), ("CSE3052", "1"), ("AET2017", "1")]
HUY_HET = "huỷ hết giúp mình các học phần vừa đăng ký"


class Phien:
    """Một cuộc trò chuyện đã đăng nhập, có lịch 7 môn gồm Tư tưởng Hồ Chí Minh."""
    def __init__(self, c, api, dau):
        self.c, self.api, self.dau = c, api, dau
        self.pid = None
        self.noi("Mình khóa 2023, kỳ 5 nên học gì?")
        self.noi("đăng ký giúp mình 20 tín chỉ cho kỳ này")
        assert sorted(self.lich()) == sorted(SAU_MON + [POL])

    def noi(self, cau):
        r = self.c.post("/chat", json={"cau": cau, "phien_id": self.pid}, headers=self.dau).json()
        self.pid = r["phien_id"]
        return r

    def lich(self):
        return nho(self.c, self.pid)["lop_chon"]

    def gemini_doi_mon(self):
        self.noi("xem môn nào có lớp vào thứ 2 thì đổi giúp mình nhé")
        _, k = chay(self.c, self.api, HaiBuoc(tra("xep_thoi_khoa_bieu"), ra(MOI)), "vậy thay môn tư tưởng hồ chí minh thành mô phỏng toán học nhé", self.pid, self.dau)
        return k

    def dang_ky(self, lop, huy=(), ma="yeu-cau-0001"):
        return self.c.post("/dang-ky/xac-nhan", json={"lop": list(lop), "huy": list(huy), "ma_yeu_cau": ma}, headers=self.dau)

    def dang_co(self):
        return sorted(self.api.app.state.kho.lop_cua(SV1[0]))


@pytest.fixture
def ph(tmp_path, monkeypatch):
    api = khoi(tmp_path, monkeypatch)
    with TestClient(api.app) as c:
        yield Phien(c, api, vao(c, SV1))


# =============================================================== A. đăng ký đúng lịch vừa hiện
@pytest.mark.parametrize("cau", ["ok giúp mình đăng ký học phần các môn trên nhé", "Đăng ký lịch này", "đăng ký các môn trên", "đăng ký ở đây", "đăng ký luôn", "đồng ý", "ok",
                                 "đăng ký giúp mình đi", "đăng ký giúp mình các môn trên, 20 tín"])
def test_xin_dang_ky_sau_lich_gemini_thi_lay_dung_lich_do_va_noi_ro_khac_gi(ph, cau):
    ph.gemini_doi_mon()
    d = ph.noi(cau)
    assert AET in ph.lich() and POL not in ph.lich()
    assert d["y_dinh"] == "hoi_dang_ky" and "thêm Mô phỏng toán học; bỏ Tư tưởng Hồ Chí Minh" in d["tra_loi"] and d["the"]["nut"] == "Sang trang đăng ký"
    x = ph.c.post("/dang-ky/xem-truoc", json={"phien_id": ph.pid}, headers=ph.dau).json()
    assert sorted(l["ma_lop"] for l in x["lop"]) == sorted(SAU_MON + [AET]) and x["huy"] == []
    assert ph.noi("ok")["y_dinh"] == "xin_dang_ky" and ph.dang_co() == []            # đồng ý trên thẻ: mở trang, chưa ghi gì


def test_khong_khac_gi_thi_mo_trang_luon_va_de_sau_thi_thoi(ph):
    d = ph.noi("đồng ý")
    assert d["y_dinh"] == "xin_dang_ky" and d["the"] is None
    ph.gemini_doi_mon()
    ph.noi("đăng ký lịch này")
    d = ph.noi("Để sau")
    assert d["y_dinh"] == "giu_lai" and ph.dang_co() == []


def test_da_dang_ky_mon_cu_roi_doi_lich_thi_de_nghi_bo_mon_cu(ph):
    assert ph.dang_ky(ph.lich()).status_code == 200
    ph.gemini_doi_mon()
    d = ph.noi("ok giúp mình đăng ký học phần các môn trên nhé")
    assert d["the"]["tieu_de"] == "Thêm 1 môn, hủy 1 môn đã đăng ký?"
    x = ph.c.post("/dang-ky/xem-truoc", json={"phien_id": ph.pid}, headers=ph.dau).json()
    assert [l["ma_lop"] for l in x["huy"]] == [POL] and {l["trang_thai"] for l in x["lop"]} == {"da_co", "duoc"}
    p = ph.dang_ky([AET], [POL], "yeu-cau-0002").json()
    assert [l["ma_lop"] for l in p["da_huy"]] == [POL] and ph.dang_co() == sorted(SAU_MON + [AET])
    assert ph.dang_ky([AET], [POL], "yeu-cau-0002").json() == p                      # gửi lại do mất mạng: không làm lần hai


# =============================================================== B. thẻ hủy
@pytest.mark.parametrize("cau", [HUY_HET, "hủy hết", "hủy tất cả môn vừa đăng ký", "xóa hết môn đã đăng ký", "hủy các môn đã đăng ký", "hủy đăng ký giúp mình", "huy het giup minh cac mon",
                                 "hủy giúp mình 7 môn vừa rồi", "mình không muốn đăng ký nữa", "rút hết học phần giúp mình"])
def test_moi_cach_noi_huy_het_deu_ra_the_va_chua_huy_gi(ph, cau):
    ph.dang_ky(ph.lich())
    d = ph.noi(cau)
    assert d["y_dinh"] == "xin_huy" and d["the"]["tieu_de"] == "Hủy 7 môn, 20 TC?" and d["the"]["nut"] == "Hủy 7 môn" and d["the"]["thoi"] == "Giữ lại"
    assert sorted(d["the"]["huy"]) == ph.dang_co() and len(ph.dang_co()) == 7 and d["xin_gemini"] is None
    kin = sum(ph.api.app.state.kho.tinh_trang(m)["con"] == 0 for m in ph.dang_co())
    assert kin and f"{kin} môn chỉ còn 1 chỗ, hủy rồi có thể không đăng ký lại được." in d["the"]["dong"]


@pytest.mark.parametrize("cau, con", [("hủy môn Tư tưởng Hồ Chí Minh", {POL}), ("bỏ đăng ký môn Tư tưởng Hồ Chí Minh", {POL}), ("hủy hết trừ Trí tuệ nhân tạo", set(SAU_MON + [POL]) - {"CSE3050"}),
                                      ("hủy các môn thứ 7", {"CSE3010 1", "CSE3052"}), ("hủy Khoa học dữ liệu và Trí tuệ nhân tạo", {"CSE3040 1", "CSE3050"})])
def test_huy_mot_phan_thi_the_chi_neu_dung_mon_do(ph, cau, con):
    ph.dang_ky(ph.lich())
    assert set(ph.noi(cau)["the"]["huy"]) == con


def test_mon_vua_dang_ky_la_phieu_gan_nhat_con_huy_het_la_tat_ca(ph):
    ph.dang_ky(SAU_MON)
    ph.dang_ky([AET], ma="yeu-cau-0002")
    assert ph.noi("hủy các môn vừa đăng ký")["the"]["huy"] == [AET]
    assert len(ph.noi(HUY_HET)["the"]["huy"]) == 7


def test_tra_loi_the_huy_bang_chu(ph):
    ph.dang_ky(ph.lich())
    ph.noi(HUY_HET)
    assert "chưa hủy môn nào" in ph.noi("Giữ lại")["tra_loi"]
    ph.noi(HUY_HET)
    assert ph.noi("đừng hủy")["y_dinh"] == "giu_lai"
    ph.noi(HUY_HET)
    d = ph.noi("ừ hủy đi")
    assert d["y_dinh"] == "mo_huy" and len(d["the"]["huy"]) == 7 and len(ph.dang_co()) == 7           # mở trang thôi, vẫn chưa hủy
    ph.noi("cảm ơn")
    assert ph.noi("ok")["y_dinh"] != "mo_huy"                                                          # thẻ chỉ sống một lượt


@pytest.mark.parametrize("cau", ["mình tên Huy, muốn đăng ký môn", "hủy lịch này đi", "bỏ môn Trí tuệ nhân tạo khỏi lịch", "lớp bị hủy thì sao", "bỏ qua Giải tích 1"])
def test_cau_khong_phai_huy_dang_ky_thi_khong_ra_the(ph, cau):
    ph.dang_ky(ph.lich())
    assert ph.noi(cau)["y_dinh"] != "xin_huy"


def test_chua_dang_nhap_chua_dang_ky_hoac_dot_dong(ph):
    assert "chưa đăng ký môn nào" in ph.noi("hủy hết đăng ký")["tra_loi"]
    ph.dang_ky(ph.lich())
    assert "không có môn nào khớp" in ph.noi("hủy Giải tích 1")["tra_loi"]
    ph.api.app.state.kho.dat_dot("admin", False)
    d = ph.noi(HUY_HET)
    assert "đang đóng" in d["tra_loi"] and d["the"] is None
    ph.dau = {}
    assert "đăng nhập" in ph.noi("hủy hết đăng ký")["tra_loi"]


@pytest.mark.parametrize("cau", ["mình đã đăng ký những môn nào", "mình đã đăng ký chưa", "đăng ký rồi có hủy được không", "đăng ký xong rồi thì xem ở đâu"])
def test_hoi_da_dang_ky_gi_thi_tra_loi_dung_va_khong_dua_cho_gemini(ph, cau):
    ph.dang_ky(ph.lich())
    d = ph.noi(cau)
    assert d["y_dinh"] == "xem_dang_ky" and "7 môn, 20 TC" in d["tra_loi"] and d["the"] is None and d["xin_gemini"] is None
    assert nho(ph.c, ph.pid)["gan_day"][-1]["dap"] == KHONG_GUI_GEMINI
    ph.dau = vao(ph.c, SV2)
    assert "Tư tưởng" not in ph.noi(cau)["tra_loi"]                                                    # người khác không thấy môn của người này


# =============================================================== C. đổi môn trong một giao dịch
def test_doi_mon_that_bai_thi_mon_cu_con_nguyen(kho):  # noqa: F811
    kho.xac_nhan("sinhvien1", [POL], "yeu-cau-0001")
    kho.sua_lop("admin", AET, dong=True)
    with pytest.raises(LoiDangKy):
        kho.xac_nhan("sinhvien1", [AET], "yeu-cau-0002", [POL])
    assert kho.lop_cua("sinhvien1") == [POL]
    with pytest.raises(LoiDangKy):
        kho.xac_nhan("sinhvien2", [], "yeu-cau-0003", [POL])                                           # không hủy được của người khác
    assert kho.lop_cua("sinhvien1") == [POL]
    kho.xac_nhan("sinhvien1", [], "yeu-cau-0004", [POL])
    assert kho.lop_cua("sinhvien1") == [] and kho.ket_qua({"ten": "sinhvien1", "ho_ten": "A"})["phieu"] == []


def test_goi_y_bo_mon_cu_khong_dung_toi_mon_khong_lien_quan(kho):  # noqa: F811
    kho.xac_nhan("sinhvien1", SAU_MON + [POL], "yeu-cau-0001")
    assert [x["ma_lop"] for x in kho.xem_truoc("sinhvien1", [AET])["huy"]] == [POL]                    # chỉ môn bị trùng giờ, không phải cả 6 môn kia


def test_gui_rong_bi_tu_choi(ph):
    assert ph.dang_ky([]).status_code == 422


# =============================================================== D. Gemini không được tự nhận đã làm
@pytest.mark.parametrize("cau", ["Mình đã bỏ tích các môn trong cửa sổ đăng ký học phần giúp bạn rồi nhé.", "Hiện tại chưa có môn nào được xác nhận đăng ký cả.", "Mình đã hủy đăng ký các môn giúp bạn.",
                                 "Mình đã xác nhận đăng ký cho bạn.", "Mình sẽ hủy các môn này ngay.", "Các môn đã được hủy thành công."])
def test_gemini_tu_nhan_da_lam_thi_bi_chan(lam, cau):  # noqa: F811
    assert v.loi_nang(lam(HUY_HET, "ngoai_pham_vi", hoc_ky=5), cau)


@pytest.mark.parametrize("cau", ["Bạn nhắn “hủy đăng ký” kèm tên môn, rồi tự bấm xác nhận nhé.", "Mình đã bỏ môn này khỏi danh sách gợi ý.", "Nếu hủy môn này, bạn có thể không đăng ký lại được."])
def test_cau_huong_dan_huy_binh_thuong_khong_bi_chan(lam, cau):  # noqa: F811
    assert v.loi_nang(lam(HUY_HET, "ngoai_pham_vi", hoc_ky=5), cau) == []


# =============================================================== E. trang đăng ký
@phan_b
def test_trang_dang_ky_the_huy_giu_lai_va_nut_quay_lai(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    kho, cho = api.app.state.kho, sync_api.expect  # noqa: F811
    kho.xac_nhan(SV1[0], SAU_MON + [POL], "yeu-cau-0001")
    t = trinh_duyet.new_context_that(viewport={"width": 1278, "height": 590}).new_page()
    loi = _mo(t, url)
    _vao_ui(t, SV1)
    cho(t.locator("#man-dn")).to_be_hidden()
    t.fill("#o", HUY_HET)
    t.press("#o", "Enter")
    cho(t.locator(".the h3")).to_have_text("Hủy 7 môn, 20 TC?")
    t.click(".the button:has-text('Hủy 7 môn')")
    cho(t.locator("#trang-dk")).to_be_visible()
    cho(t.locator("#log")).to_be_hidden()
    assert t.url.endswith("#dang-ky") and t.locator("dialog[open]").count() == 0
    cho(t.locator("#dk-chon .huy")).to_have_count(7)
    assert t.locator("#dk-mo input:checked").count() == 0 and len(kho.lop_cua(SV1[0])) == 7
    t.click("#dk-chon .huy:has-text('Trí tuệ nhân tạo') button")                                       # giữ lại một môn
    cho(t.locator("#dk-gui")).to_have_text("Xác nhận hủy 6 môn")
    t.click("#dk-gui")
    cho(t.locator("#dk-bao")).to_contain_text("Đã hủy 6 môn")
    assert kho.lop_cua(SV1[0]) == ["CSE3050"]
    t.go_back()                                                                                        # nút quay lại của trình duyệt về đúng cuộc trò chuyện
    cho(t.locator("#log")).to_be_visible()
    assert t.locator(".the button:not([disabled])").count() == 0                                       # thẻ cũ hết hiệu lực
    t.click("#mo-kq")
    cho(t.locator("#trang-kq .to-giay")).to_be_visible()
    t.reload()                                                                                         # tải lại vẫn ở trang kết quả
    cho(t.locator("#trang-kq .to-giay")).to_be_visible()
    assert loi == []


@phan_b
def test_giu_mon_cu_thi_mon_moi_trung_gio_nhuong_cho(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    kho, cho = api.app.state.kho, sync_api.expect  # noqa: F811
    kho.xac_nhan(SV1[0], [POL], "yeu-cau-0001")
    t = trinh_duyet.new_context_that().new_page()
    loi = _mo(t, url)
    _vao_ui(t, SV1)
    t.click("#mo-dk")
    o = lambda m: t.locator(f'#dk-mo input[value="{m}"]')                                              # noqa: E731
    assert o(AET).is_disabled() and o(POL).is_checked()
    o(POL).uncheck()
    o(AET).check()
    cho(t.locator("#dk-gui")).to_have_text("Xác nhận thay đổi")
    t.click("#dk-chon .huy button")
    assert o(POL).is_checked() and not o(AET).is_checked()
    khac = next(l.ma_lop for l in kho.lop.values() if l.ma_hoc_phan == "POL1001" and l.ma_lop != POL and kho.tinh_trang(l.ma_lop)["con"] > 0)
    o(khac).check()                                                                                    # chọn nhóm khác của môn đã đăng ký là đổi nhóm
    assert not o(POL).is_checked()
    o(khac).uncheck()                                                                                  # đổi ý: nhóm cũ được giữ lại, không bị hủy oan
    assert o(POL).is_checked() and t.locator("#dk-gui").is_disabled()
    o(khac).check()
    t.click("#dk-gui")
    cho(t.locator("#dk-bao")).to_contain_text("Đã hủy 1 môn")
    assert kho.lop_cua(SV1[0]) == [khac] and loi == []


# =============================================================== F. số chỗ tự cập nhật
def test_so_cho_khop_bang_day_du_va_phai_dang_nhap(ph):
    assert ph.c.get("/dang-ky/so-cho").status_code == 401
    ph.dang_ky(ph.lich())
    nho_, du = (ph.c.get(u, headers=ph.dau).json() for u in ("/dang-ky/so-cho", "/dang-ky/mon-mo"))
    assert nho_ == {"dot_mo": True, "lop": {x["ma_lop"]: [x["da_dang_ky"], x["si_so"], x["con"], x["dong"]] for x in du["lop"]}}


def _trang_dk(trinh_duyet, url, tk):  # noqa: F811
    t = trinh_duyet.new_context_that(viewport={"width": 1278, "height": 700}).new_page()
    t.loi = _mo(t, url)
    _vao_ui(t, tk)
    t.click("#mo-dk")
    sync_api.expect(t.locator("#trang-dk")).to_be_visible()
    t.o = lambda m: t.locator(f'#dk-mo input[value="{m}"]')
    return t


@phan_b
def test_hai_nguoi_tranh_cho_cuoi_thi_nguoi_sau_duoc_bao_ngay(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    kho, cho = api.app.state.kho, sync_api.expect  # noqa: F811
    a, b = _trang_dk(trinh_duyet, url, SV1), _trang_dk(trinh_duyet, url, SV2)
    a.o(POL).check()
    b.o(POL).check()
    b.o("CSE3052").check()
    a.click("#dk-gui")
    cho(a.locator("#dk-bao")).to_contain_text("Đã đăng ký 1 môn")
    cho(b.locator("#dk-bao")).to_contain_text("Tư tưởng Hồ Chí Minh (POL1001, nhóm 1) vừa hết chỗ", timeout=9000)      # không bấm gì, tự báo trong vài giây
    assert "không trùng lịch" in b.inner_text("#dk-bao") and not b.o(POL).is_checked() and b.o(POL).is_disabled() and b.o("CSE3052").is_checked()
    cho(b.locator("#dk-chon .chon")).to_have_count(1)
    b.click("#dk-gui")
    cho(b.locator("#dk-bao")).to_contain_text("Đã đăng ký 1 môn")                                      # các môn còn lại xác nhận được ngay lần đầu
    a.click("#dk-chon .co button")
    a.click("#dk-gui")
    cho(a.locator("#dk-bao")).to_contain_text("Đã hủy 1 môn")
    cho(b.o(POL)).to_be_enabled(timeout=9000)                                                          # người kia hủy: chỗ trống hiện lại
    assert kho.lop_cua(SV1[0]) == [] and a.loi == b.loi == []


@phan_b
def test_mon_moi_het_cho_thi_mon_cu_dang_dinh_huy_duoc_giu(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, api = may_chu_khoa
    kho, cho = api.app.state.kho, sync_api.expect  # noqa: F811
    kho.xac_nhan(SV1[0], [AET], "yeu-cau-0001")
    t = _trang_dk(trinh_duyet, url, SV1)
    t.o(AET).uncheck()
    t.o(POL).check()
    kho.xac_nhan(SV2[0], [POL], "yeu-cau-0002")
    t.evaluate("hoiCho()")
    cho(t.locator("#dk-bao")).to_contain_text("Mình giữ lại Mô phỏng toán học")
    assert t.o(AET).is_checked() and t.locator("#dk-gui").is_disabled() and kho.lop_cua(SV1[0]) == [AET] and t.loi == []


@phan_b
def test_mat_mang_luc_gui_thi_khong_bao_nham_la_het_cho(may_chu_khoa, trinh_duyet):  # noqa: F811
    """Máy chủ đã ghi nhận nhưng câu trả lời bị mất: chỗ cuối là do chính mình lấy, không được báo hết chỗ."""
    url, api = may_chu_khoa
    kho, cho = api.app.state.kho, sync_api.expect  # noqa: F811
    t = _trang_dk(trinh_duyet, url, SV1)
    t.o(POL).check()

    def mat(route):
        route.fetch()
        route.abort()
    t.route("**/dang-ky/xac-nhan", mat)
    t.click("#dk-gui")
    cho(t.locator("#dk-bao")).to_contain_text("Mất kết nối")
    t.unroute("**/dang-ky/xac-nhan")
    assert kho.lop_cua(SV1[0]) == [POL]
    t.evaluate("hoiCho()")
    cho(t.locator("#dk-chon .co")).to_have_count(1)                                                    # tự nhận ra môn đã đăng ký xong
    cho(t.locator("#dk-bao")).to_have_text("Lần gửi trước đã được ghi nhận, bạn không cần bấm lại.")
    assert t.loi == []


@phan_b
def test_chi_hoi_khi_dang_xem_trang_va_noi_ro_khi_mat_ket_noi(may_chu_khoa, trinh_duyet):  # noqa: F811
    url, _ = may_chu_khoa
    cho = sync_api.expect
    t = _trang_dk(trinh_duyet, url, SV1)
    dem = []
    t.on("request", lambda r: dem.append(r.url) if r.url.endswith("/so-cho") else None)
    cho(t.locator("#dk-gio")).to_contain_text("Số chỗ cập nhật lúc")
    t.wait_for_timeout(5600)
    assert len(dem) == 1
    t.route("**/dang-ky/so-cho", lambda r: r.abort())
    t.evaluate("hoiCho()")
    cho(t.locator("#dk-gio")).to_contain_text("có thể đã cũ")
    t.unroute("**/dang-ky/so-cho")
    t.click("#dong-dk")
    n = len(dem)
    t.wait_for_timeout(5600)
    assert len(dem) == n                                                                               # về trò chuyện thì ngừng hỏi
