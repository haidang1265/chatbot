"""Đọc điều kiện về thời gian trong câu: "tránh sáng thứ 2", "mình bận thứ 3, 5", "chỉ học buổi chiều", "chiều thứ 6 có môn nào".

    g = doc_gio("xếp lịch giúp mình nhưng tránh sáng thứ 2")
    g.tranh   -> {(2, 1, 5)}         các khoảng (thứ, tiết đầu, tiết cuối) không được xếp lớp vào
    g.nhac    -> set()               khoảng được nhắc mà KHÔNG kèm ý tránh/chỉ (câu hỏi "chiều thứ 6 có môn nào?")

Đây là MONG MUỐN của sinh viên, không phải ràng buộc cứng của trường: chỉ dùng để lọc lớp và phải nói rõ môn nào vì thế không xếp được.
Quy ước buổi: sáng = tiết 1–5, chiều = tiết 6–10, tối = từ tiết 11.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Set, Tuple

Khoang = Tuple[int, int, int]
TIET_CUOI = 16
SANG, CHIEU, TOI = (1, 5), (6, 10), (11, TIET_CUOI)
QUY_UOC = "sáng là tiết 1–5, chiều là tiết 6–10, tối từ tiết 11"
CA_NGAY = (1, TIET_CUOI)
TEN_BUOI = {SANG: "sáng", CHIEU: "chiều", TOI: "tối"}
MOI_THU = tuple(range(2, 9))
_THU_CHU = {"hai": 2, "ba": 3, "tu": 4, "nam": 5, "sau": 6, "bay": 7}

_NE = re.compile(r"(?:tranh|ne|tru|dung(?: co)?(?: xep| hoc)?|nghi|ban|trong|di lam(?: them)?|"
                 r"(?:khong|ko|k|chang)(?: nen| the| muon| thich| can)*(?: hoc| ranh| xep| co| di| den| len| dang ky)(?: duoc| hoc| lich| tiet(?! \d)| lop)*|"
                 r"(?:khong|ko|k) (?:muon|thich))(?= |$)")
_CHI = re.compile(r"(?:chi(?: co the| con| muon| can)*(?: hoc| ranh| xep| di| den| len| dang ky| co)*|ranh|"
                  r"(?:don|het|gom)(?: het| lich)? vao|xep(?: lich)?(?: hoc)? vao)(?= |$)")
_NGAT = re.compile(r"(?:nhung|nen|xep|roi|con)(?= |$)")
_XOA = re.compile(r"(?<![a-z0-9])(?:bo (?:het )?(?:dieu kien|yeu cau)(?: ve)?(?: thoi gian| gio| lich)?|(?:khong|ko) (?:can )?tranh(?: gio| thu| buoi)?(?: nao)?(?: nua)?|"
                  r"(?:buoi|gio|ngay|thu|luc) nao cung duoc|hoc (?:buoi|gio|ngay|luc) nao cung duoc)(?![a-z0-9])")


@dataclass
class GioHoc:
    tranh: Set[Khoang] = field(default_factory=set)
    nhac: Set[Khoang] = field(default_factory=set)
    chi: Set[Khoang] = field(default_factory=set)    # khoảng được nói là "chỉ học / rảnh"; phần bù của nó đã nằm trong tranh
    xoa: bool = False                                # "buổi nào cũng được": bỏ điều kiện đã nêu trước đó


def _bo_dau(t: str) -> str:
    t = unicodedata.normalize("NFD", t.replace("đ", "d"))
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _gop_buoi(cac: List[tuple]) -> Set[Khoang]:
    """Ghép buổi với thứ: "sáng thứ 2, 4 và chiều thứ 6" (buổi đứng trước) hoặc "thứ 2 buổi sáng" (buổi đứng liền sau thứ)."""
    ra: Set[Khoang] = set()
    nhom: List[dict] = []                            # {"buoi": [...], "thu": [...]}
    for loai, gia_tri, lien in cac:
        cuoi = nhom[-1] if nhom else None
        if loai == "buoi":
            if cuoi and not cuoi["thu"]:
                cuoi["buoi"].append(gia_tri)                  # "sáng và chiều thứ 2"
            elif cuoi and lien and not cuoi["buoi"]:
                cuoi["buoi"].append(gia_tri)                  # "thứ 2 buổi sáng"
                cuoi["dong"] = True
            else:
                nhom.append({"buoi": [gia_tri], "thu": []})
        elif cuoi and not cuoi.get("dong"):
            cuoi["thu"] += gia_tri
        else:
            nhom.append({"buoi": [], "thu": list(gia_tri)})
    for n in nhom:
        for t in n["thu"] or MOI_THU:
            for a, b in n["buoi"] or [CA_NGAY]:
                ra.add((t, a, b))
    return ra


def _phan_bu(giu: Set[Khoang]) -> Set[Khoang]:
    """Mọi khoảng nằm ngoài các khoảng được giữ ("chỉ học buổi sáng" -> tránh chiều và tối)."""
    ra = set()
    for t in MOI_THU:
        ranh = [any(x == t and a <= tiet <= b for x, a, b in giu) for tiet in range(1, TIET_CUOI + 1)]
        dau = None
        for i, duoc in enumerate(ranh + [True], 1):
            if not duoc and dau is None:
                dau = i
            elif duoc and dau is not None:
                ra.add((t, dau, i - 1))
                dau = None
    return ra


def doc_gio(cau: str) -> GioHoc:
    tho = re.findall(r"[^\W_]+|[,;.?!–-]", unicodedata.normalize("NFC", str(cau)).lower())
    goc = [_bo_dau(w) for w in tho]
    co_dau = any(a != b for a, b in zip(tho, goc))   # câu viết có dấu thì "sang" không phải "sáng", "tôi" không phải "tối"
    n = len(goc)
    dung = lambda i, chu: tho[i] == chu or (not co_dau and tho[i] == _bo_dau(chu))
    vi_tri, chuoi = [], ""
    for i, w in enumerate(goc):
        vi_tri.append(len(chuoi))
        chuoi += w + " "

    def khop(mau, i):
        m = mau.match(chuoi, vi_tri[i])
        return m and len(m.group(0).split())

    def doc_thu(i):
        """(danh sách thứ, vị trí kết thúc) bắt đầu tại i, hoặc None."""
        def mot(k, can_thu):
            if k >= n:
                return None
            if re.fullmatch(r"t[2-7]", goc[k]):
                return int(goc[k][1]), k + 1
            if goc[k] == "cn":
                return 8, k + 1
            if goc[k] == "chu" and k + 1 < n and goc[k + 1] == "nhat":
                return 8, k + 2
            if tho[k] in ("thứ", "thu") and k + 1 < n:
                g = goc[k + 1]
                if re.fullmatch(r"[2-7]", g):
                    return int(g), k + 2
                if g in _THU_CHU:
                    return _THU_CHU[g], k + 2
                return None
            if not can_thu and re.fullmatch(r"[2-7]", goc[k]) and not (k + 1 < n and re.fullmatch(r"tc|tin|mon|lop|cho|tiet|buoi|nhom|hoc", goc[k + 1])):
                return int(goc[k]), k + 1
            return None
        if goc[i] in ("cuoi", "dau") and i + 1 < n and goc[i + 1] == "tuan":
            return ([7, 8] if goc[i] == "cuoi" else [2, 3, 4]), i + 2
        x = mot(i, True)
        if not x:
            return None
        ds, k = [x[0]], x[1]
        while k < n:
            noi = goc[k] if goc[k] in (",", "va", "voi", "hoac", "hay", "den", "-", "–") or tho[k] == "tới" else None
            y = mot(k + 1 if noi else k, bool(not noi))
            if not y:
                break
            khoang = noi in ("den", "toi") or (noi in ("-", "–") and not (y[1] < n and goc[y[1]] in ("-", "–")) and len(ds) == 1)
            ds += list(range(ds[-1] + 1, y[0] + 1)) if khoang and y[0] > ds[-1] else [y[0]]
            k = y[1]
        return ds, k

    def doc_buoi(i):
        if dung(i, "sáng") and not (i and goc[i - 1] in ("doi", "chuyen") and tho[i] == "sang"):
            return ((1, 3), i + 2) if i + 1 < n and goc[i + 1] == "som" else (SANG, i + 1)
        if goc[i] == "chieu":
            return CHIEU, i + 1
        if goc[i] == "trua" and tho[i] in ("trưa", "trua"):
            return (5, 6), i + 1
        if tho[i] == "tối" and not (i + 1 < n and goc[i + 1] in ("da", "thieu", "uu")):
            return TOI, i + 1
        if tho[i] == "toi" and not co_dau and ((i and goc[i - 1] == "buoi") or (i + 1 < n and goc[i + 1] == "thu")):
            return TOI, i + 1
        if goc[i] == "ban" and i + 1 < n and goc[i + 1] == "ngay" and tho[i] == "ban":
            return (1, 10), i + 2
        if goc[i] == "tiet" and i + 1 < n and goc[i + 1].isdigit():
            a, k = int(goc[i + 1]), i + 2
            if k + 1 < n and goc[k] in ("-", "–", "den") and goc[k + 1].isdigit():
                return (a, int(goc[k + 1])), k + 2
            return (a, a), k
        return None

    def co_gio(i):
        while i < n and goc[i] in ("buoi", "cac", "ca", "ngay", "vao", "hoc", "nhung"):
            i += 1
        return i < n and bool(doc_thu(i) or doc_buoi(i))

    khuc: List[dict] = [{"kieu": None, "gio": []}]
    i, cuoi_gio = 0, -9
    while i < n:
        gio = doc_thu(i)
        buoi = None if gio else doc_buoi(i)
        if gio or buoi:
            gt, k = gio or buoi
            lien = all(goc[x] in ("buoi", "vao") for x in range(cuoi_gio, i)) if cuoi_gio >= 0 else False
            khuc[-1]["gio"].append(("thu" if gio else "buoi", gt, lien))
            cuoi_gio = i = k
            continue
        so = khop(_NE, i)
        if so:
            w = goc[i]
            that = {"ne": dung(i, "né"), "tru": dung(i, "trừ"), "dung": dung(i, "đừng") and (co_dau or so > 1),
                    "nghi": dung(i, "nghỉ"), "trong": tho[i] == "trống" or (not co_dau and co_gio(i + 1)), "ban": tho[i] == "bận" or (not co_dau and co_gio(i + 1))}.get(w, True)
            if that:
                truoc = khuc[-1]
                if truoc["kieu"] is None and truoc["gio"] and (i + so >= n or not goc[i + so].isalnum()):
                    truoc["kieu"] = "tranh"                             # "chiều thứ 2 mình không rảnh, ...": giờ đứng trước, vế này đã trọn
                    khuc.append({"kieu": None, "gio": []})
                else:
                    khuc.append({"kieu": "tranh", "gio": []})
                i += so
                continue
        so = khop(_CHI, i)
        if so and (goc[i] != "chi" or tho[i] in ("chỉ", "chi")):
            khuc.append({"kieu": "chi", "gio": []})
            i += so
            continue
        if khop(_NGAT, i) and tho[i] not in ("nền",):
            khuc.append({"kieu": None, "gio": []})
        i += 1

    g = GioHoc(xoa=bool(_XOA.search(" ".join(w for w in goc if w.isalnum()))))
    if g.xoa:
        return g
    for j, k in enumerate(khuc):
        if k["kieu"] == "tranh" and not k["gio"] and j and khuc[j - 1]["kieu"] is None and khuc[j - 1]["gio"]:
            k["gio"], khuc[j - 1]["gio"] = khuc[j - 1]["gio"], []      # "sáng thứ 2 mình bận": giờ đứng trước
    for k in khuc:
        o = _gop_buoi(k["gio"]) if k["gio"] else set()
        if k["kieu"] == "tranh":
            g.tranh |= o
        elif k["kieu"] == "chi":
            g.chi |= o
        else:
            g.nhac |= o
    if g.chi:
        g.tranh |= _phan_bu(g.chi)
    return g


# ---------------------------------------------------------------- dùng khoảng giờ
def cham(lop, khoang: Iterable[Khoang]) -> bool:
    """Lớp có buổi nào chạm vào một trong các khoảng không."""
    return any(b.thu == t and b.tiet_bd <= hi and lo <= b.tiet_kt for b in lop.buoi for t, lo, hi in khoang)


def viet_gio(khoang: Iterable[Khoang]) -> str:
    """{(2,1,5)} -> "sáng thứ 2"; khoảng giống nhau ở mọi ngày thì viết "buổi sáng mọi ngày"."""
    theo_thu, theo_kieu = {}, {}
    for t, lo, hi in sorted(khoang):
        theo_thu.setdefault(t, set()).update(range(lo, min(hi, TIET_CUOI) + 1))
    for t, tiet in theo_thu.items():
        theo_kieu.setdefault(frozenset(tiet), []).append(t)
    ra = []
    for tiet, thu in sorted(theo_kieu.items(), key=lambda x: x[1]):
        moi = len(thu) == len(MOI_THU)
        ngay = "mọi ngày" if moi else " và ".join(([f"thứ {', '.join(str(t) for t in thu if t < 8)}"] if any(t < 8 for t in thu) else [])
                                                  + (["Chủ nhật"] if 8 in thu else []))
        doan = []
        for buoi in (SANG, CHIEU, TOI) if len(tiet) < TIET_CUOI else ():
            chung = set(range(buoi[0], buoi[1] + 1)) & tiet
            if chung:
                du = len(chung) == buoi[1] - buoi[0] + 1
                doan.append(("buổi " if moi else "") + TEN_BUOI[buoi] if du else
                            f"tiết {min(chung)}–{max(chung)}" if len(chung) > 1 else f"tiết {min(chung)}")
        ra.append(" ".join(x for x in (" và ".join(doan), ngay) if x))
    return "; ".join(ra)


def doc_lai(ds) -> List[Khoang]:
    """Đọc điều kiện đã lưu trong phiên; bỏ giá trị lạ."""
    ra = []
    for x in ds if isinstance(ds, list) else []:
        if isinstance(x, (list, tuple)) and len(x) == 3 and all(isinstance(v, int) and not isinstance(v, bool) for v in x) \
                and 2 <= x[0] <= 8 and 1 <= x[1] <= x[2] <= TIET_CUOI:
            ra.append(tuple(x))
    return ra[:60]
