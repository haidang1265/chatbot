"""Bộ đọc cột "Lịch học" và "Lớp môn học" của file lớp mở.

Ví dụ:
    parse_lich_hoc("T4-(3-5)-MD-508,T7-(10-11)-Phòng Online 1")
    -> [Buoi(thu=4, tiet_bd=3, tiet_kt=5, phong="MD-508", online=False),
        Buoi(thu=7, tiet_bd=10, tiet_kt=11, phong="Phòng Online 1", online=True)]
"""
import re
import unicodedata
from dataclasses import dataclass
from typing import List

# Một buổi: T<thứ>-(<tiết đầu>-<tiết cuối>)-<phòng>; thứ 2..7 hoặc CN (= 8)
_BUOI = re.compile(r"^\s*(T([2-7])|CN)\s*-\s*\(\s*(\d+)\s*-\s*(\d+)\s*\)\s*(?:-\s*(.*?))?\s*$", re.IGNORECASE)
# Tách các buổi: dấu phẩy mà ngay sau là "T<số>-" hoặc "CN-"
_TACH = re.compile(r",\s*(?=(?:T[2-7]|CN)\s*-\s*\()", re.IGNORECASE)


@dataclass(frozen=True)
class Buoi:
    thu: int          # 2..7, CN = 8
    tiet_bd: int
    tiet_kt: int
    phong: str
    online: bool

    def trung(self, other: "Buoi") -> bool:
        """Hai buổi trùng khi cùng thứ và khoảng tiết giao nhau."""
        return self.thu == other.thu and self.tiet_bd <= other.tiet_kt and other.tiet_bd <= self.tiet_kt


def _co_online(phong: str) -> bool:
    s = unicodedata.normalize("NFC", phong).lower()
    return "online" in s or "trực tuyến" in s or "truc tuyen" in s


def parse_lich_hoc(text) -> List[Buoi]:
    """Trả về danh sách buổi học; ném ValueError nếu có đoạn không đọc được."""
    if text is None or not str(text).strip():
        return []
    ket_qua = []
    for phan in _TACH.split(str(text).strip()):
        m = _BUOI.match(phan)
        if not m:
            raise ValueError(f"Không đọc được buổi học: {phan!r}")
        thu = 8 if m.group(1).upper() == "CN" else int(m.group(2))
        bd, kt = int(m.group(3)), int(m.group(4))
        if bd > kt:
            raise ValueError(f"Tiết đầu lớn hơn tiết cuối: {phan!r}")
        phong = (m.group(5) or "").strip()
        ket_qua.append(Buoi(thu, bd, kt, phong, _co_online(phong)))
    return ket_qua


def co_trung_lich(cac_lop: List[List[Buoi]]):
    """Kiểm tra trùng giữa nhiều lớp. Trả về danh sách (i, j, buổi_i, buổi_j)."""
    loi = []
    for i in range(len(cac_lop)):
        for j in range(i + 1, len(cac_lop)):
            for a in cac_lop[i]:
                for b in cac_lop[j]:
                    if a.trung(b):
                        loi.append((i, j, a, b))
    return loi
