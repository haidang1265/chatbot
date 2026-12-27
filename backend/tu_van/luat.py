"""Ràng buộc cứng khi chọn lớp: trùng lịch (RB-01) và lớp đầy (RB-02), kèm cảnh báo.

Mỗi kiểm tra trả về một hoặc nhiều `KetQua`. Mỗi `KetQua` là một bản ghi giải thích (XAI) đầy đủ:
loại ràng buộc, mã quy tắc, kết quả, bằng chứng, nguồn quy tắc, mức độ chắc chắn.
Câu trả lời tiếng Việt cho sinh viên được sinh từ các bản ghi này trong `giai_thich.py`.
"""
from dataclasses import dataclass, field
from itertools import combinations
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.du_lieu.lich_hoc import Buoi
from backend.du_lieu.models import HocPhan, LopHocPhan, MonKhongCoLop

NGUON_LICH = "Lịch học trong dữ liệu lớp mở kỳ này: hai lớp không được học cùng khung giờ"
NGUON_SI_SO = "Sĩ số trong dữ liệu lớp mở kỳ này: lớp đã đủ sĩ số tối đa thì không đăng ký thêm được"

# Các quy tắc: mã -> (loại ràng buộc, mô tả ngắn)
QUY_TAC = {
    "RB-01": ("trung_lich", "Hai lớp không được trùng lịch học"),
    "RB-02": ("lop_day", "Lớp phải còn chỗ trống"),
    "CB-01": ("lop_day", "Lớp chỉ còn 1 chỗ"),
    "CB-02": ("du_lieu", "Số liệu sĩ số có thể chưa chính xác"),
    "CB-03": ("khuyen_nghi", "Chọn hai lớp của cùng một môn"),
    "DL-01": ("du_lieu", "Không tìm thấy lớp trong dữ liệu"),
}

VI_PHAM, CANH_BAO, DAT = "vi_pham", "canh_bao", "dat"
CHAC_CHAN, CAN_KIEM_TRA = "chac_chan", "can_kiem_tra"


@dataclass
class KetQua:
    loai_rang_buoc: str
    ma_quy_tac: str
    ket_qua: str                      # vi_pham | canh_bao | dat
    bang_chung: Dict
    nguon_quy_tac: str
    muc_do_chac_chan: str = CHAC_CHAN  # chac_chan | can_kiem_tra

    def day_du(self) -> bool:
        """Đủ 6 trường, không trường nào rỗng (dùng để đo mục tiêu 100% có giải thích)."""
        return all([self.loai_rang_buoc, self.ma_quy_tac, self.ket_qua, self.bang_chung,
                    self.nguon_quy_tac, self.muc_do_chac_chan])


def _thong_tin_lop(s: Session, lop: LopHocPhan) -> Dict:
    hp = s.get(HocPhan, lop.ma_hoc_phan)
    return {"ma_lop": lop.ma_lop, "ma_hoc_phan": lop.ma_hoc_phan, "ten_mon": hp.ten_hoc_phan if hp else lop.ma_hoc_phan,
            "nhom": lop.nhom}


def _buoi(lop: LopHocPhan) -> List[Buoi]:
    return [Buoi(b.thu, b.tiet_bd, b.tiet_kt, b.phong or "", bool(b.online)) for b in lop.buoi]


def buoi_trung_nhau(a: LopHocPhan, b: LopHocPhan) -> List[Dict]:
    """Các cặp buổi học trùng nhau giữa hai lớp (cùng thứ, tiết giao nhau)."""
    ds = []
    for x in _buoi(a):
        for y in _buoi(b):
            if x.trung(y):
                ds.append({"thu": x.thu, "tiet_a": [x.tiet_bd, x.tiet_kt], "tiet_b": [y.tiet_bd, y.tiet_kt],
                           "tiet_giao": [max(x.tiet_bd, y.tiet_bd), min(x.tiet_kt, y.tiet_kt)]})
    return ds


def kiem_tra_lua_chon(s: Session, ds_ma_lop: List[str]) -> List[KetQua]:
    """Kiểm tra một nhóm lớp sinh viên định đăng ký. Trả về danh sách bản ghi giải thích."""
    ket_qua: List[KetQua] = []
    lop_ds: List[LopHocPhan] = []
    for ma in dict.fromkeys(ds_ma_lop):                     # bỏ lặp, giữ thứ tự
        lop = s.get(LopHocPhan, ma)
        if lop is None:
            ket_qua.append(KetQua("du_lieu", "DL-01", VI_PHAM, {"ma_lop": ma},
                                  "Danh sách lớp mở kỳ này trong dữ liệu", CHAC_CHAN))
        else:
            lop_ds.append(lop)

    # RB-01: trùng lịch theo từng cặp lớp
    so_cap = len(lop_ds) * (len(lop_ds) - 1) // 2
    co_trung = False
    for a, b in combinations(lop_ds, 2):
        buoi = buoi_trung_nhau(a, b)
        if buoi:
            co_trung = True
            ket_qua.append(KetQua("trung_lich", "RB-01", VI_PHAM,
                                  {"lop_a": _thong_tin_lop(s, a), "lop_b": _thong_tin_lop(s, b), "buoi_trung": buoi},
                                  NGUON_LICH))
    if not co_trung:
        ket_qua.append(KetQua("trung_lich", "RB-01", DAT,
                              {"so_lop": len(lop_ds), "so_cap_da_kiem_tra": so_cap}, NGUON_LICH))

    # RB-02 / CB-01 / CB-02: sĩ số từng lớp
    co_day = False
    for lop in lop_ds:
        con = lop.si_so_toi_da - lop.da_dang_ky
        ct = {"lop": _thong_tin_lop(s, lop), "si_so_toi_da": lop.si_so_toi_da, "da_dang_ky": lop.da_dang_ky,
              "con_trong": max(con, 0)}
        if con <= 0:
            co_day = True
            ket_qua.append(KetQua("lop_day", "RB-02", VI_PHAM, ct, NGUON_SI_SO))
        elif con == 1:
            ket_qua.append(KetQua("lop_day", "CB-01", CANH_BAO, ct, NGUON_SI_SO))
        if lop.da_dang_ky_goc is not None and lop.da_dang_ky_goc >= lop.si_so_toi_da:
            ket_qua.append(KetQua("du_lieu", "CB-02", CANH_BAO, dict(ct, da_dang_ky_goc=lop.da_dang_ky_goc),
                                  "Đối chiếu số liệu sĩ số gốc với số liệu đã chỉnh", CAN_KIEM_TRA))
    if not co_day:
        ket_qua.append(KetQua("lop_day", "RB-02", DAT, {"so_lop": len(lop_ds)}, NGUON_SI_SO))

    # CB-03: hai lớp cùng một môn (trừ giáo dục thể chất, nơi mỗi lớp là một môn thể thao khác nhau)
    theo_mon: Dict[str, List[LopHocPhan]] = {}
    for lop in lop_ds:
        if lop.ma_hoc_phan != "GDTC00":
            theo_mon.setdefault(lop.ma_hoc_phan, []).append(lop)
    for ma_mon, ds in theo_mon.items():
        if len(ds) > 1:
            ket_qua.append(KetQua("khuyen_nghi", "CB-03", CANH_BAO,
                                  {"ma_hoc_phan": ma_mon, "cac_lop": [_thong_tin_lop(s, x) for x in ds]},
                                  "Mỗi môn chỉ cần học một lớp"))
    return ket_qua


def hop_le(ket_qua: List[KetQua]) -> bool:
    """Lựa chọn hợp lệ khi không có kết quả vi phạm ràng buộc cứng."""
    return not any(k.ket_qua == VI_PHAM for k in ket_qua)


def lop_cua_mon(s: Session, ma_hoc_phan: str) -> Dict:
    """Tra một môn: có lớp thì trả danh sách lớp, không có lớp thì trả câu thông báo."""
    lop = list(s.scalars(select(LopHocPhan).where(LopHocPhan.ma_hoc_phan == ma_hoc_phan).order_by(LopHocPhan.ma_lop)))
    if lop:
        return {"co_lop": True, "lop": lop, "thong_bao": None}
    tb = s.get(MonKhongCoLop, ma_hoc_phan)
    return {"co_lop": False, "lop": [], "thong_bao": tb.thong_bao if tb else None}


def goi_y_lop_thay_the(s: Session, ma_lop_can_doi: str, cac_lop_con_lai: List[str]) -> List[LopHocPhan]:
    """Các lớp khác của cùng môn, còn chỗ và không trùng lịch với những lớp sinh viên giữ lại."""
    lop = s.get(LopHocPhan, ma_lop_can_doi)
    if lop is None:
        return []
    giu = [x for x in (s.get(LopHocPhan, m) for m in cac_lop_con_lai) if x is not None]
    ung_vien = s.scalars(select(LopHocPhan).where(LopHocPhan.ma_hoc_phan == lop.ma_hoc_phan,
                                                  LopHocPhan.ma_lop != lop.ma_lop))
    ket = []
    for c in ung_vien:
        if c.si_so_toi_da - c.da_dang_ky >= 1 and not any(buoi_trung_nhau(c, g) for g in giu):
            ket.append(c)
    return ket
