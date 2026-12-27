"""Rút thông tin (thực thể) từ câu tiếng Việt: tên/mã học phần, nhóm lớp, học kỳ, khóa, năm, hướng chuyên sâu.

Dùng luật + từ điển học phần (không cần mô hình học máy), nên chạy tức thì trên máy yếu:

    td = TuDien.tu_session(s)            # hoặc TuDien.tu_xlsx("data/BCSE_du_lieu.xlsx")
    tt = rut_thong_tin("mình đã qua xstk, đang học kỳ 3 khóa 2024 hướng AI", td)
    tt.mon[0].ma_hoc_phan  -> 'CSE3004'
    tt.hoc_ky, tt.khoa, tt.huong  -> 3, 2024, 'AI_DS'

Nguyên tắc: không đoán bừa. Cái gì mơ hồ (ví dụ "giải tích" có thể là Giải tích 1 hoặc 2) thì trả về
`do_chac="mo_ho"` kèm danh sách ứng viên để bot HỎI LẠI; cái gì ngoài phạm vi (học kỳ 12, khóa 2019, mã lạ)
thì ghi vào `canh_bao`.
"""
import csv
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Tuple

KHOA_HOP_LE = (2022, 2025)      # các khóa áp dụng khung 152 TC
HOC_KY_TOI_DA = 8


# ---------------------------------------------------------------- chuẩn hóa
def chuan_hoa(s: str) -> str:
    """Chữ thường, bỏ dấu tiếng Việt, ký tự lạ thành khoảng trắng: 'Mác – Lênin' -> 'mac lenin'."""
    s = unicodedata.normalize("NFC", str(s)).lower().replace("đ", "d")
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


# ---------------------------------------------------------------- kết quả
@dataclass
class MonNhac:
    ma_hoc_phan: Optional[str]         # None khi mơ hồ hoặc mã lạ
    doan: str                          # đoạn trong câu (đã chuẩn hóa) khớp với môn
    do_chac: str                       # chinh_xac | gan_dung | mo_ho
    nhom: Optional[str] = None         # "nhóm 2" ngay sau tên môn -> "2"
    ung_vien: List[str] = field(default_factory=list)   # có khi mơ hồ
    bd: int = -1                       # vị trí đoạn khớp trong câu đã chuẩn hóa (chuan_hoa(cau)[bd:kt])
    kt: int = -1


@dataclass
class ThongTin:
    mon: List[MonNhac] = field(default_factory=list)
    hoc_ky: Optional[int] = None
    khoa: Optional[int] = None
    nam: Optional[int] = None
    huong: Optional[str] = None                         # AI_DS | SE | IOT | IC | FINTECH
    huong_ds: List[str] = field(default_factory=list)   # khi câu nhắc nhiều hướng ("so sánh AI và SE")
    huong_bo: List[str] = field(default_factory=list)   # hướng người dùng nói KHÔNG theo nữa ("không theo AI nữa, đổi sang SE")
    nhom_roi: List[str] = field(default_factory=list)   # "nhóm 2" không đi kèm môn nào
    ma_la: List[str] = field(default_factory=list)      # mã giống mã học phần nhưng không có trong chương trình
    canh_bao: List[str] = field(default_factory=list)

    def trong(self) -> bool:
        return not (self.mon or self.hoc_ky or self.khoa or self.nam or self.huong or self.huong_bo or self.nhom_roi or self.ma_la)

    def ma_chac_chan(self) -> List[str]:
        """Danh sách mã học phần đã xác định rõ (bỏ trùng, giữ thứ tự)."""
        thay, ra = set(), []
        for m in self.mon:
            if m.ma_hoc_phan and m.do_chac != "mo_ho" and m.ma_hoc_phan not in thay:
                thay.add(m.ma_hoc_phan)
                ra.append(m.ma_hoc_phan)
        return ra

    def mo_ho(self) -> List[MonNhac]:
        return [m for m in self.mon if m.do_chac == "mo_ho"]

    def dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- từ điển học phần
# Tên gọi tắt / thông dụng (khóa đã chuẩn hóa) -> mã học phần. Một khóa có nhiều mã nghĩa là MƠ HỒ.
BIET_DANH: Dict[str, List[str]] = {
    "xstk": ["CSE3004"], "xac suat thong ke": ["CSE3004"], "xac suat": ["CSE3004"],
    "ctdl": ["CSE3034"], "ctdl gt": ["CSE3034"], "cau truc du lieu": ["CSE3034"], "dsa": ["CSE3034"],
    "csdl": ["CSE3012"], "co so du lieu": ["CSE3012"],
    "he dieu hanh": ["CSE3033"], "hdh": ["CSE3033"],
    "mang may tinh": ["CSE3030"], "mmt": ["CSE3030"],
    "oop": ["CSE3011"], "lap trinh huong doi tuong": ["CSE3011"],
    "lap trinh nang cao": ["CSE3010"], "nhap mon lap trinh": ["AET2014"], "nmlt": ["AET2014"],
    "cnpm": ["CSE3041"], "ttnt": ["CSE3050"], "gt1": ["VJU2002"], "gt2": ["CSE3001"], "gtich 1": ["VJU2002"], "gtich 2": ["CSE3001"],
    "trr": ["CSE3003"], "roi rac": ["CSE3003"], "ltnc": ["CSE3010"], "khdl": ["CSE3040"], "tkll": ["CSE3036"], "tkllso": ["CSE3036"],
    "dai so tuyen tinh": ["VJU2030"], "dai so": ["VJU2030"],
    "triet hoc": ["PHI1006"], "triet": ["PHI1006"], "triet mac lenin": ["PHI1006"],
    "kinh te chinh tri": ["PEC1008"], "kttt": ["PEC1008"],
    "chu nghia xa hoi khoa hoc": ["PHI1002"], "cnxhkh": ["PHI1002"],
    "lich su dang": ["HIS1001"], "tu tuong ho chi minh": ["POL1001"], "tthcm": ["POL1001"],
    "phap luat dai cuong": ["THL1057"], "nha nuoc va phap luat": ["THL1057"],
    "he thong may tinh": ["AET2015"], "phuong phap luan": ["VJU2001"], "nckh": ["VJU2001"],
    "khoa hoc toan cau": ["VJU2012"], "nhap mon cong nghe so": ["VNU1001"],
    "kinh te luong": ["INE1052"],
    "the chat": ["GDTC00"], "the duc": ["GDTC00"], "gdtc": ["GDTC00"], "giao duc the chat": ["GDTC00"],
    "quoc phong": ["GDQPAN00"], "gdqp": ["GDQPAN00"], "giao duc quoc phong": ["GDQPAN00"],
    "thuc tap": ["CSE4001"], "khoa luan": ["CSE4050"], "do an chuyen nganh": ["CSE3049"],
    "do an theo chuyen nganh": ["CSE3049"], "hoc theo du an": ["CSE3045"],
    "hdl": ["CSE3047"], "soc": ["CSE3048"],
    # mơ hồ: cùng một cách gọi nhưng nhiều học phần (bot sẽ hỏi lại). Lưu ý "vi mô" và "vĩ mô" khi bỏ dấu giống hệt nhau.
    "giai tich": ["VJU2002", "CSE3001"], "tieng anh": ["FLF1107", "FLF1108", "CSE3021"],
    "tieng nhat": ["VJU2031", "VJU2032", "CSE3022"], "vat ly": ["VJU2005", "VJU2006"],
    "thi nghiem": ["AET2021", "AET2022"], "tieng nhat so cap": ["VJU2031", "VJU2032"],
    "phat trien ung dung": ["CSE3052", "CSE3053", "CSE3056", "CSE3069"],
    "kinh te vi mo": ["JPS3034", "JPS3035"], "kinh te hoc": ["JPS3034", "JPS3035"],
}

# Cụm từ chứa tên môn nhưng KHÔNG phải môn: "ngành khoa học máy tính" chứa "học máy". Đánh dấu bỏ qua trước khi tìm môn.
BO_QUA = ["khoa hoc may tinh", "cong nghe thong tin"]

# Hướng chuyên sâu: alias (chuẩn hóa) -> mã hướng. NGAN = alias ngắn, dễ nhầm với từ thường ("ai" = ai đó, "se" = sẽ)
HUONG_ALIAS: Dict[str, str] = {
    "ai": "AI_DS", "ai ds": "AI_DS", "ai va ds": "AI_DS", "tri tue nhan tao": "AI_DS", "khoa hoc du lieu": "AI_DS",
    "data science": "AI_DS", "ds": "AI_DS", "tri tue nhan tao va khoa hoc du lieu": "AI_DS",
    "se": "SE", "ky thuat phan mem": "SE", "software engineering": "SE", "cong nghe phan mem": "SE",
    "iot": "IOT", "internet van vat": "IOT", "internet of things": "IOT",
    "ic": "IC", "vi mach": "IC", "thiet ke vi mach": "IC", "ic design": "IC",
    "fintech": "FINTECH", "cong nghe tai chinh": "FINTECH", "tai chinh": "FINTECH",
}
HUONG_NGAN = {"ai", "se", "ic", "ds"}                       # cần dấu hiệu "hướng/theo/chọn…" hoặc viết HOA
HUONG_RIENG = {"iot", "fintech", "vi mach", "internet van vat", "internet of things", "ic design",
               "ky thuat phan mem", "software engineering", "data science"}   # đứng một mình vẫn nhận


@dataclass
class TuDien:
    ten: Dict[str, str]                         # mã -> tên học phần
    khoa_tim: Dict[str, List[str]] = field(default_factory=dict)   # cách gọi (chuẩn hóa) -> các mã
    tien_to_ma: set = field(default_factory=set)

    @classmethod
    def tu_danh_sach(cls, cac_mon: List[Tuple[str, str]]) -> "TuDien":
        td = cls(ten={ma: ten for ma, ten in cac_mon})
        for ma, ten in cac_mon:
            td.tien_to_ma.add(re.match(r"[A-Za-z]+", ma).group(0).lower())
            td._them(chuan_hoa(ten), ma)
            td._them(chuan_hoa(re.sub(r"\(.*?\)", "", ten)), ma)          # bỏ phần trong ngoặc
        for ten_goi, ds in BIET_DANH.items():
            for ma in ds:
                if ma in td.ten:
                    td._them(ten_goi, ma)
        return td

    @classmethod
    def tu_session(cls, s) -> "TuDien":
        from sqlalchemy import select
        from backend.du_lieu.models import HocPhan
        return cls.tu_danh_sach([(x.ma_hoc_phan, x.ten_hoc_phan) for x in s.scalars(select(HocPhan))])

    @classmethod
    def tu_xlsx(cls, duong_dan: str = "data/BCSE_du_lieu.xlsx") -> "TuDien":
        import openpyxl
        wb = openpyxl.load_workbook(duong_dan, read_only=True)
        dong = list(wb["hoc_phan"].iter_rows(values_only=True))
        cot = {t: i for i, t in enumerate(dong[0])}
        return cls.tu_danh_sach([(str(r[cot["ma_hoc_phan"]]).strip(), str(r[cot["ten_hoc_phan"]]).strip())
                                 for r in dong[1:] if r[cot["ma_hoc_phan"]]])

    def _them(self, khoa: str, ma: str):
        if khoa:
            ds = self.khoa_tim.setdefault(khoa, [])
            if ma not in ds:
                ds.append(ma)


# ---------------------------------------------------------------- các mẫu nhận dạng
_MA = re.compile(r"(?<![a-z0-9])([a-z]{3}) ?(\d{4})(?![a-z0-9])")          # "cse3050" hoặc "cse 3050"
_MA_DACBIET = re.compile(r"(?<![a-z0-9])(gdtc00|gdqpan00)(?![a-z0-9])")
_KY = re.compile(r"(?<![a-z0-9])(?<!dang )(?:hoc ky|ky|ki|hk|semester)\s*(\d{1,2})(?![0-9a-z])(?! (?:tin|tc)(?![a-z]))")      # "đăng ký 6 tín" không phải kỳ 6
_NAM = re.compile(r"(?<![a-z0-9])nam (?:thu )?(\d)(?![0-9])")
_NAM_CHU = re.compile(r"(?<![a-z0-9])nam (nhat|hai|ba|tu|cuoi)(?![a-z0-9])")
_KHOA_CO_TU = re.compile(r"(?<![a-z0-9])(?:khoa|k|nien khoa|nhap hoc(?: nam)?|nam nhap hoc)\s*(20\d\d)(?![0-9a-z])")
_KHOA_K2 = re.compile(r"(?<![a-z0-9])k(2\d)(?![0-9a-z])")
_KHOA_TRAN = re.compile(r"(?<![a-z0-9])(20(?:1[5-9]|2\d))(?![0-9a-z])")
_NHOM = re.compile(r"^ ?nhom (\d{1,2})(?![0-9])")
_NHOM_SAU_MA = re.compile(r"^ (\d{1,2})(?= |$)(?! (?:tin|tc|mon|lop|cho|nhom|buoi|tiet)(?![a-z]))")       # "CSE3003 1": số đứng ngay sau mã là nhóm
_NHOM_RIENG = re.compile(r"(?<![a-z0-9])nhom (\d{1,2})(?![0-9])")
_NAM_CHU_GIA_TRI = {"nhat": 1, "hai": 2, "ba": 3, "tu": 4, "cuoi": 4}
_DAU_HIEU_HUONG = (r"(?:huong|chuyen sau|chuyen nganh|dinh huong|theo|chon|nganh|(?:doi|chuyen)(?: lai)? (?:sang|qua|thanh))"
                   r"(?: (?:chuyen sau|cua minh|cua em|la|theo|chon|ve|nhu|huong|dinh huong|nganh))* ")


# "không theo hướng AI nữa", "bỏ AI", "đổi từ AI sang SE": hướng đứng ngay sau là hướng BỎ, không phải hướng chọn
_BO_HUONG = re.compile(r"(?:^| )(?:khong|ko|k|chang|chan|bo|thoi)(?: (?:con|muon|thich|dinh|di|hoc|theo|chon|huong|nganh|dinh huong|chuyen sau|chuyen nganh|nua|lam))* $")
_TU_HUONG = re.compile(r"(?:^| )(?:doi|chuyen)(?: (?:huong|nganh|tu|chuyen sau|dinh))* $")
_SANG_HUONG = re.compile(r"^(?: nua)? (?:sang|qua|thanh) ")
_HOI_HUONG = re.compile(r"(?:^| )(?:vi sao|tai sao|co nen|nen|neu)(?: |$)")


_SO_SANH_HUONG = re.compile(r"(?<![a-z0-9])(?:voi|hay|hoac|so sanh|so voi|khac|giua|va)(?![a-z0-9])")


def _huong_bi_bo(chuoi: str, a: int, b: int) -> bool:
    truoc = chuoi[:a]
    if _HOI_HUONG.search(truoc):                         # "có nên bỏ AI không": đang hỏi, chưa quyết
        return False
    return bool(_BO_HUONG.search(truoc) or (_TU_HUONG.search(truoc) and _SANG_HUONG.match(chuoi[b:])))


def _tim_het(chuoi: str, khoa: str):
    """Các vị trí khoa xuất hiện như một cụm từ nguyên vẹn trong chuoi (chuoi đã đệm khoảng trắng hai đầu)."""
    mau = f" {khoa} "
    i = chuoi.find(mau)
    while i != -1:
        yield i + 1, i + 1 + len(khoa)
        i = chuoi.find(mau, i + 1)


def _huong_tu_alias(alias: str) -> str:
    return HUONG_ALIAS[alias]


def _rut_huong(chuan: str, hoa: set, da_dung: List[bool]) -> Tuple[List[str], List[str]]:
    """Tìm (các hướng được chọn/nhắc, các hướng bị bỏ); đánh dấu phần đã dùng vào da_dung để không bị nhận nhầm thành tên môn."""
    thay: List[Tuple[int, str]] = []
    bo: List[Tuple[int, str]] = []
    ds_alias = sorted(HUONG_ALIAS, key=len, reverse=True)
    chuoi = f" {chuan} "

    def ghi(ma, a, b):
        for i in range(a, b):
            da_dung[i - 1] = True            # da_dung đánh chỉ số theo chuan (không đệm)
        (bo if _huong_bi_bo(chuoi, a, b) else thay).append((a, ma))

    # 1) có dấu hiệu "hướng / theo / chọn ..." ngay trước
    for alias in ds_alias:
        for m in re.finditer(rf"(?<![a-z0-9]){_DAU_HIEU_HUONG}({re.escape(alias)})(?![a-z0-9])", chuoi):
            a, b = m.start(1), m.end(1)
            if not any(da_dung[i - 1] for i in range(a, b)):
                ghi(HUONG_ALIAS[alias], a, b)
    # 2) không có dấu hiệu: chỉ nhận alias riêng biệt, hoặc alias ngắn viết HOA trong câu gốc
    for alias in ds_alias:
        if alias in HUONG_NGAN and alias not in hoa:
            continue
        if alias not in HUONG_NGAN and alias not in HUONG_RIENG:
            continue                          # "tài chính", "công nghệ phần mềm"... dễ trùng tên môn: cần dấu hiệu ở bước 1
        for a, b in _tim_het(chuoi, alias):
            if not any(da_dung[i - 1] for i in range(a, b)):
                ghi(HUONG_ALIAS[alias], a, b)
    ra: List[str] = []
    for _, ma in sorted(thay):                # theo thứ tự xuất hiện trong câu, bỏ trùng
        if ma not in ra:
            ra.append(ma)
    return ra, [m for m in dict.fromkeys(ma for _, ma in sorted(bo)) if m not in ra]


# ---------------------------------------------------------------- rút tên/mã môn
def _rut_mon(chuan: str, td: TuDien, da_dung: List[bool], tt: ThongTin):
    chuoi = f" {chuan} "
    cho: List[Tuple[int, MonNhac]] = []
    for cum in BO_QUA:
        for a, b in _tim_het(chuoi, cum):
            for i in range(a, b):
                da_dung[i - 1] = True

    def trong(a, b):
        return not any(da_dung[i - 1] for i in range(a, b))

    def danh_dau(a, b):
        for i in range(a, b):
            da_dung[i - 1] = True

    def them_nhom(a, b, mn: MonNhac):
        m = _NHOM.match(chuoi[b:])
        if m:
            mn.nhom = m.group(1)
            danh_dau(b, b + m.end())

    # 1) mã học phần: CSE3050, "cse 3050", gdtc00; PES1xxx là lớp thể chất -> GDTC00
    for m in list(_MA.finditer(chuoi)) + list(_MA_DACBIET.finditer(chuoi)):
        a, b = m.start(1), m.end()
        if m.re is _MA_DACBIET:
            ma = m.group(1).upper()
        else:
            ma = (m.group(1) + m.group(2)).upper()
            if m.group(0).count(" ") and m.group(1) not in td.tien_to_ma:     # "khoa 2024" không phải mã
                continue
        if not trong(a, b):
            continue
        if ma in td.ten:
            mn = MonNhac(ma, ma.lower(), "chinh_xac")
        elif ma.startswith("PES") and "GDTC00" in td.ten:
            mn = MonNhac("GDTC00", ma.lower(), "gan_dung")
        else:
            tt.ma_la.append(ma)
            danh_dau(a, b)
            continue
        danh_dau(a, b)
        mn.bd, mn.kt = a - 1, b - 1
        them_nhom(a, b, mn)
        n = None if mn.nhom else _NHOM_SAU_MA.match(chuoi[b:].rstrip())
        if n:
            mn.nhom = n.group(1)
            danh_dau(b, b + n.end())
        cho.append((a, mn))

    # 2) tên môn: cụm dài nhất trước, không chồng lên nhau
    for khoa in sorted(td.khoa_tim, key=len, reverse=True):
        for a, b in _tim_het(chuoi, khoa):
            if not trong(a, b):
                continue
            ma = td.khoa_tim[khoa]
            tiep = chuoi[b:].strip().split(" ")[0] if chuoi[b:].strip() else ""
            if len(ma) == 1:
                # "đại số tuyến tính 1" khi chỉ có "... 2": chữ số theo sau khác -> chỉ gần đúng
                ten_chuan = chuan_hoa(td.ten[ma[0]])
                do_chac = "chinh_xac"
                if khoa != ten_chuan and tiep.isdigit() and len(tiep) == 1 and not ten_chuan.startswith(khoa + " " + tiep):
                    do_chac = "gan_dung"
                mn = MonNhac(ma[0], khoa, do_chac)
            else:
                mn = MonNhac(None, khoa, "mo_ho", ung_vien=list(ma))
            danh_dau(a, b)
            mn.bd, mn.kt = a - 1, b - 1
            them_nhom(a, b, mn)
            cho.append((a, mn))

    # 3) gõ sai chính tả: so khớp mờ trên các cụm từ chưa dùng (chỉ với tên đủ dài để khỏi nhận nhầm)
    tu = [(m.start() + 0, m.end()) for m in re.finditer(r"\S+", chuan)]
    khoa_dai = [k for k in td.khoa_tim if len(k) >= 10 and len(td.khoa_tim[k]) == 1]
    for k in sorted(khoa_dai, key=len, reverse=True):
        n = len(k.split())
        for i in range(len(tu) - n + 1):
            a, b = tu[i][0] + 1, tu[i + n - 1][1] + 1
            if not trong(a, b):
                continue
            cum = chuoi[a:b]
            if abs(len(cum) - len(k)) > 2 or cum[0] != k[0]:
                continue
            sm = SequenceMatcher(None, cum, k)
            if sm.quick_ratio() >= 0.9 and sm.ratio() >= 0.9:
                mn = MonNhac(td.khoa_tim[k][0], cum, "gan_dung")
                danh_dau(a, b)
                mn.bd, mn.kt = a - 1, b - 1
                them_nhom(a, b, mn)
                cho.append((a, mn))
    cho.sort(key=lambda x: x[0])
    tt.mon = [m for _, m in cho]


# ---------------------------------------------------------------- hàm chính
def rut_thong_tin(cau: str, td: TuDien) -> ThongTin:
    tt = ThongTin()
    chuan = chuan_hoa(cau)
    if not chuan:
        return tt
    hoa = {t.lower() for t in re.findall(r"(?<![A-Za-z])[A-Z]{2,}(?![A-Za-z])", str(cau))}
    da_dung = [False] * (len(chuan) + 2)          # chỉ số = vị trí trong chuoi đệm - 1

    # 0) "học mấy ngày", "học mấy tín": chữ "mấy" khi bỏ dấu giống "máy" của môn Học máy
    may_goc = re.findall(r"(?<!\w)m[aáàảãạấầẩẫậâ]y(?!\w)", unicodedata.normalize("NFC", str(cau)).lower())
    may_chuan = [m.start() for m in re.finditer(r"(?<![a-z0-9])may(?![a-z0-9])", chuan)]
    for i, a in enumerate(may_chuan):
        co_chu = may_goc[i] if len(may_goc) == len(may_chuan) else "may"
        if co_chu == "mấy" or (co_chu == "may" and re.match(r"may (?:ngay|buoi|tin|tc|mon|lop|tiet|nhom|gio|ky|nam)(?![a-z])", chuan[a:])):
            da_dung[a:a + 3] = [True] * 3

    # 1) hướng (trước, để "hướng công nghệ tài chính" không bị đọc thành môn Công nghệ tài chính)
    tt.huong_ds, tt.huong_bo = _rut_huong(chuan, hoa, da_dung)
    if re.search(r"(?<![a-z0-9])(?:ban|bot|may|ung dung|chatbot)(?: nay)? (?:dang )?(?:dung|la|co phai(?: la)?|xai|chay)(?: [a-z]+){0,2} ai(?![a-z0-9])", chuan):
        tt.huong_ds = []                         # "bạn dùng AI gì": hỏi về con bot, không phải khai hướng
    # nhắc nhiều hướng để hỏi hoặc so sánh thì chưa phải là đã chọn
    tt.huong = tt.huong_ds[0] if len(tt.huong_ds) == 1 or (tt.huong_ds and not _SO_SANH_HUONG.search(chuan)) else None
    # 2) môn học
    _rut_mon(chuan, td, da_dung, tt)

    # 3) học kỳ
    m = _KY.search(chuan)
    if m:
        tt.hoc_ky = int(m.group(1))
        if not 1 <= tt.hoc_ky <= HOC_KY_TOI_DA:
            tt.canh_bao.append(f"hoc_ky={tt.hoc_ky} ngoài khoảng 1–{HOC_KY_TOI_DA}")
    # 4) khóa
    m = _KHOA_CO_TU.search(chuan) or _KHOA_K2.search(chuan) or _KHOA_TRAN.search(chuan)
    if m:
        v = int(m.group(1))
        tt.khoa = 2000 + v if v < 100 else v
        if not KHOA_HOP_LE[0] <= tt.khoa <= KHOA_HOP_LE[1]:
            tt.canh_bao.append(f"khoa={tt.khoa} ngoài phạm vi {KHOA_HOP_LE[0]}–{KHOA_HOP_LE[1]}")
    # 5) năm học (năm 1..4)
    m = _NAM.search(chuan)
    if m:
        tt.nam = int(m.group(1))
    else:
        m = _NAM_CHU.search(chuan)
        if m:
            tt.nam = _NAM_CHU_GIA_TRI[m.group(1)]
    if tt.nam is not None and not 1 <= tt.nam <= 4:
        tt.canh_bao.append(f"nam={tt.nam} ngoài khoảng 1–4")
        tt.nam = None
    # 6) nhóm lớp không gắn với môn nào
    gan = {m.nhom for m in tt.mon if m.nhom}
    tt.nhom_roi = [n for n in dict.fromkeys(_NHOM_RIENG.findall(chuan)) if n not in gan]
    if len(tt.mon) == 1 and not tt.mon[0].nhom and len(tt.nhom_roi) == 1:        # "nhóm 2 của Giải tích 1"
        tt.mon[0].nhom, tt.nhom_roi = tt.nhom_roi[0], []
    # 7) "học hết năm 2 rồi" là sắp vào kỳ 5; "tân sinh viên" là kỳ 1
    m = re.search(r"(?<![a-z0-9])(?:het|xong) nam (?:thu )?([1-3]|nhat|hai|ba)(?![a-z0-9])", chuan)
    if m and not tt.hoc_ky:
        n = int(m.group(1)) if m.group(1).isdigit() else _NAM_CHU_GIA_TRI[m.group(1)]
        tt.nam, tt.hoc_ky = None, 2 * n + 1
    elif not tt.hoc_ky and not tt.nam and re.search(r"(?<![a-z0-9])tan sinh vien(?![a-z0-9])", chuan):
        tt.hoc_ky = 1
    if tt.ma_la:
        tt.canh_bao.append("mã không có trong chương trình: " + ", ".join(tt.ma_la))
    return tt


# ---------------------------------------------------------------- mã học phần khác tên gọi
def doc_ma_khac(duong=None) -> Dict[str, dict]:
    """ma_tuong_duong.csv: mã cũ hoặc mã in khác -> mã trong khung hiện nay. Thiếu file thì bot vẫn chạy, chỉ không nhận ra các mã đó."""
    duong = Path(duong) if duong else Path(__file__).resolve().parents[2] / "data" / "ma_tuong_duong.csv"
    try:
        with open(duong, encoding="utf-8-sig", newline="") as f:
            return {d["ma_khac"].strip().upper(): {"ma": d["ma_hien_hanh"].strip().upper(), "ten": d["ten_mon"].strip(),
                                                   "chac": d["do_chac_chan"].strip() == "cao", "ghi_chu": (d.get("ghi_chu") or "").strip()}
                    for d in csv.DictReader(f) if d.get("ma_khac")}
    except (OSError, KeyError, AttributeError, csv.Error, UnicodeDecodeError):
        return {}
