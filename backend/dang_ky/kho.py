"""Kho đăng ký học phần của Hệ thống đăng ký học cho sinh viên BCSE (dữ liệu riêng, không đọc hay ghi hệ thống nào khác).

  * Dữ liệu gốc (môn, lớp, giờ học, sĩ số) lấy từ chatbot.db và không bao giờ bị sửa. Mọi thay đổi nằm riêng trong dang_ky.db:
    tài khoản, phiếu, lượt đăng ký, chỉnh sĩ số / đóng lớp của quản trị, và nhật ký thao tác.
  * Môn được đăng ký = môn có lớp mở kỳ này. Số chỗ còn lại = sĩ số - số đã đăng ký trong dữ liệu gốc - số đăng ký tại đây.
  * Tranh chỗ cuối: xac_nhan() khóa ghi (BEGIN IMMEDIATE) TRƯỚC khi đếm chỗ, nên hai người cùng bấm thì chỉ một người được.
  * Bot đọc bản sao dữ liệu trong RAM; dong_bo() cập nhật bản đó để câu "còn mấy chỗ" luôn khớp với đăng ký thật ở đây.

Đặt lại dữ liệu demo: tắt chatbot rồi xóa file dang_ky.db.
Đổi mật khẩu:  python -m backend.dang_ky.kho doi-mat-khau <tên đăng nhập>
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy import text

from backend.tu_van.giai_thich import nhan_lop, ten_thu, ten_tiet

# Tài khoản demo. Mật khẩu ngắn và công khai trong README vì chỉ chạy trên máy cá nhân với hồ sơ giả định; phải đổi trước khi cho máy khác truy cập.
MK_DEMO = "12345"
TAI_KHOAN_DEMO = (("sinhvien1", "sinh_vien", "Sinh viên 1"), ("sinhvien2", "sinh_vien", "Sinh viên 2"), ("admin", "admin", "Quản trị viên"))
_MK_BAN_TRUOC = {"sinhvien1": "SinhVien1@2026", "sinhvien2": "SinhVien2@2026", "admin": "Admin@2026"}   # dang_ky.db tạo từ bản trước: tự chuyển sang MK_DEMO
# Thông tin in trên phiếu kết quả. Là dữ liệu GIẢ, đừng thay bằng thông tin sinh viên thật vì mã nguồn nằm trên GitHub công khai.
HO_SO_DEMO = {"sinhvien1": {"ma_sv": "MAU0001", "ngay_sinh": "01/01/2005", "chuong_trinh": "Khoa học và Kỹ thuật máy tính", "khoa": "VJU2023"},
              "sinhvien2": {"ma_sv": "MAU0002", "ngay_sinh": "02/02/2006", "chuong_trinh": "Khoa học và Kỹ thuật máy tính", "khoa": "VJU2024"}}
HOC_KY = "Học kỳ 1, năm học 2026–2027"
TOI_DA_LOP, HAN_DANG_NHAP, SAI_TOI_DA, CUA_SO_SAI = 20, 8 * 3600, 5, 300
TB_DONG = "Quản trị viên đang tạm đóng các lớp của môn này."

_BANG = """
CREATE TABLE IF NOT EXISTS tai_khoan(ten TEXT PRIMARY KEY, vai_tro TEXT NOT NULL CHECK(vai_tro IN ('sinh_vien','admin')), ho_ten TEXT NOT NULL,
                                     muoi BLOB NOT NULL, bam BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS phieu(ma TEXT PRIMARY KEY, ten TEXT NOT NULL REFERENCES tai_khoan(ten), ma_yeu_cau TEXT, luc TEXT NOT NULL, UNIQUE(ten, ma_yeu_cau));
CREATE TABLE IF NOT EXISTS dang_ky(id INTEGER PRIMARY KEY AUTOINCREMENT, phieu TEXT NOT NULL REFERENCES phieu(ma), ten TEXT NOT NULL REFERENCES tai_khoan(ten),
                                   ma_lop TEXT NOT NULL, ma_hoc_phan TEXT NOT NULL, luc TEXT NOT NULL, huy_luc TEXT, huy_boi TEXT, ly_do TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS mot_mon_mot_lop ON dang_ky(ten, ma_hoc_phan) WHERE huy_luc IS NULL;
CREATE INDEX IF NOT EXISTS theo_lop ON dang_ky(ma_lop) WHERE huy_luc IS NULL;
CREATE TABLE IF NOT EXISTS sua_lop(ma_lop TEXT PRIMARY KEY, si_so INTEGER, dong INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS cau_hinh(khoa TEXT PRIMARY KEY, gia_tri TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS thao_tac(id INTEGER PRIMARY KEY AUTOINCREMENT, luc TEXT NOT NULL, ai TEXT NOT NULL, viec TEXT NOT NULL);
INSERT OR IGNORE INTO cau_hinh VALUES('dot_mo', '1');
"""


class LoiDangKy(Exception):
    """Không làm được, kèm lời giải thích cho người dùng. chi_tiet: kết quả soát từng lớp (nếu có)."""

    def __init__(self, loi: str, ma: int = 409, chi_tiet: Optional[list] = None):
        super().__init__(loi)
        self.loi, self.ma, self.chi_tiet = loi, ma, chi_tiet


@dataclass(frozen=True)
class Lop:
    ma_lop: str
    ma_hoc_phan: str
    ten: str
    tc: int
    nhom: str
    nhan: str                       # nhãn không lẫn: "CSE3045, nhóm 1"; thể chất dùng mã PES vì nhiều lớp cùng số nhóm
    si_so: int
    goc: int                        # số đã đăng ký trong dữ liệu gốc
    buoi: tuple                     # ((thứ, tiết đầu, tiết cuối), ...)
    phong: tuple = ()               # phòng của từng buổi, "" nếu dữ liệu không ghi

    @property
    def gio(self) -> str:
        return "; ".join(f"{ten_thu(t)} {ten_tiet(a, b)}" for t, a, b in self.buoi)


def _bam(mat_khau: str, muoi: bytes) -> bytes:
    return hashlib.scrypt(mat_khau.encode(), salt=muoi, n=2 ** 14, r=8, p=1)


def _gio() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _trung(a: Lop, b: Lop) -> str:
    """"thứ 2 tiết 4–5" nếu hai lớp trùng giờ, "" nếu không."""
    for t1, a1, b1 in a.buoi:
        for t2, a2, b2 in b.buoi:
            if t1 == t2 and max(a1, a2) <= min(b1, b2):
                return f"{ten_thu(t1)} {ten_tiet(max(a1, a2), min(b1, b2))}"
    return ""


class KhoDangKy:
    def __init__(self, duong, engine_goc):
        self.duong = str(duong)
        self._phien: Dict[str, tuple] = {}                    # băm của mã đăng nhập -> (tên, hết hạn); chỉ trong RAM: tắt máy chủ là đăng xuất hết
        self._sai: Dict[str, list] = {}
        self._khoa = threading.Lock()
        with engine_goc.connect() as c:
            self._goc_lop = {r["ma_lop"]: dict(r) for r in c.execute(text("SELECT * FROM lop_hoc_phan")).mappings()}
            self._goc_buoi: Dict[str, list] = {}
            for r in c.execute(text("SELECT * FROM buoi_hoc ORDER BY thu, tiet_bd")).mappings():
                self._goc_buoi.setdefault(r["ma_lop"], []).append(dict(r))
            mon = {r[0]: (r[1], r[2]) for r in c.execute(text("SELECT ma_hoc_phan, ten_hoc_phan, so_tin_chi FROM hoc_phan"))}
        self.lop: Dict[str, Lop] = {}
        for m, r in self._goc_lop.items():
            ten, tc = mon[r["ma_hoc_phan"]]
            self.lop[m] = Lop(m, r["ma_hoc_phan"], ten, tc, r["nhom"], nhan_lop(r["ma_hoc_phan"], r["nhom"], m).split(";")[0], r["si_so_toi_da"], r["da_dang_ky"],
                              tuple((b["thu"], b["tiet_bd"], b["tiet_kt"]) for b in self._goc_buoi.get(m, [])),
                              tuple(b["phong"] or "" for b in self._goc_buoi.get(m, [])))
        with self._mo() as c:
            c.executescript(_BANG)
            co = {r["ten"] for r in c.execute("SELECT ten FROM tai_khoan")}
            for ten, vai, ho_ten in TAI_KHOAN_DEMO:
                if ten not in co:
                    muoi = secrets.token_bytes(16)
                    c.execute("INSERT OR IGNORE INTO tai_khoan VALUES(?,?,?,?,?)", (ten, vai, ho_ten, muoi, _bam(MK_DEMO, muoi)))
            if not c.execute("SELECT 1 FROM cau_hinh WHERE khoa='mk_demo_moi'").fetchone():
                for r in c.execute("SELECT ten, muoi, bam FROM tai_khoan").fetchall():        # chỉ đổi tài khoản còn dùng mật khẩu demo cũ; ai đã tự đặt thì giữ nguyên
                    if r["ten"] in _MK_BAN_TRUOC and hmac.compare_digest(_bam(_MK_BAN_TRUOC[r["ten"]], r["muoi"]), r["bam"]):
                        muoi = secrets.token_bytes(16)
                        c.execute("UPDATE tai_khoan SET muoi=?, bam=? WHERE ten=?", (muoi, _bam(MK_DEMO, muoi), r["ten"]))
                c.execute("INSERT OR IGNORE INTO cau_hinh VALUES('mk_demo_moi', '1')")

    # ---------------------------------------------------------------- kết nối
    @contextmanager
    def _mo(self):
        c = sqlite3.connect(self.duong, timeout=10, isolation_level=None)
        try:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            yield c
        finally:
            c.close()

    @contextmanager
    def _ghi(self):
        """Khóa ghi ngay từ đầu giao dịch: mọi phép đếm chỗ bên trong đều đúng tới lúc ghi xong. Có lỗi thì không ghi gì."""
        with self._mo() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")

    @staticmethod
    def _ghi_nhat_ky(c, ai: str, viec: str) -> None:
        c.execute("INSERT INTO thao_tac(luc, ai, viec) VALUES(?,?,?)", (_gio(), ai, viec))

    # ---------------------------------------------------------------- đăng nhập
    def dang_nhap(self, ten: str, mat_khau: str) -> dict:
        ten, nay = ten.strip().lower(), time.monotonic()
        with self._khoa:
            sai = self._sai[ten] = [t for t in self._sai.get(ten, []) if nay - t < CUA_SO_SAI]
            if len(sai) >= SAI_TOI_DA:
                raise LoiDangKy("Bạn nhập sai quá nhiều lần. Đợi vài phút rồi thử lại nhé.", 429)
            sai.append(nay)                                    # tính trước là sai; đúng thì xóa. Gửi dồn nhiều lần cùng lúc cũng không vượt được giới hạn
        with self._mo() as c:
            r = c.execute("SELECT * FROM tai_khoan WHERE ten=?", (ten,)).fetchone()
        dung = hmac.compare_digest(_bam(mat_khau, r["muoi"] if r else b"0" * 16), r["bam"] if r else b"")     # tên sai cũng tốn thời gian như tên đúng
        if not dung:
            raise LoiDangKy("Tên đăng nhập hoặc mật khẩu không đúng.", 401)
        ma = secrets.token_urlsafe(32)
        with self._khoa:
            self._sai.pop(ten, None)
            self._phien = {k: v for k, v in self._phien.items() if v[1] > nay}
            self._phien[hashlib.sha256(ma.encode()).hexdigest()] = (ten, nay + HAN_DANG_NHAP)
        return {"ma": ma, **self._cong_khai(r)}

    @staticmethod
    def _cong_khai(r) -> dict:
        return {"ten": r["ten"], "ho_ten": r["ho_ten"], "vai_tro": r["vai_tro"]}

    def ai_dang_dung(self, ma: Optional[str]) -> Optional[dict]:
        if not ma:
            return None
        with self._khoa:
            p = self._phien.get(hashlib.sha256(ma.encode()).hexdigest())
        if p is None or p[1] <= time.monotonic():
            return None
        with self._mo() as c:
            r = c.execute("SELECT * FROM tai_khoan WHERE ten=?", (p[0],)).fetchone()
        return self._cong_khai(r) if r else None

    def dang_xuat(self, ma: Optional[str]) -> None:
        with self._khoa:
            self._phien.pop(hashlib.sha256((ma or "").encode()).hexdigest(), None)

    def doi_mat_khau(self, ten: str, moi: str) -> None:
        if len(moi) < 8:
            raise LoiDangKy("Mật khẩu cần ít nhất 8 ký tự.", 422)
        muoi = secrets.token_bytes(16)
        with self._ghi() as c:
            if not c.execute("UPDATE tai_khoan SET muoi=?, bam=? WHERE ten=?", (muoi, _bam(moi, muoi), ten)).rowcount:
                raise LoiDangKy("Không có tài khoản này.", 404)

    # ---------------------------------------------------------------- đọc
    def _tinh_trang(self, c, ma_lop: str) -> dict:
        l = self.lop[ma_lop]
        s = c.execute("SELECT si_so, dong FROM sua_lop WHERE ma_lop=?", (ma_lop,)).fetchone()
        n = c.execute("SELECT COUNT(*) FROM dang_ky WHERE ma_lop=? AND huy_luc IS NULL", (ma_lop,)).fetchone()[0]
        si_so = s["si_so"] if s and s["si_so"] is not None else l.si_so
        return {"si_so": si_so, "da_dang_ky": l.goc + n, "con": max(0, si_so - l.goc - n), "tai_day": n, "dong": bool(s and s["dong"])}

    def tinh_trang(self, ma_lop: str) -> dict:
        with self._mo() as c:
            return self._tinh_trang(c, ma_lop)

    @staticmethod
    def _dot_mo(c) -> bool:
        return c.execute("SELECT gia_tri FROM cau_hinh WHERE khoa='dot_mo'").fetchone()[0] == "1"

    def dot_mo(self) -> bool:
        with self._mo() as c:
            return self._dot_mo(c)

    def _mo_ta(self, ma_lop: str) -> dict:
        l = self.lop.get(ma_lop)
        if l is None:                                         # dữ liệu gốc đã đổi, lớp cũ không còn
            return {"ma_lop": ma_lop, "ma_hoc_phan": "", "ten": ma_lop, "nhan": ma_lop, "tc": 0, "gio": "", "buoi": [], "phong": []}
        return {"ma_lop": l.ma_lop, "ma_hoc_phan": l.ma_hoc_phan, "ten": l.ten, "nhan": l.nhan, "tc": l.tc, "gio": l.gio, "buoi": [list(b) for b in l.buoi], "phong": list(l.phong)}

    def lop_cua(self, ten: str) -> List[str]:
        with self._mo() as c:
            return [r[0] for r in c.execute("SELECT ma_lop FROM dang_ky WHERE ten=? AND huy_luc IS NULL ORDER BY id", (ten,))]

    def cua_toi(self, ten: str) -> dict:
        with self._mo() as c:
            ds = [dict(r) for r in c.execute("SELECT * FROM dang_ky WHERE ten=? ORDER BY id DESC", (ten,))]
            mo = self._dot_mo(c)
        dong = [{**self._mo_ta(r["ma_lop"]), "phieu": r["phieu"], "luc": r["luc"], "huy_luc": r["huy_luc"], "huy_boi": r["huy_boi"], "ly_do": r["ly_do"]} for r in ds]
        hien = [d for d in reversed(dong) if not d["huy_luc"]]
        return {"dot_mo": mo, "hien_tai": hien, "tong_tc": sum(d["tc"] for d in hien), "da_huy": [d for d in dong if d["huy_luc"]]}

    def mon_mo(self) -> dict:
        """Mọi lớp của học kỳ cho bảng đăng ký của sinh viên (không kèm số liệu riêng của quản trị)."""
        d = self.ds_lop()
        return {"dot_mo": d["dot_mo"], "hoc_ky": HOC_KY, "lop": [{k: v for k, v in x.items() if k not in ("si_so_goc", "tai_day")} for x in d["lop"]]}

    def so_cho(self) -> dict:
        """Phần hay đổi của mon_mo, để trang đăng ký hỏi lại vài giây một lần: {mã lớp: [đã đăng ký, sĩ số, còn, đang đóng]}."""
        d = self.ds_lop()
        return {"dot_mo": d["dot_mo"], "lop": {x["ma_lop"]: [x["da_dang_ky"], x["si_so"], x["con"], x["dong"]] for x in d["lop"]}}

    def ket_qua(self, nguoi: dict) -> dict:
        """Dữ liệu của phiếu kết quả đăng ký: màn hình và file Word cùng lấy từ đây nên luôn giống nhau."""
        d = self.cua_toi(nguoi["ten"])
        lop = sorted(d["hien_tai"], key=lambda x: (x["ten"], x["nhan"]))
        return {"ho_ten": nguoi["ho_ten"], "ho_so": HO_SO_DEMO.get(nguoi["ten"], {}), "hoc_ky": HOC_KY, "ngay": dt.date.today().isoformat(),
                "lop": lop, "tong_tc": d["tong_tc"], "phieu": sorted({x["phieu"] for x in lop})}

    # ---------------------------------------------------------------- sinh viên
    def _dang_co(self, c, ten: str) -> List[Lop]:
        return [self.lop[r[0]] for r in c.execute("SELECT ma_lop FROM dang_ky WHERE ten=? AND huy_luc IS NULL ORDER BY id", (ten,)) if r[0] in self.lop]

    def _nen_huy(self, c, ten: str, ds: List[str]) -> List[str]:
        """Lớp đã đăng ký mà lịch mới không còn: bị lịch mới thay chỗ (cùng môn khác nhóm, hoặc trùng giờ), hoặc lịch mới là bản sửa của chính những gì
        đã đăng ký (quá nửa còn nguyên). Chỉ để bỏ tích sẵn trên trang đăng ký; sinh viên tự xác nhận mới hủy."""
        co = self._dang_co(c, ten)
        moi = [self.lop[m] for m in ds if m in self.lop and self.lop[m] not in co and (tt := self._tinh_trang(c, m))["con"] > 0 and not tt["dong"]]
        ban_sua = 2 * sum(x.ma_lop in ds for x in co) > len(co)
        return [x.ma_lop for x in co if x.ma_lop not in ds and (ban_sua or any(x.ma_hoc_phan == y.ma_hoc_phan or _trung(x, y) for y in moi))]

    def _soat(self, c, ten: str, ds: List[str], bo=()) -> List[dict]:
        """Soát từng lớp với những gì đã đăng ký (trừ các lớp sắp hủy) và với các lớp đứng trước trong danh sách. trang_thai: duoc | da_co | khong."""
        co = [x for x in self._dang_co(c, ten) if x.ma_lop not in bo]
        giu, ra = list(co), []
        for ma in dict.fromkeys(ds):
            l = self.lop.get(ma)
            if l is None:
                ra.append({**self._mo_ta(ma), "trang_thai": "khong", "ly_do": "Kỳ này không có lớp này."})
                continue
            tt, ly_do = self._tinh_trang(c, ma), ""
            cung_mon = next((x for x in giu if x.ma_hoc_phan == l.ma_hoc_phan), None)
            cham = next(((x, g) for x in giu if (g := _trung(l, x))), None)
            if l in co:
                ra.append({**self._mo_ta(ma), "trang_thai": "da_co", "ly_do": "Bạn đã đăng ký lớp này.", "con": tt["con"]})
                continue
            if cung_mon:
                ly_do = (f"Bạn đã đăng ký môn này ở lớp {cung_mon.nhan}. Hủy lớp đó trước nếu muốn đổi." if cung_mon in co
                         else "Danh sách có hai lớp của cùng một môn.")
            elif tt["dong"]:
                ly_do = "Lớp đang đóng, không nhận đăng ký."
            elif tt["con"] <= 0:
                ly_do = f"Lớp đã hết chỗ ({tt['da_dang_ky']}/{tt['si_so']})."
            elif cham:
                ly_do = f"Trùng {cham[1]} với {cham[0].ten} ({cham[0].nhan}){' bạn đã đăng ký' if cham[0] in co else ''}."
            if ly_do and not cung_mon:
                ly_do += self._goi_y_nhom_khac(c, l, giu)
            if not ly_do:
                giu.append(l)
            ra.append({**self._mo_ta(ma), "trang_thai": "khong" if ly_do else "duoc", "ly_do": ly_do, "con": tt["con"]})
        return ra

    def _goi_y_nhom_khac(self, c, l: Lop, giu: List[Lop]) -> str:
        for x in self.lop.values():
            if x.ma_hoc_phan == l.ma_hoc_phan and x.ma_lop != l.ma_lop and not any(_trung(x, y) for y in giu):
                tt = self._tinh_trang(c, x.ma_lop)
                if tt["con"] > 0 and not tt["dong"]:
                    return f" Lớp {x.nhan} ({x.gio}) còn {tt['con']} chỗ và không trùng lịch."
        return ""

    def xem_truoc(self, ten: str, ds: List[str]) -> dict:
        with self._mo() as c:
            huy = self._nen_huy(c, ten, ds[:TOI_DA_LOP])
            ra = self._soat(c, ten, ds[:TOI_DA_LOP], huy)
            return {"dot_mo": self._dot_mo(c), "lop": ra, "huy": [self._mo_ta(m) for m in huy], "tong_tc": sum(x["tc"] for x in ra if x["trang_thai"] == "duoc")}

    def xac_nhan(self, ten: str, ds: List[str], ma_yeu_cau: Optional[str] = None, huy: List[str] = ()) -> dict:
        """Hủy các lớp trong huy và đăng ký các lớp trong ds, cùng một giao dịch: ghi nhận tất cả hoặc không ghi gì. Nhờ vậy đổi môn không bao giờ mất môn cũ
        mà chưa có môn mới. Gửi lại cùng ma_yeu_cau (mất mạng) thì trả đúng phiếu cũ, không làm hai lần."""
        huy = list(dict.fromkeys(huy))
        with self._ghi() as c:
            cu = c.execute("SELECT ma FROM phieu WHERE ten=? AND ma_yeu_cau=?", (ten, ma_yeu_cau)).fetchone() if ma_yeu_cau else None
            if cu:
                return {**self._phieu(c, cu["ma"]), "da_huy": [self._mo_ta(m) for m in huy]}
            if not self._dot_mo(c):
                raise LoiDangKy("Đợt đăng ký đang đóng nên chưa ghi nhận được.")
            for m in huy:
                r = c.execute("SELECT id FROM dang_ky WHERE ten=? AND ma_lop=? AND huy_luc IS NULL", (ten, m)).fetchone()
                if r is None:
                    raise LoiDangKy("Có lớp bạn muốn hủy không còn trong đăng ký của bạn, nên mình chưa ghi nhận thay đổi nào. Bạn tải lại trang rồi thử lại nhé.")
                self._huy(c, r["id"], ten, None)
            ra = self._soat(c, ten, ds[:TOI_DA_LOP])
            if any(x["trang_thai"] == "khong" for x in ra):
                raise LoiDangKy("Có lớp không còn đăng ký được nên mình chưa ghi nhận lớp nào. Bạn xem lý do rồi bỏ chọn lớp đó.", chi_tiet=ra)
            moi = [x for x in ra if x["trang_thai"] == "duoc"]
            if not moi and not huy:
                raise LoiDangKy("Không có lớp nào mới để đăng ký.", chi_tiet=ra)
            ma, luc = "DK-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8)), _gio()
            c.execute("INSERT INTO phieu VALUES(?,?,?,?)", (ma, ten, ma_yeu_cau, luc))
            c.executemany("INSERT INTO dang_ky(phieu, ten, ma_lop, ma_hoc_phan, luc) VALUES(?,?,?,?,?)", [(ma, ten, x["ma_lop"], x["ma_hoc_phan"], luc) for x in moi])
            if moi:
                self._ghi_nhat_ky(c, ten, f"Đăng ký {len(moi)} lớp, phiếu {ma}: {', '.join(x['nhan'] for x in moi)}")
            return {**self._phieu(c, ma), "da_huy": [self._mo_ta(m) for m in huy]}

    def _phieu(self, c, ma: str) -> dict:
        p = c.execute("SELECT * FROM phieu WHERE ma=?", (ma,)).fetchone()
        lop = [self._mo_ta(r[0]) for r in c.execute("SELECT ma_lop FROM dang_ky WHERE phieu=? ORDER BY id", (ma,))]
        return {"phieu": ma, "luc": p["luc"], "lop": lop, "tong_tc": sum(x["tc"] for x in lop)}

    def huy(self, ten: str, ma_lop: str) -> dict:
        with self._ghi() as c:
            if not self._dot_mo(c):
                raise LoiDangKy("Đợt đăng ký đang đóng nên không tự hủy được. Bạn liên hệ quản trị viên nhé.")
            r = c.execute("SELECT id FROM dang_ky WHERE ten=? AND ma_lop=? AND huy_luc IS NULL", (ten, ma_lop)).fetchone()
            if r is None:
                raise LoiDangKy("Bạn không có đăng ký nào ở lớp này.", 404)
            return self._huy(c, r["id"], ten, None)

    def _huy(self, c, id_: int, boi: str, ly_do: Optional[str]) -> dict:
        r = c.execute("SELECT * FROM dang_ky WHERE id=? AND huy_luc IS NULL", (id_,)).fetchone()
        if r is None:
            raise LoiDangKy("Lượt đăng ký này không còn hiệu lực.", 404)
        c.execute("UPDATE dang_ky SET huy_luc=?, huy_boi=?, ly_do=? WHERE id=?", (_gio(), boi, ly_do, id_))
        x = self._mo_ta(r["ma_lop"])
        self._ghi_nhat_ky(c, boi, f"Hủy {x['ten']} ({x['nhan']})" + (f" của {r['ten']}. Lý do: {ly_do}" if ly_do else ""))
        return x

    # ---------------------------------------------------------------- quản trị
    def ds_lop(self) -> dict:
        with self._mo() as c:
            n = dict(c.execute("SELECT ma_lop, COUNT(*) FROM dang_ky WHERE huy_luc IS NULL GROUP BY ma_lop").fetchall())
            sua = {r["ma_lop"]: r for r in c.execute("SELECT * FROM sua_lop")}
            sv = c.execute("SELECT COUNT(DISTINCT ten) FROM dang_ky WHERE huy_luc IS NULL").fetchone()[0]
            mo = self._dot_mo(c)
        ra = []
        for m, l in self.lop.items():
            s, k = sua.get(m), n.get(m, 0)
            si_so = s["si_so"] if s and s["si_so"] is not None else l.si_so
            ra.append({**self._mo_ta(m), "si_so": si_so, "si_so_goc": l.si_so, "da_dang_ky": l.goc + k, "con": max(0, si_so - l.goc - k), "tai_day": k, "dong": bool(s and s["dong"])})
        ra.sort(key=lambda x: (x["ten"], x["nhan"]))
        return {"dot_mo": mo, "lop": ra, "so_luot": sum(n.values()), "so_sinh_vien": sv}

    def ds_dang_ky(self, ma_lop: Optional[str] = None) -> List[dict]:
        with self._mo() as c:
            ds = c.execute("SELECT d.*, t.ho_ten FROM dang_ky d JOIN tai_khoan t USING(ten) WHERE d.huy_luc IS NULL AND (? IS NULL OR d.ma_lop=?) ORDER BY d.id DESC",
                           (ma_lop, ma_lop)).fetchall()
        return [{**self._mo_ta(r["ma_lop"]), "id": r["id"], "ten_dang_nhap": r["ten"], "ho_ten": r["ho_ten"], "phieu": r["phieu"], "luc": r["luc"]} for r in ds]

    def ds_thao_tac(self, toi_da: int = 100) -> List[dict]:
        with self._mo() as c:
            return [dict(r) for r in c.execute("SELECT luc, ai, viec FROM thao_tac ORDER BY id DESC LIMIT ?", (toi_da,))]

    def dat_dot(self, ai: str, mo: bool) -> None:
        with self._ghi() as c:
            if self._dot_mo(c) != mo:
                c.execute("UPDATE cau_hinh SET gia_tri=? WHERE khoa='dot_mo'", ("1" if mo else "0",))
                self._ghi_nhat_ky(c, ai, "Mở đợt đăng ký" if mo else "Đóng đợt đăng ký")

    def sua_lop(self, ai: str, ma_lop: str, si_so: Optional[int] = None, dong: Optional[bool] = None) -> dict:
        if ma_lop not in self.lop:
            raise LoiDangKy("Không có lớp này.", 404)
        with self._ghi() as c:
            tt, l = self._tinh_trang(c, ma_lop), self.lop[ma_lop]
            if si_so is not None and si_so < tt["da_dang_ky"]:
                raise LoiDangKy(f"Lớp đã có {tt['da_dang_ky']} người đăng ký nên sĩ số không thể nhỏ hơn số đó.")
            si_so_moi, dong_moi = tt["si_so"] if si_so is None else si_so, tt["dong"] if dong is None else dong
            c.execute("INSERT INTO sua_lop VALUES(?,?,?) ON CONFLICT(ma_lop) DO UPDATE SET si_so=excluded.si_so, dong=excluded.dong",
                      (ma_lop, None if si_so_moi == l.si_so else si_so_moi, int(dong_moi)))
            if si_so_moi != tt["si_so"]:
                self._ghi_nhat_ky(c, ai, f"Đổi sĩ số {l.ten} ({l.nhan}): {tt['si_so']} thành {si_so_moi}")
            if dong_moi != tt["dong"]:
                self._ghi_nhat_ky(c, ai, f"{'Đóng' if dong_moi else 'Mở lại'} lớp {l.ten} ({l.nhan})")
            return self._tinh_trang(c, ma_lop)

    def admin_huy(self, ai: str, id_: int, ly_do: str) -> dict:
        with self._ghi() as c:
            return self._huy(c, id_, ai, ly_do)

    # ---------------------------------------------------------------- cập nhật dữ liệu bot đang đọc
    def dong_bo(self, engine_hv, ds: Optional[List[str]] = None) -> None:
        """Chép tình trạng hiện tại của các lớp (None = mọi lớp đã có thay đổi) sang bản dữ liệu trong RAM của bot. Người gọi giữ khóa của bot."""
        with self._mo() as c:
            if ds is None:
                ds = [r[0] for r in c.execute("SELECT ma_lop FROM sua_lop UNION SELECT ma_lop FROM dang_ky")]
            tt = {m: self._tinh_trang(c, m) for m in dict.fromkeys(ds) if m in self.lop}
        with engine_hv.begin() as hv:
            for m, t in tt.items():
                hv.execute(text("DELETE FROM buoi_hoc WHERE ma_lop=:m"), {"m": m})
                hv.execute(text("DELETE FROM lop_hoc_phan WHERE ma_lop=:m"), {"m": m})
                if not t["dong"]:                              # lớp bị đóng: bot coi như không có lớp đó
                    self._chen(hv, "lop_hoc_phan", {**self._goc_lop[m], "si_so_toi_da": t["si_so"], "da_dang_ky": t["da_dang_ky"]})
                    for b in self._goc_buoi.get(m, []):
                        self._chen(hv, "buoi_hoc", b)
            for mon in {self.lop[m].ma_hoc_phan for m in tt}:
                hv.execute(text("DELETE FROM mon_khong_co_lop WHERE ma_hoc_phan=:m AND thong_bao=:t"), {"m": mon, "t": TB_DONG})
                if not hv.execute(text("SELECT 1 FROM lop_hoc_phan WHERE ma_hoc_phan=:m"), {"m": mon}).first():
                    self._chen(hv, "mon_khong_co_lop", {"ma_hoc_phan": mon, "thong_bao": TB_DONG})

    @staticmethod
    def _chen(hv, bang: str, r: dict) -> None:
        hv.execute(text(f"INSERT INTO {bang}({', '.join(r)}) VALUES({', '.join(':' + k for k in r)})"), r)

    @contextmanager
    def goc_nhin(self, engine_hv, ten: Optional[str]):
        """Trong lúc trả lời một sinh viên, không tính chỗ của chính họ là đã mất: họ vừa lấy chỗ cuối thì bot không được bảo họ "lớp đã đầy".
        Người gọi giữ khóa của bot."""
        ds = [{"m": m} for m in self.lop_cua(ten)] if ten else []
        if ds:
            with engine_hv.begin() as hv:
                hv.execute(text("UPDATE lop_hoc_phan SET da_dang_ky = da_dang_ky - 1 WHERE ma_lop=:m"), ds)
        try:
            yield
        finally:
            if ds:
                with engine_hv.begin() as hv:
                    hv.execute(text("UPDATE lop_hoc_phan SET da_dang_ky = da_dang_ky + 1 WHERE ma_lop=:m"), ds)


def main(argv: List[str]) -> int:
    import getpass
    from backend.an_toan.bao_mat import mo_csdl_hoc_vu
    if len(argv) != 3 or argv[1] != "doi-mat-khau":
        print(__doc__)
        return 2
    kho = KhoDangKy(Path("dang_ky.db"), mo_csdl_hoc_vu("sqlite:///chatbot.db"))
    try:
        moi = getpass.getpass("Mật khẩu mới: ")
        if moi != getpass.getpass("Nhập lại: "):
            print("Hai lần nhập không giống nhau.")
            return 1
        kho.doi_mat_khau(argv[2], moi)
    except LoiDangKy as e:
        print(e.loi)
        return 1
    print("Đã đổi mật khẩu.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
