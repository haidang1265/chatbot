"""Trò chuyện thử với bot ngay trên màn hình lệnh (chưa cần giao diện web).

    python -m backend.du_lieu.load_data          # một lần, tạo chatbot.db
    python -m cong_cu.chat_cli           # gõ câu, Enter trống để thoát
Gõ "/phien" để xem bot đang nhớ gì về bạn; "/moi" để bắt đầu lại.
"""
import json
import sys
import time

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.hoi_thoai import HoiThoai, PhienChat
from backend.hieu_cau.nhan_dien import tao_nhan_dien
from backend.hieu_cau.rut_thong_tin import TuDien

sys.stdout.reconfigure(encoding="utf-8")


def main():
    engine = create_engine("sqlite:///chatbot.db")
    nd = tao_nhan_dien()
    ht = HoiThoai(nd, TuDien.tu_xlsx("data/BCSE_du_lieu.xlsx"))
    phien = PhienChat()
    print(f"[mô hình nhận diện: {nd.ten}] Gõ câu hỏi của bạn (Enter trống để thoát).\n")
    nguon = sys.stdin if not sys.stdin.isatty() else None
    while True:
        try:
            cau = (input("Bạn: ") if nguon is None else (nguon.readline().rstrip("\n") if True else "")).strip()
        except EOFError:
            break
        if not cau:
            break
        if nguon is not None:
            print(f"Bạn: {cau}")
        if cau == "/moi":
            phien = PhienChat()
            print("Bot: (đã bắt đầu cuộc trò chuyện mới)\n")
            continue
        if cau == "/phien":
            print(json.dumps(phien.to_dict(), ensure_ascii=False, indent=2), "\n")
            continue
        t0 = time.time()
        with Session(engine) as s:
            ph = ht.tra_loi(s, phien, cau)
        print(f"Bot: {ph.noi_dung}")
        if ph.goi_y:
            print("     [gợi ý nhanh] " + " | ".join(ph.goi_y))
        print(f"     (ý định: {ph.y_dinh}, tin cậy {ph.do_tin_cay:.0%}, {time.time() - t0:.2f}s)\n")


if __name__ == "__main__":
    main()
