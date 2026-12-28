"""Thời khóa biểu do Gemini đề xuất: Gemini chỉ gửi DANH SÁCH LỚP, máy kiểm tra, lấy giờ học từ dữ liệu và dựng lịch để giao diện vẽ lưới.

  1. Khi câu hỏi là xếp hoặc sửa lịch, Gemini trả thêm trường "lich": [{"mon": "CSE3045", "nhom": "1"}, ...].
  2. kiem() soát từng lớp: có thật không, còn chỗ không, trùng nhau không, có rơi vào giờ sinh viên muốn tránh không.
  3. Có lỗi thì Gemini được chọn lại MỘT lần, kèm lý do. Vẫn lỗi thì chot() tự chỉnh: giữ môn ưu tiên cao hơn, đổi nhóm nếu đổi được, không thì
     bỏ môn, và viet() nói rõ đã chỉnh gì.
  4. Giờ học và tổng tín chỉ trong lịch luôn lấy từ dữ liệu, không lấy từ chữ Gemini viết.

Module này chỉ dùng DeBai (đã gom sẵn), không đụng CSDL và không gọi mạng.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from backend.hieu_cau.rut_thong_tin import doc_ma_khac
from backend.tu_van.giai_thich import nhan_lop

TOI_DA_LOP_LICH = 20
CAU_DUNG_LICH = "Dùng lịch này"
MO_DAU = "Lịch Gemini đề xuất (máy đã kiểm tra: không trùng lịch, các lớp đều còn chỗ):"
BAC = {"bat_buoc": 3, "dieu_kien": 4, "tu_chon": 5}          # cùng thang bậc với tu_van.py; môn học lại là bậc 1

LOI_THIEU_LICH = "trường lich đang trống trong khi câu trả lời nói đã có lịch; điền đủ các lớp vào lich"
CAU_KHONG_CO_LICH = "Gemini chưa đưa ra được danh sách lớp dùng được nên mình không vẽ lịch từ câu này. Bạn dùng lịch của trợ lý, hoặc hỏi lại với yêu cầu cụ thể hơn."
_RE_DA_XEP = re.compile(r"(?:đã|vừa) (?:xếp|sắp|lên|tạo|lập|điều chỉnh|chỉnh|sửa|cập nhật|bỏ|loại|đổi|thay)|tiết \d|(?:lịch|thời khóa biểu)[^.\n]{0,30} (?:như sau|dưới đây|gồm)", re.I)


def noi_da_xep(noi: str) -> bool:
    return bool(_RE_DA_XEP.search(noi))


SCHEMA_LICH = {"type": "OBJECT",
               "properties": {"nguon": {"type": "STRING", "enum": ["du_lieu", "chung", "ca_hai"]}, "tra_loi": {"type": "STRING"},
                              "lich": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"mon": {"type": "STRING"}, "nhom": {"type": "STRING"}},
                                                                  "required": ["mon", "nhom"]}}},
               "required": ["nguon", "tra_loi", "lich"]}

CHI_DAN_LICH = """

SINH VIÊN ĐANG MUỐN XẾP HOẶC SỬA LỊCH HỌC (các quy tắc dưới đây thay cho quy tắc ở trên nếu khác nhau)
Điền thêm trường lich: danh sách ĐẦY ĐỦ các lớp của cả kỳ mà bạn đề xuất. Mỗi phần tử gồm mon (mã môn, ví dụ "CSE3045"; môn Giáo dục thể chất thì ghi mã lớp như "PES1003") và nhom (số nhóm), chép đúng từ <du_lieu>.
- Làm đúng điều sinh viên yêu cầu: môn họ muốn bỏ thì không đưa vào, môn họ muốn học thì đưa vào, tránh giờ họ bận, tổng tín chỉ gần mức họ muốn.
- Nếu họ muốn sửa lịch đã có (trong <cuoc_tro_chuyen> hoặc "lớp đang cân nhắc") thì bắt đầu từ lịch đó và chỉ đổi phần họ yêu cầu. Lịch trong <ket_qua_tra> do luật tính, có thể đã hiểu sai câu hỏi: phần nào trái với yêu cầu của sinh viên thì bỏ qua.
- Chỉ đưa vào môn mà <du_lieu> ghi là kỳ này có lớp còn chỗ.
- Mỗi môn một lớp, chỉ chọn lớp còn chỗ. Hai lớp cùng thứ mà tiết chồng nhau thì KHÔNG được chọn cả hai: so thứ và tiết của từng cặp trước khi trả lời.
- Hệ thống sẽ kiểm tra lich, lấy giờ học, cộng tín chỉ và vẽ thời khóa biểu. Vì vậy trong tra_loi KHÔNG liệt kê lớp, giờ học hay tổng tín chỉ. Chỉ viết 2 đến 4 câu: đã làm theo yêu cầu nào, và điều cần lưu ý với riêng họ (ví dụ môn bắt buộc bị bỏ thì phải học ở kỳ khác).
- Nếu thật ra họ không cần lịch, để lich là []."""


@dataclass
class Lop:
    ma: str                       # mã môn
    nhom: str
    ma_lop: str
    buoi: frozenset
    con: int


@dataclass
class Lich:
    lop: List[Lop] = field(default_factory=list)
    chinh: List[str] = field(default_factory=list)            # những gì máy đã chỉnh so với đề xuất của Gemini


def doc_dau_ra(tho: str):
    """(nguồn, câu trả lời, [(môn, nhóm)]). Phần chữ đọc như câu trả lời thường; phần lịch sai kiểu thì bỏ từng dòng sai."""
    from backend.gemini.viet_tra_loi import doc_dau_ra as doc_chu
    d = json.loads(tho)
    lich = d.get("lich") if isinstance(d, dict) else None
    ra = []
    for x in (lich if isinstance(lich, list) else [])[:TOI_DA_LOP_LICH]:
        if isinstance(x, dict) and isinstance(x.get("mon"), str) and isinstance(x.get("nhom"), (str, int)):
            ra.append((x["mon"].strip()[:80], str(x["nhom"]).strip()[:20]))
    if ra and isinstance(d.get("tra_loi"), str) and not d["tra_loi"].strip():
        d["tra_loi"] = "Mình xếp lịch theo yêu cầu của bạn."
        tho = json.dumps(d, ensure_ascii=False)
    return (*doc_chu(tho), ra)


# ============================================================== kiểm tra
def _trung(a, b) -> Optional[Tuple[int, int, int]]:
    """Khoảng tiết chung đầu tiên của hai lớp, None nếu không trùng."""
    for t1, a1, b1 in sorted(a):
        for t2, a2, b2 in sorted(b):
            if t1 == t2 and max(a1, a2) <= min(b1, b2):
                return t1, max(a1, a2), min(b1, b2)
    return None


def _viet(x) -> str:
    return f"{'Chủ nhật' if x[0] == 8 else f'thứ {x[0]}'} tiết {x[1]}–{x[2]}"


def _cac_lop(de, ma: str) -> List[Lop]:
    return [Lop(ma, n, l["ma_lop"], frozenset(l["buoi"]), l["con"]) for n, ds in de.mon[ma]["lop"].items() for l in ds]


def _tim_mon(de, mon: str) -> Tuple[Optional[str], str]:
    """(mã môn, tiền tố mã lớp). Nhận mã môn, mã cũ, tên môn, hoặc mã lớp thể chất ("PES1003")."""
    k = re.sub(r"\s+", " ", mon).strip()
    for ma, m in de.mon.items():
        if k.upper() == ma or k.lower() == m["ten"].lower():
            return ma, ""
    khac = doc_ma_khac().get(k.upper())
    if khac and khac["ma"] in de.mon:
        return khac["ma"], ""
    dau = k.upper().split(" ")[0]
    if re.fullmatch(r"[A-Z]{3}\d{4}", dau):
        for ma in de.mon:
            if any(l.ma_lop.split()[0] == dau for l in _cac_lop(de, ma)):
                return ma, dau
    return None, ""


def _doi_ra_lop(de, de_xuat) -> Tuple[List[Lop], List[str]]:
    """Đổi (môn, nhóm) thành lớp thật. Trả thêm danh sách lỗi."""
    ra, loi, da = [], [], set()
    for mon, nhom in de_xuat:
        ma, dau = _tim_mon(de, mon)
        if ma is None:
            loi.append(f"trong lich có môn không tồn tại: {mon[:40]}")
            continue
        if ma in da:
            continue
        ten, n = de.mon[ma]["ten"], re.search(r"\d+", nhom)
        cac = [l for l in _cac_lop(de, ma) if n and l.nhom == n.group(0).lstrip("0") and l.ma_lop.startswith(dau)]
        if not cac:
            co = sorted(de.mon[ma]["lop"], key=lambda x: (len(x), x))
            loi.append(f"trong lich, {ten} không có nhóm {nhom} (các nhóm có: {', '.join(co)})" if co else f"trong lich, {ten} kỳ này chưa mở lớp")
            if not co:
                continue
            cac = [Lop(ma, "", "", frozenset(), 0)]            # môn có thật, nhóm sai: để chot() tìm nhóm khác
        da.add(ma)
        ra.append(next((l for l in cac if l.con > 0 and not any(_trung(l.buoi, x.buoi) for x in ra)), cac[0]))
    return ra, loi


def _cham_gio_tranh(de, l: Lop):
    return _trung(l.buoi, de.gio_tranh)


def _thay_the(de, l: Lop, con_lai: List[Lop]) -> List[Lop]:
    """Các nhóm khác của cùng môn còn chỗ, không trùng với phần còn lại và không rơi vào giờ muốn tránh; nhóm nhiều chỗ đứng trước."""
    return sorted((x for x in _cac_lop(de, l.ma) if x.ma_lop != l.ma_lop and x.con > 0 and not _cham_gio_tranh(de, x)
                   and not any(_trung(x.buoi, y.buoi) for y in con_lai)), key=lambda x: -x.con)


def kiem(de, de_xuat) -> List[str]:
    """Mọi lỗi của danh sách lớp, viết để Gemini đọc và chọn lại. Rỗng = dùng được nguyên vẹn."""
    ds, loi = _doi_ra_lop(de, de_xuat)
    ds = [l for l in ds if l.ma_lop]
    ten = lambda l: f"{de.mon[l.ma]['ten']} nhóm {l.nhom}"
    for i, l in enumerate(ds):
        khac = [x for x in ds if x is not l]
        doi = _thay_the(de, l, khac)
        cach = f"có thể đổi {de.mon[l.ma]['ten']} sang nhóm {doi[0].nhom}" if doi else f"không có nhóm nào khác hợp cho {de.mon[l.ma]['ten']}"
        if l.con <= 0:
            loi.append(f"trong lich, {ten(l)} đã đầy; {cach}")
        gio = _cham_gio_tranh(de, l)
        if gio:
            loi.append(f"trong lich, {ten(l)} rơi vào giờ sinh viên muốn tránh ({_viet(gio)}); {cach}")
        for x in ds[i + 1:]:
            g = _trung(l.buoi, x.buoi)
            if g:
                doi_x = _thay_the(de, x, [y for y in ds if y is not x])
                cach2 = f"đổi {de.mon[x.ma]['ten']} sang nhóm {doi_x[0].nhom}" if doi_x else f"đổi {de.mon[l.ma]['ten']} sang nhóm {doi[0].nhom}" if doi else "phải bỏ một trong hai môn"
                loi.append(f"trong lich, {ten(l)} và {ten(x)} trùng nhau {_viet(g)}; {cach2}")
    return loi


def _bac(de, ma: str) -> int:
    return 1 if ma in de.chua_dat else BAC.get(de.mon[ma]["loai"], 5)


def chot(de, de_xuat) -> Lich:
    """Lịch cuối cùng, chắc chắn hợp lệ. Xét môn theo bậc ưu tiên rồi theo thứ tự Gemini đưa; giữ nhóm Gemini chọn khi được."""
    ds, _ = _doi_ra_lop(de, de_xuat)
    kq, bo = Lich(), []
    for mon, _ in de_xuat:                                    # môn không dựng được lớp: vẫn phải nói cho sinh viên biết
        ma = _tim_mon(de, mon)[0]
        if ma is None or not de.mon[ma]["lop"]:
            bo.append(f"Bỏ {de.mon[ma]['ten']}: kỳ này chưa mở lớp." if ma else "Bỏ một môn không có trong dữ liệu của trường.")
    for _, l in sorted(enumerate(ds), key=lambda x: (_bac(de, x[1].ma), x[0])):
        ten = de.mon[l.ma]["ten"]
        vuong = next(((x, g) for x in kq.lop if (g := _trung(l.buoi, x.buoi))), None)
        gio = _cham_gio_tranh(de, l) if l.ma_lop else None
        if l.ma_lop and l.con > 0 and not vuong and not gio:
            kq.lop.append(l)
            continue
        ly_do = "Gemini chọn nhóm không có thật" if not l.ma_lop else f"nhóm {l.nhom} đã đầy" if l.con <= 0 \
            else f"trùng lịch với {de.mon[vuong[0].ma]['ten']} ({_viet(vuong[1])})" if vuong else f"rơi vào giờ bạn muốn tránh ({_viet(gio)})"
        doi = _thay_the(de, l, kq.lop)
        if doi:
            kq.lop.append(doi[0])
            kq.chinh.append(f"Đổi {ten} sang nhóm {doi[0].nhom}: {ly_do}.")
        else:
            kq.chinh.append(f"Bỏ {ten} ({de.mon[l.ma]['tc']} TC): {ly_do}, và không có nhóm khác phù hợp.")
    kq.chinh += dict.fromkeys(bo)
    thu_tu = {l.ma: i for i, l in enumerate(ds)}
    kq.lop.sort(key=lambda l: thu_tu[l.ma])
    return kq


# ============================================================== phần chữ
_RE_TONG = re.compile(r"tổng[^.\n]{0,60}?(\d{1,2}) ?(?:tc|tín)", re.I)


def don_chu(de, noi: str, lich: Lich) -> str:
    """Bỏ khỏi câu của Gemini những gì lưới lịch đã nói thay: dòng liệt kê lớp kèm giờ, và câu nêu tổng tín chỉ khác số máy cộng."""
    tc = sum(de.mon[l.ma]["tc"] for l in lich.lop)
    ten = [m["ten"].lower() for m in de.mon.values()]
    ra = []
    for dong in noi.split("\n"):
        liet_ke = re.match(r"\s*(?:- |\d+[.)] )", dong)
        if liet_ke and any(t in dong.lower() for t in ten):
            continue
        cau = [c for c in re.split(r"(?<=[.!?])\s+", dong)
               if not (re.search(r"tiết \d", c) and any(t in c.lower() for t in ten)) and not any(int(x) != tc for x in _RE_TONG.findall(c))]
        if cau or not dong.strip():
            ra.append(" ".join(cau))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(ra)).strip()


def viet(de, lich: Lich, tc_muon: Optional[int] = None) -> str:
    """Phần lịch trong câu trả lời. Mỗi dòng "- Môn (mã, nhóm n): thứ ..." là đúng dạng static/app.js đọc để vẽ lưới."""
    tc = sum(de.mon[l.ma]["tc"] for l in lich.lop)
    dong = [MO_DAU] + [f"- {de.mon[l.ma]['ten']} ({nhan_lop(l.ma, l.nhom, l.ma_lop).split(';')[0]}): {'; '.join(_viet(b) for b in sorted(l.buoi))}" for l in lich.lop]
    tong = f"Tổng: {tc} TC, {len(lich.lop)} môn."
    if tc_muon and abs(tc - tc_muon) >= 2:
        tong += f" {'Thấp' if tc < tc_muon else 'Cao'} hơn {abs(tc - tc_muon)} TC so với mức khoảng {tc_muon} TC bạn muốn."
    dong.append(tong)
    it = [f"{de.mon[l.ma]['ten']} (nhóm {l.nhom})" for l in lich.lop if l.con == 1]
    if it:
        dong.append("Chỉ còn 1 chỗ: " + ", ".join(it) + ".")
    if lich.chinh:
        dong += ["", "Mình đã chỉnh đề xuất của Gemini để lịch dùng được:"] + [f"- {x}" for x in lich.chinh]
    return "\n".join(dong)


def trung_that(de, ma_cau, lich: Optional[Lich]) -> bool:
    """Câu "Web trùng lịch với Học theo dự án" có đúng không: hai môn trong câu (hoặc môn trong câu với lịch đã chốt) trùng ở mọi nhóm còn chỗ."""
    mo = lambda ma: [l for l in _cac_lop(de, ma) if l.con > 0]
    ma_cau = [m for m in ma_cau if m in de.mon]
    for i, a in enumerate(ma_cau):
        for b in ma_cau[i + 1:]:
            if mo(a) and mo(b) and all(_trung(x.buoi, y.buoi) for x in mo(a) for y in mo(b)):
                return True
        if lich and mo(a) and a not in {l.ma for l in lich.lop} and all(any(_trung(x.buoi, y.buoi) for y in lich.lop) for x in mo(a)):
            return True
    return False


def bac_uu_tien(loai: Dict[str, str], chua_dat) -> Dict[str, int]:
    """Bậc ưu tiên của các môn khi sinh viên nhận lịch này, để lần sửa lịch sau giữ đúng thứ tự."""
    return {m: 1 if m in chua_dat else BAC.get(l, 5) for m, l in loai.items()}
