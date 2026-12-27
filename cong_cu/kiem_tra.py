"""Kiểm tra nhanh file chatbot.db sau khi chạy load_data.py (không cần cài thêm gì)."""
import sqlite3
import sys

sys.stdout.reconfigure(encoding="utf-8")
c = sqlite3.connect("chatbot.db")

print("Số dòng từng bảng (đúng là 83 / 157 / 173 / 32):")
for bang in ("hoc_phan", "lop_hoc_phan", "buoi_hoc", "mon_khong_co_lop"):
    print(" ", bang, c.execute("SELECT COUNT(*) FROM " + bang).fetchone()[0])

print("\nTiếng Việt phải hiện đúng dấu:")
for r in c.execute("SELECT ma_hoc_phan, ten_hoc_phan, so_tin_chi FROM hoc_phan WHERE ma_hoc_phan IN ('PHI1006', 'CSE3050')"):
    print(" ", r)

print("\nLớp của CSE3050:")
for r in c.execute("SELECT l.ma_lop, l.si_so_toi_da, l.da_dang_ky, b.thu, b.tiet_bd, b.tiet_kt, b.phong "
                   "FROM lop_hoc_phan l JOIN buoi_hoc b ON b.ma_lop = l.ma_lop WHERE l.ma_hoc_phan = 'CSE3050'"):
    print(" ", r)
