"""Mã hóa nội dung hội thoại trong nhat_ky.db bằng mật khẩu.

  * Mỗi ô nội dung (câu hỏi, câu trả lời, trạng thái phiên, tên người thử, ghi chú) được mã hóa riêng bằng AES-256-GCM.
    Các cột số liệu (ý định, độ tin cậy, thời gian, đánh giá, mã phiên) để thường để thống kê vẫn chạy.
  * Khóa dữ liệu là 32 byte ngẫu nhiên. Mật khẩu (qua scrypt, cố ý chậm để khó dò) chỉ dùng để "bọc" khóa đó, nên đổi mật khẩu
    không phải mã hóa lại dữ liệu. Khóa đã bọc nằm trong bảng ma_hoa của chính nhat_ky.db; mật khẩu không được lưu ở đâu cả.
  * QUÊN MẬT KHẨU LÀ MẤT NỘI DUNG: không có cửa sau.

Dùng:
    python -m backend.an_toan.mat_ma trang-thai        # đã mã hóa chưa
    python -m backend.an_toan.mat_ma doi-mat-khau      # tắt chatbot trước khi đổi
Bình thường bạn không cần gọi file này: `python chay.py` tự hỏi mật khẩu.
"""
from __future__ import annotations

import base64
import getpass
import logging
import os
import sys
from typing import Optional

from sqlalchemy import Text, text
from sqlalchemy.types import TypeDecorator

log = logging.getLogger("chatbot.mat_ma")

TIEN_TO = "mh1:"                                   # đánh dấu ô đã mã hóa (phiên bản 1)
KHONG_DOC_DUOC = "[không giải mã được]"
DA_KHOA = "[đã khóa]"
DAI_TOI_THIEU = 8
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 3}            # khoảng 32 MB RAM, vài phần mười giây mỗi lần thử mật khẩu
COT_MAT = {"phien": ("id", ["trang_thai", "nguoi_thu", "ghi_chu"]), "luot_chat": ("id", ["cau", "tra_loi"])}


class LoiMatKhau(Exception):
    """Sai mật khẩu, thiếu mật khẩu, hoặc thiếu thư viện. Thông điệp dành cho người dùng, không chứa bí mật."""


def _thu_vien():
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError:
        raise LoiMatKhau("Thiếu thư viện mã hóa. Chạy:  python -m pip install cryptography") from None
    return AESGCM, Scrypt, InvalidTag


def _khoa_tu_mat_khau(mat_khau: str, muoi: bytes, n: int, r: int, p: int) -> bytes:
    import unicodedata
    _, Scrypt, _ = _thu_vien()
    return Scrypt(salt=muoi, length=32, n=n, r=r, p=p).derive(unicodedata.normalize("NFC", mat_khau).encode("utf-8"))


class HopKhoa:
    """Giữ khóa dữ liệu trong RAM và mã hóa/giải mã từng ô."""

    def __init__(self, khoa: bytes):
        AESGCM, _, self._InvalidTag = _thu_vien()
        self._aes = AESGCM(khoa)

    def __repr__(self):
        return "HopKhoa(***)"

    def ma_hoa(self, noi_dung: str, cot: str) -> str:
        nonce = os.urandom(12)
        ct = self._aes.encrypt(nonce, noi_dung.encode("utf-8"), cot.encode())   # gắn tên cột: chép ô này sang cột khác là hỏng
        return TIEN_TO + base64.b64encode(nonce + ct).decode()

    def giai_ma(self, o: str, cot: str) -> str:
        """Ô bị sửa, bị chép sai cột, hoặc chữ thường bị chèn vào file đã mã hóa đều trả KHONG_DOC_DUOC, không làm sập máy chủ."""
        try:
            if not o.startswith(TIEN_TO):
                raise ValueError("ô chưa mã hóa trong file đã mã hóa")
            b = base64.b64decode(o[len(TIEN_TO):], validate=True)
            return self._aes.decrypt(b[:12], b[12:], cot.encode()).decode("utf-8")
        except (ValueError, self._InvalidTag):
            log.error("Có ô %s trong nhật ký không giải mã được (bị sửa hoặc hỏng).", cot)
            return KHONG_DOC_DUOC


class DangKhoa:
    """File đã mã hóa nhưng mở không có mật khẩu: chỉ làm được việc không cần đọc nội dung (dọn nhật ký cũ)."""

    def ma_hoa(self, noi_dung, cot):
        raise LoiMatKhau("Nhật ký đang khóa, không ghi được.")

    def giai_ma(self, o, cot):
        return DA_KHOA


class VanBanMat(TypeDecorator):
    """Kiểu cột tự mã hóa khi ghi, tự giải mã khi đọc. Khóa gắn theo engine; engine không có khóa thì cột như chữ thường."""
    impl = Text
    cache_ok = True

    def __init__(self, cot: str):
        super().__init__()
        self.cot = cot

    def process_bind_param(self, value, dialect):
        hop = getattr(dialect, "hop_khoa", None)
        return value if value is None or hop is None else hop.ma_hoa(value, self.cot)

    def process_result_value(self, value, dialect):
        hop = getattr(dialect, "hop_khoa", None)
        return value if value is None or hop is None else hop.giai_ma(value, self.cot)


# ---------------------------------------------------------------- mở khóa / bật mã hóa / đổi mật khẩu
_TAO_BANG = ("CREATE TABLE IF NOT EXISTS ma_hoa (id INTEGER PRIMARY KEY CHECK (id = 1), muoi TEXT NOT NULL, "
             "n INTEGER NOT NULL, r INTEGER NOT NULL, p INTEGER NOT NULL, khoa_boc TEXT NOT NULL)")


def _cau_hinh(engine):
    with engine.connect() as c:
        if not c.execute(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ma_hoa'")).first():
            return None
        return c.execute(text("SELECT muoi, n, r, p, khoa_boc FROM ma_hoa WHERE id = 1")).first()


def da_ma_hoa(engine) -> bool:
    return _cau_hinh(engine) is not None


def _boc(khoa: bytes, mat_khau: str) -> dict:
    muoi = os.urandom(16)
    hop = HopKhoa(_khoa_tu_mat_khau(mat_khau, muoi, **SCRYPT))
    return {"muoi": base64.b64encode(muoi).decode(), **SCRYPT, "khoa_boc": hop.ma_hoa(base64.b64encode(khoa).decode(), "khoa")}


def _mo_boc(ch, mat_khau: str) -> bytes:
    AESGCM, _, InvalidTag = _thu_vien()
    kek = _khoa_tu_mat_khau(mat_khau, base64.b64decode(ch.muoi), ch.n, ch.r, ch.p)
    b = base64.b64decode(ch.khoa_boc[len(TIEN_TO):])
    try:
        return base64.b64decode(AESGCM(kek).decrypt(b[:12], b[12:], b"khoa"))
    except InvalidTag:
        raise LoiMatKhau("Sai mật khẩu nhật ký.") from None


def kiem_do_manh(mat_khau: str) -> Optional[str]:
    if len(mat_khau) < DAI_TOI_THIEU:
        return f"Mật khẩu cần ít nhất {DAI_TOI_THIEU} ký tự."
    if len(set(mat_khau)) < 4:
        return "Mật khẩu quá đơn giản."
    return None


def mo_khoa(engine, mat_khau: str) -> HopKhoa:
    """File đã mã hóa: kiểm tra mật khẩu và trả hộp khóa. File chưa mã hóa: bật mã hóa cho toàn bộ dữ liệu cũ."""
    ch = _cau_hinh(engine)
    if ch is not None:
        return HopKhoa(_mo_boc(ch, mat_khau))
    loi = kiem_do_manh(mat_khau)
    if loi:
        raise LoiMatKhau(loi)
    khoa = os.urandom(32)
    hop, boc = HopKhoa(khoa), _boc(khoa, mat_khau)
    with engine.begin() as c:                      # một giao dịch: hoặc mã hóa hết và có khóa, hoặc không đổi gì
        c.execute(text(_TAO_BANG))
        n = 0
        for bang, (pk, cots) in COT_MAT.items():
            for dong in c.execute(text(f"SELECT {pk}, {', '.join(cots)} FROM {bang}")).all():
                moi = {k: hop.ma_hoa(v, f"{bang}.{k}") for k, v in zip(cots, dong[1:]) if v is not None}
                if moi:
                    c.execute(text(f"UPDATE {bang} SET {', '.join(f'{k} = :{k}' for k in moi)} WHERE {pk} = :pk"), {**moi, "pk": dong[0]})
                    n += 1
        c.execute(text("INSERT INTO ma_hoa (id, muoi, n, r, p, khoa_boc) VALUES (1, :muoi, :n, :r, :p, :khoa_boc)"), boc)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text("VACUUM"))                  # dựng lại file: chữ thường cũ không còn nằm trong các trang trống
    log.info("Đã bật mã hóa nhật ký (%d dòng cũ được mã hóa).", n)
    return hop


def doi_mat_khau(engine, cu: str, moi: str) -> None:
    ch = _cau_hinh(engine)
    if ch is None:
        raise LoiMatKhau("Nhật ký chưa mã hóa.")
    khoa = _mo_boc(ch, cu)
    loi = kiem_do_manh(moi)
    if loi:
        raise LoiMatKhau(loi)
    with engine.begin() as c:
        c.execute(text("UPDATE ma_hoa SET muoi=:muoi, n=:n, r=:r, p=:p, khoa_boc=:khoa_boc WHERE id = 1"), _boc(khoa, moi))


def hoi_mat_khau_moi(hoi=getpass.getpass) -> str:
    while True:
        a = hoi(f"Mật khẩu mới (ít nhất {DAI_TOI_THIEU} ký tự, gõ không hiện chữ): ")
        loi = kiem_do_manh(a)
        if loi:
            print(loi)
        elif hoi("Gõ lại mật khẩu: ") != a:
            print("Hai lần gõ không giống nhau, thử lại.")
        else:
            return a


def main(argv) -> int:
    from backend.an_toan import nhat_ky
    for luong in (sys.stdout, sys.stderr):
        if hasattr(luong, "reconfigure"):
            luong.reconfigure(encoding="utf-8", errors="replace")
    engine = nhat_ky.tao_engine(os.environ.get("CHATBOT_LOG_DB", "sqlite:///nhat_ky.db"), cho_phep_khoa=True)
    lenh = argv[1] if len(argv) > 1 else ""
    if lenh == "trang-thai":
        print("Nhật ký ĐÃ mã hóa." if da_ma_hoa(engine) else "Nhật ký CHƯA mã hóa. Chạy 'python chay.py' để đặt mật khẩu.")
    elif lenh == "doi-mat-khau":
        try:
            if not da_ma_hoa(engine):
                raise LoiMatKhau("Nhật ký chưa mã hóa. Chạy 'python chay.py' để đặt mật khẩu.")
            doi_mat_khau(engine, getpass.getpass("Mật khẩu hiện tại: "), hoi_mat_khau_moi())
        except LoiMatKhau as e:
            print(e)
            return 1
        print("Đã đổi mật khẩu.")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
