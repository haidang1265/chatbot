"""Lớp bảo mật và an toàn dữ liệu của chatbot.

Chatbot này KHÔNG dùng mô hình sinh văn bản tự do: nhận diện ý định bằng bộ phân loại, câu trả lời được ghép từ cơ sở dữ liệu
và luật cứng (RB-01, RB-02). Vì vậy rủi ro "bị dụ nói sai" (prompt injection) thấp; rủi ro thật nằm ở bốn chỗ dưới đây, và
mỗi chỗ có một lớp phòng thủ trong file này.

  1. ĐẦU VÀO xấu (câu quá dài, ký tự điều khiển, SQL/HTML chèn vào, gửi dồn dập)
        -> lam_sach_cau, GioiHanTanSuat. Truy vấn luôn dùng tham số ràng buộc; giao diện chỉ dùng textContent.
  2. DỮ LIỆU CÁ NHÂN người dùng gõ vào (email, số điện thoại, mã sinh viên, số căn cước)
        -> che_thong_tin_ca_nhan: che trước khi ghi nhật ký; bot không hỏi và không cần các thông tin này.
  3. DỮ LIỆU/TRẠNG THÁI bị sửa để làm sai câu trả lời
        -> manifest toàn vẹn (SHA-256 file xlsx và từng bảng dữ liệu học vụ), chạy trên bản sao trong RAM,
           lam_sach_trang_thai cho phiên lưu trong CSDL, kiem_chung_lop (kiểm chứng ĐỘC LẬP kết quả "không trùng lịch/còn chỗ").
  4. QUYỀN TRUY CẬP: các đường dẫn xem nhật ký/thống kê chỉ dành cho quản trị.

Dòng lệnh (chạy trong thư mục dự án):
    python -m backend.an_toan.bao_mat tao-manifest      # ghi nhận dữ liệu hiện tại là "chuẩn" (làm sau khi cập nhật dữ liệu hợp lệ)
    python -m backend.an_toan.bao_mat kiem-tra          # so dữ liệu hiện tại với manifest
    python -m backend.an_toan.bao_mat khoi-phuc         # dựng lại chatbot.db từ BCSE_du_lieu.xlsx (bản cũ được lưu thành .hong-<giờ>)
    python -m backend.an_toan.bao_mat don-nhat-ky 90    # xóa nhật ký cũ hơn 90 ngày
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.hieu_cau.gio_hoc import doc_lai

log = logging.getLogger("chatbot.baomat")

# ============================================================== 1. làm sạch đầu vào
_KY_TU_LA = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")


def lam_sach_cau(cau: Optional[str], gioi_han: int = 500) -> str:
    """Chuẩn hóa Unicode (NFC, để tiếng Việt gõ kiểu tổ hợp vẫn đúng), bỏ ký tự điều khiển và ký tự đổi chiều chữ,
    gộp khoảng trắng, cắt theo giới hạn. Không cố 'lọc HTML/SQL': chặn đúng chỗ là tham số ràng buộc và textContent."""
    c = unicodedata.normalize("NFC", cau or "")
    c = _KY_TU_LA.sub("", c)
    c = re.sub(r"\s+", " ", c).strip()
    return c[:gioi_han]


# ============================================================== 2. che thông tin cá nhân
_PII = [
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    ("so_dien_thoai", re.compile(r"(?<!\d)(?:\+?84|0)(?:[\s.-]?\d){8,10}(?!\d)"), "[số điện thoại]"),
    ("so_dinh_danh", re.compile(r"(?<!\d)(?:\d{12}|\d{9})(?!\d)"), "[số định danh]"),
    ("ma_sinh_vien", re.compile(r"(?<!\d)\d{8}(?!\d)"), "[mã sinh viên]"),
]


def che_thong_tin_ca_nhan(noi_dung: str) -> Tuple[str, List[str]]:
    """Trả (nội dung đã che, các loại thông tin đã thấy). Số nhỏ như năm, học kỳ, số tín chỉ không bị ảnh hưởng."""
    thay, loai = noi_dung or "", []
    for ten, mau, nhan in _PII:
        thay, n = mau.subn(nhan, thay)
        if n:
            loai.append(ten)
    return thay, loai


LOI_NHAC_THONG_TIN_CA_NHAN = ("Lưu ý: bạn không cần gửi email, số điện thoại hay mã sinh viên cho mình. "
                              "Mình đã che các thông tin đó khỏi nhật ký và không dùng chúng để tư vấn.")


# ============================================================== 3. giới hạn tần suất
class GioiHanTanSuat:
    """Cửa sổ trượt theo từng khóa (thường là địa chỉ IP): tối đa `toi_da` yêu cầu trong `cua_so` giây."""

    def __init__(self, toi_da: int, cua_so: float = 60.0, toi_da_khoa: int = 5000):
        self.toi_da, self.cua_so, self.toi_da_khoa = toi_da, cua_so, toi_da_khoa
        self._ds: Dict[str, deque] = {}
        self._khoa = threading.Lock()

    def kiem_tra(self, khoa: str, bay_gio: Optional[float] = None) -> Tuple[bool, float]:
        """Trả (được phép, số giây phải chờ nếu bị chặn)."""
        now = time.monotonic() if bay_gio is None else bay_gio
        with self._khoa:
            q = self._ds.setdefault(khoa, deque())
            while q and now - q[0] >= self.cua_so:
                q.popleft()
            if len(q) >= self.toi_da:
                return False, max(self.cua_so - (now - q[0]), 0.0)
            q.append(now)
            if len(self._ds) > self.toi_da_khoa:                      # chống phình bộ nhớ khi bị quét từ nhiều IP
                for k in [k for k, v in self._ds.items() if not v or now - v[-1] >= self.cua_so]:
                    del self._ds[k]
            return True, 0.0


# ============================================================== 4. quyền quản trị
def tu_chinh_may(host: Optional[str], qua_proxy: bool = False) -> bool:
    return (not qua_proxy) and host in ("127.0.0.1", "::1", "localhost", "testclient")


def la_quan_tri(host: Optional[str], khoa_gui_len: Optional[str], qua_proxy: bool = False) -> bool:
    """Có đặt CHATBOT_ADMIN_KEY thì phải gửi đúng khóa (so sánh hằng thời gian). Không đặt thì chỉ cho máy chạy chính nó,
    và KHÔNG cho khi yêu cầu đi qua proxy (vì khi đó mọi người đều trông như 127.0.0.1)."""
    khoa = os.environ.get("CHATBOT_ADMIN_KEY")
    if khoa:
        return bool(khoa_gui_len) and hmac.compare_digest(khoa_gui_len.encode(), khoa.encode())
    return tu_chinh_may(host, qua_proxy)


# ============================================================== 5. toàn vẹn dữ liệu học vụ
BANG_DU_LIEU = ("hoc_phan", "quy_tac_tu_chon", "hoc_phan_huong", "tien_quyet_khuyen_nghi",
                "mon_khong_co_lop", "lop_hoc_phan", "buoi_hoc")                 # không gồm bảng sinh viên (bot tạo rồi hoàn tác)


def bam_tep(duong_dan) -> Optional[str]:
    p = Path(duong_dan)
    if not p.exists():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for khuc in iter(lambda: f.read(1 << 20), b""):
            h.update(khuc)
    return h.hexdigest()


def bam_bang(engine) -> Dict[str, str]:
    """SHA-256 nội dung từng bảng (bỏ cột id tự tăng, sắp xếp ổn định) nên cùng dữ liệu thì cùng dấu vân tay."""
    kq = {}
    with engine.connect() as c:
        for b in BANG_DU_LIEU:                                  # tên bảng là hằng số của mình, không đến từ người dùng
            cot = [r[1] for r in c.execute(text(f"PRAGMA table_info({b})")) if r[1] != "id"]
            if not cot:
                kq[b] = "thieu-bang"
                continue
            ds = ",".join(cot)
            hang = c.execute(text(f"SELECT {ds} FROM {b} ORDER BY {ds}")).fetchall()
            kq[b] = hashlib.sha256(repr([tuple(h) for h in hang]).encode("utf-8")).hexdigest()
    return kq


def tao_manifest(file_xlsx, engine) -> dict:
    return {"tao_luc": dt.datetime.now().isoformat(timespec="seconds"), "xlsx_sha256": bam_tep(file_xlsx), "bang": bam_bang(engine)}


def so_manifest(manifest: dict, file_xlsx, engine) -> List[str]:
    """Danh sách điểm khác biệt (rỗng = dữ liệu đúng như bản đã xác nhận)."""
    khac = []
    if manifest.get("xlsx_sha256") != bam_tep(file_xlsx):
        khac.append(f"Tệp {Path(file_xlsx).name} khác với bản đã xác nhận")
    hien = bam_bang(engine)
    for b in BANG_DU_LIEU:
        if manifest.get("bang", {}).get(b) != hien.get(b):
            khac.append(f"Bảng {b} khác với bản đã xác nhận")
    return khac


def doc_manifest(duong_dan) -> Optional[dict]:
    try:
        return json.loads(Path(duong_dan).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def ghi_manifest(duong_dan, manifest: dict) -> None:
    Path(duong_dan).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def mo_csdl_hoc_vu(url: str):
    """Engine đọc dữ liệu học vụ. Với file SQLite: chép toàn bộ vào RAM lúc khởi động (file nhỏ, ~100 KB) để
    (a) tiến trình đang chạy không bao giờ ghi vào file thật, (b) sửa file trên đĩa khi đang chạy không đổi được câu trả lời
    (muốn đổi phải khởi động lại, lúc đó manifest được kiểm tra). URL khác (không phải file SQLite) dùng nguyên."""
    if not url.startswith("sqlite:///") or ":memory:" in url or url == "sqlite://":
        return create_engine(url)
    duong = Path(url[len("sqlite:///"):])
    if not duong.exists():
        return create_engine(url)                               # để lỗi 'không có file' hiện ra đúng chỗ như trước
    try:
        nguon = sqlite3.connect(duong.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
            with engine.connect() as c:
                nguon.backup(c.connection.dbapi_connection)
        finally:
            nguon.close()
        return engine
    except Exception as e:                                      # không chép được vào RAM (đường dẫn lạ...): dùng file như trước, không để app chết
        log.warning("Không chép được %s vào RAM (%s: %s); dùng file trực tiếp.", duong, type(e).__name__, e)
        return create_engine(url)


# ============================================================== 6. làm sạch trạng thái phiên đọc từ CSDL
def _so(v, lo, hi):
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None


def _ds_chuoi(v, toi_da=120, dai=64):
    return [x for x in v[:toi_da] if isinstance(x, str) and len(x) <= dai] if isinstance(v, list) else []


def _dict_nho(v, gioi_han=6000):
    try:
        return v if isinstance(v, dict) and len(json.dumps(v, ensure_ascii=False)) <= gioi_han else None
    except (TypeError, ValueError):
        return None


def _gan_day(v) -> list:
    return [{"hoi": x["hoi"][:300], "dap": x["dap"][:700]} for x in v[-3:] if isinstance(x, dict) and isinstance(x.get("hoi"), str) and isinstance(x.get("dap"), str)] \
        if isinstance(v, list) else []


def lam_sach_trang_thai(d) -> dict:
    """Phiên được lưu trong nhat_ky.db; nếu file đó bị sửa, giá trị lạ không được lọt vào luồng xử lý.
    Chỉ giữ giá trị đúng kiểu và đúng miền; còn lại về mặc định."""
    if not isinstance(d, dict):
        return {}
    uu = d.get("uu_tien")
    huong = d.get("huong")
    xin = d.get("xin_gemini")
    return {
        "khoa": _so(d.get("khoa"), 2022, 2025), "khoa_khac": _so(d.get("khoa_khac"), 1990, 2100), "hoc_ky": _so(d.get("hoc_ky"), 1, 8), "nam": _so(d.get("nam"), 1, 6),
        "tc_muon": _so(d.get("tc_muon"), 1, 40),
        "huong": huong if isinstance(huong, str) and re.fullmatch(r"[A-Za-z0-9_]{1,16}", huong) else None,
        "mon_dat": _ds_chuoi(d.get("mon_dat")), "mon_chua_dat": _ds_chuoi(d.get("mon_chua_dat")),
        "lop_chon": _ds_chuoi(d.get("lop_chon"), dai=120), "mon_goi_y": _ds_chuoi(d.get("mon_goi_y")),
        "uu_tien": {k: v for k, v in list(uu.items())[:120] if isinstance(k, str) and len(k) <= 64 and _so(v, 1, 5)}
                   if isinstance(uu, dict) else {},
        "tranh": [list(x) for x in doc_lai(d.get("tranh"))],
        "co_dinh": {k: v for k, v in list(d["co_dinh"].items())[:60] if isinstance(k, str) and len(k) <= 16 and isinstance(v, str) and re.fullmatch(r"\d{1,3}", v)}
                   if isinstance(d.get("co_dinh"), dict) else {},
        "gan_day": _gan_day(d.get("gan_day")), "lich_cho": _ds_chuoi(d.get("lich_cho"), dai=120), "moi_dk": d.get("moi_dk") is True, "the_cho": _dict_nho(d.get("the_cho")),
        "cho_hoi": _dict_nho(d.get("cho_hoi")), "lan_cuoi": _dict_nho(d.get("lan_cuoi")),
        "so_lan_hieu_sai": _so(d.get("so_lan_hieu_sai"), 0, 50) or 0,
        "xin_gemini": {"cau": xin["cau"][:500], "cuu": xin.get("cuu") is True, "chac": xin.get("chac") is True,
                       "y_dinh": xin["y_dinh"][:32] if isinstance(xin.get("y_dinh"), str) else None,
                       "ho_so": re.sub(r"[<>]", " ", xin["ho_so"][:1500]) if isinstance(xin.get("ho_so"), str) else "",
                       "gan_day": _gan_day(xin.get("gan_day")), "ro": xin["ro"][:500] if isinstance(xin.get("ro"), str) else None}
                      if isinstance(xin, dict) and isinstance(xin.get("cau"), str) and xin["cau"] else None,
        "da_nhac_gia_dinh": d.get("da_nhac_gia_dinh") is True,
        "y_dinh_cuoi": d["y_dinh_cuoi"][:64] if isinstance(d.get("y_dinh_cuoi"), str) else None,
        "cau_cuoi": d["cau_cuoi"][:500] if isinstance(d.get("cau_cuoi"), str) else None,
    }


# ============================================================== 7. kiểm chứng độc lập kết quả
def kiem_chung_lop(s: Session, ds_ma_lop: List[str]) -> List[str]:
    """Kiểm tra lại một nhóm lớp bằng ĐƯỜNG KHÁC với luat.py: truy vấn SQL trực tiếp, tự so khoảng tiết.
    Dùng khi bot nói "không trùng lịch / còn chỗ": nếu đường độc lập thấy vấn đề thì kết luận của bot không được hiển thị.
    Trả danh sách vấn đề (rỗng = nhất quán)."""
    ds = list(dict.fromkeys(ds_ma_lop))
    if not ds:
        return []
    tham_so = bindparam("ds", expanding=True)
    lop = {r[0]: r for r in s.execute(text("SELECT ma_lop, si_so_toi_da, da_dang_ky FROM lop_hoc_phan WHERE ma_lop IN :ds")
                                      .bindparams(tham_so), {"ds": ds})}
    buoi: Dict[str, list] = {}
    for ma, thu, bd, kt in s.execute(text("SELECT ma_lop, thu, tiet_bd, tiet_kt FROM buoi_hoc WHERE ma_lop IN :ds")
                                     .bindparams(bindparam("ds", expanding=True)), {"ds": ds}):
        buoi.setdefault(ma, []).append((thu, bd, kt))
    van_de = []
    for m in ds:
        if m not in lop:
            van_de.append(f"không có lớp {m} trong dữ liệu")
        elif lop[m][1] - lop[m][2] <= 0:
            van_de.append(f"lớp {m} đã đầy")
    for i in range(len(ds)):
        for j in range(i + 1, len(ds)):
            for (t1, a1, b1) in buoi.get(ds[i], []):
                for (t2, a2, b2) in buoi.get(ds[j], []):
                    if t1 == t2 and a1 <= b2 and a2 <= b1:
                        van_de.append(f"lớp {ds[i]} trùng lịch với lớp {ds[j]} (thứ {t1})")
    return van_de


_BOT_NOI_HOP_LE = ("Lựa chọn của bạn hợp lệ", "Thời khóa biểu gợi ý (không trùng lịch")
CAU_KHONG_NHAT_QUAN = ("Mình vừa kiểm tra lại và thấy kết quả chưa nhất quán nên không hiển thị để tránh làm bạn đăng ký sai. "
                       "Bạn mở “Đăng ký học phần” để xem giờ và số chỗ từng lớp, hoặc hỏi phòng đào tạo.")
CAU_CHE_DO_AN_TOAN = ("Hệ thống đang kiểm tra lại dữ liệu lớp học nên mình tạm dừng tư vấn để tránh đưa thông tin sai. "
                      "Bạn vui lòng chờ đến khi kiểm tra xong, hoặc hỏi phòng đào tạo nếu đang gấp.")


def bot_khang_dinh_hop_le(noi_dung: str) -> bool:
    return any(c in noi_dung for c in _BOT_NOI_HOP_LE)


# ============================================================== dòng lệnh quản trị
def _khoi_phuc(file_db: str, file_xlsx: str) -> None:
    from backend.du_lieu import load_data
    from backend.du_lieu.models import Base
    if Path(file_db).exists():
        cu = Path(f"{file_db}.hong-{dt.datetime.now():%Y%m%d-%H%M%S}")
        Path(file_db).rename(cu)
        print(f"Đã giữ bản cũ thành {cu}")
    e = create_engine(f"sqlite:///{file_db}")
    Base.metadata.create_all(e)
    with Session(e) as ses:
        load_data.nap_hoc_phan(ses)
        load_data.nap_lop_mo(ses)
        load_data.nap_mon_khong_lop(ses)
        ses.commit()
    print(f"Đã dựng lại {file_db} từ {file_xlsx}. Chạy 'python -m backend.an_toan.bao_mat kiem-tra' để đối chiếu với manifest.")


def main(argv: List[str]) -> int:
    file_db = os.environ.get("CHATBOT_DB", "sqlite:///chatbot.db").replace("sqlite:///", "", 1)
    file_xlsx = os.environ.get("CHATBOT_XLSX", "data/BCSE_du_lieu.xlsx")
    manifest = os.environ.get("CHATBOT_MANIFEST", "toan_ven.json")
    lenh = argv[1] if len(argv) > 1 else ""
    if lenh == "tao-manifest":
        ghi_manifest(manifest, tao_manifest(file_xlsx, create_engine(f"sqlite:///{file_db}")))
        print(f"Đã ghi {manifest}")
    elif lenh == "kiem-tra":
        m = doc_manifest(manifest)
        if m is None:
            print(f"Chưa có {manifest}; chạy 'python -m backend.an_toan.bao_mat tao-manifest' trước.")
            return 2
        khac = so_manifest(m, file_xlsx, create_engine(f"sqlite:///{file_db}"))
        print("Dữ liệu khớp manifest." if not khac else "KHÁC BIỆT:\n- " + "\n- ".join(khac))
        return 1 if khac else 0
    elif lenh == "khoi-phuc":
        _khoi_phuc(file_db, file_xlsx)
    elif lenh == "don-nhat-ky":
        from backend.an_toan import nhat_ky
        ngay = int(argv[2]) if len(argv) > 2 else 90
        with Session(nhat_ky.tao_engine(os.environ.get("CHATBOT_LOG_DB", "sqlite:///nhat_ky.db"), cho_phep_khoa=True)) as nk:
            print(f"Đã xóa {nhat_ky.xoa_nhat_ky_cu(nk, ngay)} lượt chat cũ hơn {ngay} ngày.")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
