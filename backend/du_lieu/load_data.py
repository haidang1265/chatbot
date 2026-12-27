"""Nạp file BCSE_du_lieu.xlsx (3 sheet: hoc_phan, lop_mo, mon_khong_lop) vào cơ sở dữ liệu.

Chạy:  python -m backend.du_lieu.load_data                    -> SQLite file chatbot.db (để thử)
       python -m backend.du_lieu.load_data "mysql+pymysql://root:MATKHAU@localhost:1265/chatbot_db?charset=utf8mb4"
"""
import sys
from pathlib import Path

import openpyxl
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.du_lieu.lich_hoc import parse_lich_hoc
from backend.du_lieu.models import (Base, BuoiHoc, HocPhan, HocPhanHuong, LopHocPhan, MonKhongCoLop, QuyTacTuChon, SinhVienMau, SinhVienMon,
                    TienQuyetKhuyenNghi)

DATA = Path(__file__).resolve().parents[2] / "data"
DU_LIEU = DATA / "BCSE_du_lieu.xlsx"
SV_MAU = DATA / "sinh_vien_mau.xlsx"
HOC_PHAN, LOP_MO, MON_KHONG_LOP = "hoc_phan", "lop_mo", "mon_khong_lop"    # tên sheet


def _int(v):
    return int(v) if v not in (None, "") else None


def _doc(sheet, path=DU_LIEU):
    """Đọc một sheet thành danh sách dict; mọi giá trị là chuỗi, ô trống là ''."""
    ws = openpyxl.load_workbook(path, data_only=True)[sheet]
    dong = list(ws.iter_rows(values_only=True))
    tieu_de = [str(c).strip() for c in dong[0]]
    return [{k: ("" if v is None else str(v).strip()) for k, v in zip(tieu_de, r)}
            for r in dong[1:] if any(v is not None for v in r)]


def doc_hoc_phan(path=DU_LIEU):
    """Đọc sheet hoc_phan. Ném ValueError nếu còn mã học phần trùng nhau."""
    dong = _doc(HOC_PHAN, path)
    dem = {}
    for r in dong:
        dem.setdefault(r["ma_hoc_phan"].strip(), []).append(r.get("stt", "?"))
    trung = {ma: stt for ma, stt in dem.items() if len(stt) > 1}
    if trung:
        chi_tiet = "; ".join(f"{ma} (dòng stt {', '.join(stt)})" for ma, stt in trung.items())
        raise ValueError("Mã học phần bị trùng, hãy đổi một trong hai mã trong file Excel: " + chi_tiet)
    return dong


def nap_hoc_phan(s: Session, path=DU_LIEU):
    dong = doc_hoc_phan(path)
    for r in dong:
        s.add(HocPhan(
            ma_hoc_phan=r["ma_hoc_phan"], ten_hoc_phan=r["ten_hoc_phan"], so_tin_chi=int(r["so_tin_chi"]),
            khoi_m=r["khoi_M"], loai_mon=r["loai_mon"], nhom_tu_chon=r["nhom_tu_chon"] or None,
            hoc_ky_khuyen_nghi=_int(r["hoc_ky_khuyen_nghi"]), ky_he=r["ky_he"] or None,
            hoc_ky_tu=_int(r["hoc_ky_tu"]), hoc_ky_den=_int(r["hoc_ky_den"]),
            nam_khuyen_nghi=_int(r["nam_khuyen_nghi"]),
            la_cot_loi=(r["la_cot_loi_(★)"] == "TRUE") if r["la_cot_loi_(★)"] else None,
            ghi_chu=r["ghi_chu"] or None))
    s.flush()
    for r in dong:
        if r["huong_chuyen_sau"]:
            s.add(HocPhanHuong(ma_hoc_phan=r["ma_hoc_phan"], huong=r["huong_chuyen_sau"]))
        if r["tien_quyet_khuyen_nghi"]:
            for tq in r["tien_quyet_khuyen_nghi"].split(";"):
                s.add(TienQuyetKhuyenNghi(ma_hoc_phan=r["ma_hoc_phan"], ma_tien_quyet=tq.strip()))
    s.add_all([QuyTacTuChon(khoi_m="M2", tc_can_dat=8, ghi_chu="Nhóm A–E, mỗi học phần 2 TC; sơ đồ chỉ liệt kê 6 môn"),
               QuyTacTuChon(khoi_m="M3", tc_can_dat=2, ghi_chu="PDF ghi 2/4 và 2/6 TC; dữ liệu ủng hộ 2/6"),
               QuyTacTuChon(khoi_m="M5", tc_can_dat=21, ghi_chu="Tính theo tổng tín chỉ, không theo số môn")])
    s.flush()
    return len(dong)


def nap_lop_mo(s: Session, path=DU_LIEU):
    so_lop = so_buoi = 0
    for r in _doc(LOP_MO, path):
        s.add(LopHocPhan(ma_lop=r["ma_lop"], ma_hoc_phan=r["ma_hoc_phan"], nhom=r["nhom"],
                         thuc_hanh=(r["thuc_hanh"] == "TRUE"), si_so_toi_da=int(r["si_so_toi_da"]),
                         da_dang_ky=int(r["da_dang_ky"]), da_dang_ky_goc=_int(r["da_dang_ky_goc"])))
        s.flush()
        for b in parse_lich_hoc(r["lich_hoc"]):
            s.add(BuoiHoc(ma_lop=r["ma_lop"], thu=b.thu, tiet_bd=b.tiet_bd, tiet_kt=b.tiet_kt,
                          phong=b.phong or None, online=b.online))
            so_buoi += 1
        so_lop += 1
    s.flush()
    return so_lop, so_buoi


def nap_mon_khong_lop(s: Session, path=DU_LIEU):
    dong = _doc(MON_KHONG_LOP, path)
    for r in dong:
        s.add(MonKhongCoLop(ma_hoc_phan=r["ma_hoc_phan"], thong_bao=r["thong_bao"]))
    s.flush()
    return len(dong)


def nap_sinh_vien_mau(s: Session, path=SV_MAU):
    """Nạp sinh viên mô phỏng (sheet sinh_vien, sinh_vien_mon). Không có điểm, chỉ đạt / chưa đạt."""
    sv = _doc("sinh_vien", path)
    for r in sv:
        s.add(SinhVienMau(ma=r["ma"], khoa=int(r["khoa"]), hoc_ky_hien_tai=int(r["hoc_ky_hien_tai"]),
                          huong=r["huong"] or None, mo_ta=r["mo_ta"] or None))
    s.flush()
    mon = _doc("sinh_vien_mon", path)
    for r in mon:
        s.add(SinhVienMon(ma_sv=r["ma_sv"], ma_hoc_phan=r["ma_hoc_phan"], trang_thai=r["trang_thai"]))
    s.flush()
    return len(sv), len(mon)


def main(url: str):
    engine = create_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        n_hp = nap_hoc_phan(s)
        n_lop, n_buoi = nap_lop_mo(s)
        n_kl = nap_mon_khong_lop(s)
        n_sv = nap_sinh_vien_mau(s)[0] if SV_MAU.exists() else 0
        s.commit()
    print(f"Học phần: {n_hp} | lớp: {n_lop} | buổi học: {n_buoi} | môn không có lớp: {n_kl} | sinh viên mẫu: {n_sv}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sqlite:///chatbot.db")
