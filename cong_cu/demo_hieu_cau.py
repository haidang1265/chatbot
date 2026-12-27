"""Gõ một câu tiếng Việt, xem bot "hiểu" gì: ý định + thông tin rút ra.

    python -m cong_cu.demo_hieu_cau                       # gõ liên tục, Enter trống để thoát
    python -m cong_cu.demo_hieu_cau "mình rớt giải tích 1"
    set CHATBOT_NLU=tfidf                         # (PowerShell: $env:CHATBOT_NLU="tfidf") ép dùng mô hình nhẹ
"""
import sys

from backend.hieu_cau.nhan_dien import tao_nhan_dien
from backend.hieu_cau.rut_thong_tin import TuDien, rut_thong_tin

sys.stdout.reconfigure(encoding="utf-8")


def hieu(cau, nd, td):
    kq = nd.du_doan(cau)
    tt = rut_thong_tin(cau, td)
    print(f"  ý định  : {kq.y_dinh}  (tin cậy {kq.do_tin_cay:.0%}, mô hình {kq.mo_hinh})")
    if kq.can_hoi_lai:
        print("            -> bot sẽ HỎI LẠI; nghiêng về: " + ", ".join(f"{a} {b:.0%}" for a, b in kq.top))
    for m in tt.mon:
        ten = td.ten.get(m.ma_hoc_phan, "?") if m.ma_hoc_phan else "?"
        ghi = f" [{m.do_chac}]" if m.do_chac != "chinh_xac" else ""
        nhom = f", nhóm {m.nhom}" if m.nhom else ""
        ung = f" — ứng viên: {', '.join(m.ung_vien)}" if m.ung_vien else ""
        print(f"  môn     : {m.ma_hoc_phan or '(mơ hồ)'} {ten}{nhom}{ghi}{ung}")
    for ten, v in (("học kỳ", tt.hoc_ky), ("khóa", tt.khoa), ("năm", tt.nam), ("hướng", ", ".join(tt.huong_ds) or None),
                   ("nhóm", ", ".join(tt.nhom_roi) or None)):
        if v:
            print(f"  {ten:<8}: {v}")
    for c in tt.canh_bao:
        print(f"  CẢNH BÁO: {c}")


if __name__ == "__main__":
    td = TuDien.tu_xlsx("data/BCSE_du_lieu.xlsx")
    nd = tao_nhan_dien()
    print(f"Mô hình: {nd.ten} | ngưỡng hỏi lại {nd.nguong:.2f}")
    if len(sys.argv) > 1:
        hieu(" ".join(sys.argv[1:]), nd, td)
    else:
        while True:
            cau = input("\nBạn: ").strip()
            if not cau:
                break
            hieu(cau, nd, td)
