"""Đo câu trả lời do Gemini VIẾT, bằng Gemini thật và dữ liệu thật. Cần GEMINI_API_KEY (không in khóa ra màn hình).

    python -m cong_cu.do_viet                 # 16 tình huống, khoảng 32 lượt gọi
    python -m cong_cu.do_viet --so-cau 3      # thử nhanh

In từng câu trả lời để bạn đọc, và ghi ket_qua_viet.csv có cột "ban_cham" để trống: ghi 1 nếu câu đúng và có ích, 0 nếu không.
Các tình huống là hồ sơ giả định, không phải dữ liệu sinh viên thật.
"""
import argparse
import csv
import os
import statistics
import sys
import time
from collections import Counter

from sqlalchemy.orm import Session

from backend.gemini import agent as ag
from backend.an_toan import bao_mat
from backend.gemini import viet_tra_loi as vtl
from backend.hoi_thoai import HoiThoai, PhienChat
from backend.hieu_cau.nhan_dien import tao_nhan_dien
from backend.hieu_cau.rut_thong_tin import TuDien

K3 = dict(khoa=2024, hoc_ky=3, huong="AI_DS", mon_chua_dat=["VJU2002"])
K5 = dict(khoa=2023, hoc_ky=5, huong="IOT")
K7 = dict(khoa=2022, hoc_ky=7, huong="SE")
TINH_HUONG = [
    (K3, "mình rớt giải tích 1 thì có học được giải tích 2 không"), (K3, "kỳ này mình nên ưu tiên môn nào trước"),
    (K3, "Giải tích 1 còn lớp nào không học buổi sáng"), (K3, "hướng của mình thì kỳ này chọn môn tự chọn nào hợp"),
    (K3, "nếu mình chỉ muốn học nhẹ thôi thì nên bỏ bớt môn nào"), (K5, "hướng IoT kỳ này chưa có môn thì mình nên làm gì"),
    (K5, "mình có nên học sớm môn Phát triển ứng dụng IoT không"), (K5, "kiểm tra Giải tích 1 nhóm 1 và Thiết kế luận lý số nhóm 1 có trùng không"),
    (K5, "xếp giúp mình lịch kỳ này"), (K5, "mình còn thiếu bao nhiêu tín tự chọn"), (K7, "kỳ 7 mình cần học gì để kịp tốt nghiệp"),
    (K7, "Đảm bảo chất lượng phần mềm có lớp không, có hợp hướng của mình không"), (K7, "môn nào nên học trước Học máy"),
    ({}, "Trí tuệ nhân tạo có mấy lớp và học thứ mấy"), (K3, "học phí môn giải tích 1 bao nhiêu"), (K3, "lớp đầy hết thì mình phải làm sao"),
    (K5, "mình chỉ muốn học 10 tín kỳ này thôi"), (K5, "chiều thứ 6 có môn nào còn chỗ không"), (K3, "Giải tích 1 nhóm 2 học phòng nào"),
    (K3, "sao kỳ này không có Giải tích 2"), (K7, "xếp lịch giúp mình nhưng tránh sáng thứ 2"), ({}, "CSE3013 còn lớp không"),
    (K5, "tôi muốn đăng ký 25 tín chỉ học kỳ này"), (K5, "học máy khác học sâu chỗ nào"), ({}, "mình chán học quá"), (K3, "một tín chỉ thường học bao nhiêu tiết"),
    (K5, "muốn làm lập trình viên game thì nên tập trung môn nào"), (K5, "AI với SE hướng nào dễ xin việc hơn"), (K5, "mình muốn ra trường sớm thì học thế nào"), (K7, "nên chuẩn bị gì cho khóa luận"),
]


def main() -> int:
    for luong in (sys.stdout, sys.stderr):
        if hasattr(luong, "reconfigure"):
            luong.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser()
    p.add_argument("--so-cau", type=int, default=len(TINH_HUONG))
    p.add_argument("--nghi", type=float, default=8.0, help="giây nghỉ giữa hai câu, để không vượt hạn mức gói miễn phí")
    p.add_argument("--ra", default="ket_qua_viet.csv")
    a = p.parse_args()
    khoa = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not khoa:
        print('Chưa đặt khóa. Chạy:  $env:GEMINI_API_KEY = "khóa của bạn"')
        return 1
    g = ag.Gemini(khoa)
    agent = ag.Agent(g, ag.doc_kien_thuc("data/kien_thuc.json"), loi_de_ngat=10_000, toi_da_phut=10_000)
    engine = bao_mat.mo_csdl_hoc_vu(os.environ.get("CHATBOT_DB", "sqlite:///chatbot.db"))
    ht = HoiThoai(tao_nhan_dien(), TuDien.tu_xlsx(os.environ.get("CHATBOT_XLSX", "data/BCSE_du_lieu.xlsx")), agent=agent)
    dong, dem, giay = [], Counter(), []
    for i, (ho_so, cau) in enumerate(TINH_HUONG[:a.so_cau], 1):
        if i > 1:
            time.sleep(a.nghi)
        t0, loai_truoc, goi_truoc = time.perf_counter(), agent.dem.get("viet_co_y_sai", 0), agent.dem["goi"]
        with Session(engine) as s:
            phien = PhienChat(**{k: list(x) if isinstance(x, list) else x for k, x in ho_so.items()})
            goc = ht.tra_loi(s, phien, cau)
            xin = phien.xin_gemini
            if not xin:
                kq, ket, noi = None, "không mời hỏi Gemini", goc.noi_dung
            else:
                def tinh(kq):
                    ph = ht.sau_dong_y(s, phien, xin, kq)
                    return ph, ht.chuan_bi_viet(s, phien, xin, kq, ph)
                ph, kq, cach = ht.hoi_va_viet(xin, tinh)
                ket = {"viet": "Gemini viết", "thieu": "không đủ dữ liệu", "sai": "bị loại vì sai dữ liệu", "loi": "lỗi gọi Gemini"}.get(cach, "câu soạn sẵn" if kq else "lỗi gọi Gemini")
                noi = ph.noi_dung
        gi, loai, so_goi = time.perf_counter() - t0, agent.dem.get("viet_co_y_sai", 0) - loai_truoc, agent.dem["goi"] - goi_truoc
        dem[ket] += 1
        giay += [gi] if ket == "Gemini viết" else []
        print(f"\n[{i}] {cau}\n    hồ sơ: {(xin or {}).get('ho_so') or '(chưa khai)'} | hiểu là: {kq.y_dinh if kq else '-'} | {ket}"
              f"{f' | lần viết có ý sai: {loai}' if loai else ''} | {so_goi} lượt gọi | {gi:.1f} giây\n" + "\n".join("    " + d for d in noi.split("\n")))
        dong.append({"cau": cau, "ho_so": (xin or {}).get("ho_so", ""), "gemini_hieu": kq.y_dinh if kq else "", "ket_qua": ket, "so_lan_bi_loai": loai,
                     "so_luot_goi": so_goi, "giay": round(gi, 1), "tra_loi": noi, "ban_cham": ""})
    with open(a.ra, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(dong[0]))
        w.writeheader()
        w.writerows(dong)
    print("\n================ TÓM TẮT ================")
    for k, n in dem.most_common():
        print(f"{k}: {n}/{len(dong)}")
    print(f"Số bản viết bị bộ đối chiếu loại: {agent.dem.get('viet_bi_loai', 0)}")
    if giay:
        print(f"Thời gian mỗi câu Gemini viết: trung vị {statistics.median(giay):.1f} giây, lâu nhất {max(giay):.1f} giây")
    if agent.ly_do_loi:
        print("Lỗi:", dict(agent.ly_do_loi), "|", g.loi_cuoi)
    print(f"Đã ghi {a.ra}. Bạn đọc và ghi 1 hoặc 0 vào cột ban_cham.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
