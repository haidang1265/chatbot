"""Tư vấn theo lộ trình (lời khuyên mềm) và xếp thời khóa biểu không trùng lịch.

Nguyên tắc: trường không có học phần tiên quyết bắt buộc và không giới hạn số tín chỉ, nên mọi thứ ở đây là
KHUYẾN NGHỊ. Chỉ trùng lịch và lớp đầy (xem luat.py) mới là ràng buộc cứng.
Thứ tự ưu tiên: học lại môn bắt buộc chưa đạt > học bù môn bắt buộc kỳ trước chưa học > môn bắt buộc của kỳ này
> môn điều kiện > môn tự chọn.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.hieu_cau.gio_hoc import cham, viet_gio
from backend.tu_van.luat import KetQua, buoi_trung_nhau, kiem_tra_lua_chon, lop_cua_mon
from backend.du_lieu.models import (HocPhan, HocPhanHuong, LopHocPhan, QuyTacTuChon, SinhVienMau, SinhVienMon, TienQuyetKhuyenNghi)

NGUON_LO_TRINH = "Khung chương trình 152 TC (PDF): học kỳ khuyến nghị theo sơ đồ"
NGUON_TU_CHON = "Khung chương trình 152 TC (PDF): số tín chỉ tự chọn cần đạt theo từng khối"
NGUON_DIEU_KIEN = "Khung chương trình 152 TC (PDF): điều kiện tốt nghiệp ngoài 152 TC"

GIOI_HAN_BUOC_DO = 60_000        # xếp lịch: số bước dò tối đa; ca thường chỉ cần vài trăm bước
MAX_TU_CHON_M5_MOI_KY = 12      # TC tự chọn M5 gợi ý tối đa mỗi kỳ (sơ đồ gợi ý chọn khoảng 1–4 môn)


@dataclass
class LoiKhuyen:
    loai: str                    # hoc_lai | hoc_bu | theo_lo_trinh | tu_chon | dieu_kien
    ma_quy_tac: str              # KN-01..KN-05
    muc_uu_tien: int             # nhỏ = ưu tiên hơn
    ma_hoc_phan: str
    ten_hoc_phan: str
    tin_chi: int
    bang_chung: Dict
    nguon_quy_tac: str
    muc_do_chac_chan: str = "chac_chan"
    lop_con_cho: List[str] = field(default_factory=list)   # mã lớp còn chỗ kỳ này
    thong_bao: Optional[str] = None                        # khi môn không có lớp kỳ này

    def day_du(self) -> bool:
        return all([self.loai, self.ma_quy_tac, self.ma_hoc_phan, self.bang_chung, self.nguon_quy_tac,
                    self.muc_do_chac_chan])


@dataclass
class ThoiKhoaBieu:
    lop_da_xep: List[str]
    mon_khong_xep: List[Dict]            # {ma_hoc_phan, ly_do, chi_tiet}
    kiem_tra: List[KetQua]


@dataclass
class KetQuaTuVan:
    ma_sv: str
    hoc_ky: int
    loi_khuyen: List[LoiKhuyen]
    tkb: ThoiKhoaBieu
    tong_tc_xep_duoc: int
    tc_lo_trinh_chuan: int
    ghi_chu_huong: Optional[str] = None          # nói rõ hướng chuyên sâu ảnh hưởng thế nào tới danh sách tự chọn


# ---------------------------------------------------------------- tiện ích
def _lop_con_cho(s: Session, ma_hp: str) -> List[LopHocPhan]:
    return [l for l in lop_cua_mon(s, ma_hp)["lop"] if l.si_so_toi_da - l.da_dang_ky >= 1]


def _thong_bao_khong_lop(s: Session, ma_hp: str) -> Optional[str]:
    r = lop_cua_mon(s, ma_hp)
    return None if r["co_lop"] else (r["thong_bao"] or "Kỳ này chưa có lớp mở cho học phần này.")


def _tao(s: Session, hp: HocPhan, loai, quy_tac, uu_tien, bang_chung, nguon, tien_quyet, chac="chac_chan") -> LoiKhuyen:
    lop = _lop_con_cho(s, hp.ma_hoc_phan)
    bang_chung = dict(bang_chung, khuyen_nghi_hoc_truoc=tien_quyet)
    return LoiKhuyen(loai, quy_tac, uu_tien, hp.ma_hoc_phan, hp.ten_hoc_phan, hp.so_tin_chi, bang_chung, nguon, chac,
                     [l.ma_lop for l in lop], None if lop else _thong_bao_khong_lop(s, hp.ma_hoc_phan))


# ---------------------------------------------------------------- lời khuyên theo lộ trình
def loi_khuyen(s: Session, ma_sv: str) -> List[LoiKhuyen]:
    sv = s.get(SinhVienMau, ma_sv)
    if sv is None:
        raise ValueError(f"Không có sinh viên {ma_sv}")
    hk = sv.hoc_ky_hien_tai
    trang_thai = {m.ma_hoc_phan: m.trang_thai for m in s.scalars(select(SinhVienMon).where(SinhVienMon.ma_sv == ma_sv))}
    hp_ds = list(s.scalars(select(HocPhan).order_by(HocPhan.ma_hoc_phan)))
    dat = {m for m, t in trang_thai.items() if t == "dat"}
    tien_quyet: Dict[str, List[str]] = {}
    for tq in s.scalars(select(TienQuyetKhuyenNghi)):
        tien_quyet.setdefault(tq.ma_hoc_phan, []).append(tq.ma_tien_quyet)
    huong_cua: Dict[str, set] = {}
    for h in s.scalars(select(HocPhanHuong)):
        huong_cua.setdefault(h.ma_hoc_phan, set()).add(h.huong)

    def chua_hoc_truoc(ma):
        return [m for m in tien_quyet.get(ma, []) if m not in dat]

    kq: List[LoiKhuyen] = []
    for hp in hp_ds:
        ma = hp.ma_hoc_phan
        if ma in dat:
            continue
        tt = trang_thai.get(ma)
        if hp.loai_mon == "bat_buoc":
            if tt == "chua_dat":
                kq.append(_tao(s, hp, "hoc_lai", "KN-01", 1,
                               {"trang_thai": "chua_dat", "hoc_ky_khuyen_nghi": hp.hoc_ky_khuyen_nghi,
                                "hoc_ky_hien_tai": hk}, NGUON_LO_TRINH, chua_hoc_truoc(ma)))
            elif hp.hoc_ky_khuyen_nghi is not None and hp.hoc_ky_khuyen_nghi < hk:
                kq.append(_tao(s, hp, "hoc_bu", "KN-02", 2,
                               {"trang_thai": "chua_hoc", "hoc_ky_khuyen_nghi": hp.hoc_ky_khuyen_nghi,
                                "hoc_ky_hien_tai": hk}, NGUON_LO_TRINH, chua_hoc_truoc(ma)))
            elif hp.hoc_ky_khuyen_nghi == hk:
                kq.append(_tao(s, hp, "theo_lo_trinh", "KN-03", 3,
                               {"hoc_ky_khuyen_nghi": hk, "hoc_ky_hien_tai": hk}, NGUON_LO_TRINH, chua_hoc_truoc(ma)))
        elif hp.loai_mon == "dieu_kien":
            if hp.hoc_ky_tu is not None and hp.hoc_ky_tu <= hk:
                muon = hp.hoc_ky_den is not None and hp.hoc_ky_den < hk
                kq.append(_tao(s, hp, "dieu_kien", "KN-05", 4,
                               {"trang_thai": trang_thai.get(ma, "chua_hoc"), "khung_hoc_ky": [hp.hoc_ky_tu, hp.hoc_ky_den],
                                "da_qua_khung": muon, "hoc_ky_hien_tai": hk}, NGUON_DIEU_KIEN, []))

    # môn tự chọn: tính theo tổng tín chỉ còn thiếu của từng khối
    can_dat = {q.khoi_m: q.tc_can_dat for q in s.scalars(select(QuyTacTuChon))}
    for khoi in ("M2", "M3", "M5"):
        da_co = sum(h.so_tin_chi for h in hp_ds if h.khoi_m == khoi and h.loai_mon == "tu_chon" and h.ma_hoc_phan in dat)
        thieu = max(0, can_dat.get(khoi, 0) - da_co)
        if thieu == 0:
            continue
        ung_vien = [h for h in hp_ds if h.khoi_m == khoi and h.loai_mon == "tu_chon" and h.ma_hoc_phan not in dat
                    and h.hoc_ky_tu is not None and h.hoc_ky_tu <= hk]
        loc_huong = False
        if khoi == "M5" and sv.huong:
            hop_huong = [h for h in ung_vien if not huong_cua.get(h.ma_hoc_phan) or sv.huong in huong_cua[h.ma_hoc_phan]]
            if hop_huong:
                loc_huong = len(hop_huong) < len(ung_vien)
                ung_vien = hop_huong                         # chỉ gợi ý môn của hướng bạn theo (hoặc môn chưa gắn hướng)
        if not ung_vien:
            continue

        def khoa_xep(h):
            co_lop = bool(_lop_con_cho(s, h.ma_hoc_phan))
            trong_ky = h.hoc_ky_tu <= hk <= (h.hoc_ky_den or h.hoc_ky_tu)
            dung_huong = bool(sv.huong and sv.huong in huong_cua.get(h.ma_hoc_phan, set()))
            return (not co_lop, not trong_ky, not dung_huong, not h.la_cot_loi, h.ma_hoc_phan)

        muc_tieu = min(thieu, MAX_TU_CHON_M5_MOI_KY) if khoi == "M5" else thieu
        tong = 0
        for h in sorted(ung_vien, key=khoa_xep):
            if tong >= muc_tieu:
                break
            tong += h.so_tin_chi
            kq.append(_tao(s, h, "tu_chon", "KN-04", 5,
                           {"khoi": khoi, "tc_can_dat": can_dat[khoi], "tc_da_co": da_co, "tc_con_thieu": thieu,
                            "huong_sinh_vien": sv.huong, "huong_mon": sorted(huong_cua.get(h.ma_hoc_phan, [])),
                            "mon_cot_loi": bool(h.la_cot_loi), "loc_theo_huong": loc_huong,
                            "khung_hoc_ky": [h.hoc_ky_tu, h.hoc_ky_den], "hoc_ky_hien_tai": hk},
                           NGUON_TU_CHON, chua_hoc_truoc(h.ma_hoc_phan), "can_kiem_tra" if khoi == "M2" else "chac_chan"))
    kq.sort(key=lambda x: (x.muc_uu_tien, x.ma_hoc_phan))
    return kq


def ghi_chu_huong(s: Session, ma_sv: str) -> Optional[str]:
    """Một hướng có thể chưa có môn M5 nào ở kỳ này (IOT, IC chỉ có môn từ kỳ 7), khi đó danh sách M5 là gợi ý chung.
    Phải nói ra, nếu không người dùng tưởng bot bỏ qua hướng họ vừa khai. Trả None khi chưa khai hướng hoặc không còn gì để nói."""
    sv = s.get(SinhVienMau, ma_sv)
    if not sv.huong:
        return None
    dat = set(s.scalars(select(SinhVienMon.ma_hoc_phan).where(SinhVienMon.ma_sv == ma_sv, SinhVienMon.trang_thai == "dat")))
    m5 = list(s.scalars(select(HocPhan).join(HocPhanHuong, HocPhanHuong.ma_hoc_phan == HocPhan.ma_hoc_phan).where(
        HocPhanHuong.huong == sv.huong, HocPhan.khoi_m == "M5").order_by(HocPhan.hoc_ky_tu, HocPhan.ma_hoc_phan)))
    can = s.scalar(select(QuyTacTuChon.tc_can_dat).where(QuyTacTuChon.khoi_m == "M5")) or 0
    tc_da_dat = sum(h.so_tin_chi for h in s.scalars(select(HocPhan).where(HocPhan.khoi_m == "M5", HocPhan.loai_mon == "tu_chon"))
                    if h.ma_hoc_phan in dat)
    con = [h for h in m5 if h.ma_hoc_phan not in dat]
    if not con or tc_da_dat >= can:
        return None
    hk, cau = sv.hoc_ky_hien_tai, []
    som = min(h.hoc_ky_tu for h in con)
    if som > hk:
        dau = [h for h in con if h.hoc_ky_tu == som]
        co_m5 = any(h.hoc_ky_tu and h.hoc_ky_tu <= hk and h.ma_hoc_phan not in dat for h in
                    s.scalars(select(HocPhan).where(HocPhan.khoi_m == "M5", HocPhan.loai_mon == "tu_chon")))
        cau.append(("các môn M5 ở trên là gợi ý chung, vì " if co_m5 else "") + f"khung chương trình xếp môn M5 của hướng này từ học kỳ {som}: "
                   + ", ".join(f"{h.ten_hoc_phan} ({h.so_tin_chi} TC)" for h in dau) + ".")
        co_lop = [h.ten_hoc_phan for h in dau if _lop_con_cho(s, h.ma_hoc_phan)]
        if co_lop and som - hk <= 2:
            cau.append(f"Kỳ này {' và '.join(co_lop)} đang có lớp còn chỗ, nếu bạn muốn học sớm.")
    tong = sum(h.so_tin_chi for h in m5)
    if tong < can:
        cau.append(f"{'H' if cau else 'h'}ướng {sv.huong} chỉ có {tong} TC trong khối M5 (cần {can} TC), nên bạn vẫn phải chọn thêm môn của hướng khác.")
    return f"Lưu ý về hướng {sv.huong}: " + " ".join(cau) if cau else None


# ---------------------------------------------------------------- xếp thời khóa biểu
def xep_thoi_khoa_bieu(s: Session, ds_mon: List[str], uu_tien: Optional[Dict[str, int]] = None, tranh=(),
                        co_dinh: Optional[Dict[str, str]] = None, bo_lop=()) -> ThoiKhoaBieu:
    """Chọn mỗi môn một lớp còn chỗ sao cho không trùng lịch và xếp được NHIỀU môn nhất.
    ds_mon được sắp theo mức ưu tiên giảm dần: khi có nhiều cách xếp ngang nhau, ưu tiên môn đứng trước.
    uu_tien (tùy chọn): {mã môn: bậc 1..5} (1 = học lại ... 5 = tự chọn). Có thì mỗi bậc nặng gấp 20 lần bậc dưới, nên một môn
    bắt buộc không bao giờ bị hy sinh để nhường chỗ cho môn tự chọn.
    tranh (tùy chọn): các khoảng (thứ, tiết đầu, tiết cuối) sinh viên không muốn học; lớp chạm vào đó bị bỏ qua. Đây là mong muốn
    của sinh viên nên môn vì thế không xếp được sẽ mang lý do riêng "tranh_gio", không lẫn với trùng lịch hay hết chỗ.
    co_dinh (tùy chọn): {mã môn: nhóm} sinh viên đã tự chọn nhóm; chỉ xét đúng nhóm đó. bo_lop: các mã lớp không dùng lại (tìm phương án khác).
    Khi danh sách quá dài (nợ vài chục môn), việc dò dừng ở GIOI_HAN_BUOC_DO và trả phương án tốt nhất đã tìm được: vẫn không
    trùng lịch, chỉ có thể chưa phải phương án nhiều môn nhất.
    """
    con_cho = {m: _lop_con_cho(s, m) for m in ds_mon}
    co_dinh = co_dinh or {}
    ung_vien = {m: [l for l in ls if not cham(l, tranh) and l.ma_lop not in bo_lop and (m not in co_dinh or l.nhom == co_dinh[m])]
                for m, ls in con_cho.items()}
    co_lop = [m for m in ds_mon if ung_vien[m]]
    n = len(co_lop)
    # Mỗi lớp thành một "mặt nạ bit" các (thứ, tiết) nó chiếm; hai lớp trùng khi hai mặt nạ giao nhau.
    # Lớp có lịch giống hệt nhau chỉ giữ một đại diện cho đỡ phải thử.
    chon_lop = []
    for m in co_lop:
        thay = {}
        for l in ung_vien[m]:
            mat_na = 0
            for b in l.buoi:
                for tiet in range(b.tiet_bd, b.tiet_kt + 1):
                    mat_na |= 1 << (b.thu * 32 + tiet)
            thay.setdefault(mat_na, l)
        chon_lop.append(list(thay.items()))
    if uu_tien:
        trong = [1000 * 20 ** (5 - uu_tien.get(m, 5)) + (n - i) for i, m in enumerate(co_lop)]
    else:
        trong = [1000 + (n - i) for i in range(n)]  # xếp được nhiều môn hơn là quan trọng nhất, rồi đến ưu tiên
    tot_nhat = [-1, []]
    buoc = [0]

    def dfs(i, bi_chiem, chon, diem):
        buoc[0] += 1
        if buoc[0] > GIOI_HAN_BUOC_DO:
            return
        if i == n:
            if diem > tot_nhat[0]:
                tot_nhat[0], tot_nhat[1] = diem, list(chon)
            return
        can_tren = diem + sum(trong[j] for j in range(i, n) if any(not (mn & bi_chiem) for mn, _ in chon_lop[j]))
        if can_tren <= tot_nhat[0]:
            return                                          # không thể tốt hơn phương án đang có
        for mn, l in chon_lop[i]:
            if not (mn & bi_chiem):
                chon.append((co_lop[i], l))
                dfs(i + 1, bi_chiem | mn, chon, diem + trong[i])
                chon.pop()
        dfs(i + 1, bi_chiem, chon, diem)                    # bỏ qua môn này

    dfs(0, 0, [], 0)
    da_xep = {m: l for m, l in tot_nhat[1]}
    khong_xep = []
    for m in ds_mon:
        if m in da_xep:
            continue
        if con_cho[m] and not ung_vien[m] and (m in co_dinh or bo_lop):
            khong_xep.append({"ma_hoc_phan": m, "ly_do": "nhom_da_chon", "chi_tiet": f"Nhóm {co_dinh.get(m, '')} bạn chọn không còn chỗ hoặc rơi vào giờ bạn muốn tránh."})
        elif con_cho[m] and not ung_vien[m]:
            khong_xep.append({"ma_hoc_phan": m, "ly_do": "tranh_gio",
                              "chi_tiet": f"Mọi lớp còn chỗ của môn này đều rơi vào giờ bạn muốn tránh ({viet_gio(tranh)})."})
        elif not ung_vien[m]:
            tb = _thong_bao_khong_lop(s, m)
            tat_ca = lop_cua_mon(s, m)["lop"]
            khong_xep.append({"ma_hoc_phan": m, "ly_do": "khong_co_lop" if not tat_ca else "het_cho",
                              "chi_tiet": tb or "Mọi lớp của môn này đều đã đầy."})
        else:
            vuong = sorted({(x.ma_hoc_phan) for l in ung_vien[m] for x in da_xep.values() if buoi_trung_nhau(l, x)})
            khong_xep.append({"ma_hoc_phan": m, "ly_do": "trung_lich",
                              "chi_tiet": (f"Nhóm {co_dinh[m]} bạn chọn" if m in co_dinh else "Mọi lớp còn chỗ" if len(ung_vien[m]) == len(con_cho[m]) else "Các lớp ngoài giờ bạn muốn tránh")
                              + f" của môn này {'' if m in co_dinh else 'đều '}trùng lịch với: {', '.join(vuong)}."})
    lop_ma = [l.ma_lop for l in da_xep.values()]
    return ThoiKhoaBieu(lop_ma, khong_xep, kiem_tra_lua_chon(s, lop_ma))


# ---------------------------------------------------------------- gộp: tư vấn cho một sinh viên
def tu_van(s: Session, ma_sv: str) -> KetQuaTuVan:
    sv = s.get(SinhVienMau, ma_sv)
    ds = loi_khuyen(s, ma_sv)
    tkb = xep_thoi_khoa_bieu(s, [x.ma_hoc_phan for x in ds], {x.ma_hoc_phan: x.muc_uu_tien for x in ds})
    tc = sum(x.tin_chi for x in ds if x.lop_con_cho and any(l in tkb.lop_da_xep for l in x.lop_con_cho))
    chuan = sum(h.so_tin_chi for h in s.scalars(select(HocPhan).where(
        HocPhan.loai_mon == "bat_buoc", HocPhan.hoc_ky_khuyen_nghi == sv.hoc_ky_hien_tai, HocPhan.ky_he.is_(None))))
    return KetQuaTuVan(ma_sv, sv.hoc_ky_hien_tai, ds, tkb, tc, chuan, ghi_chu_huong(s, ma_sv))
