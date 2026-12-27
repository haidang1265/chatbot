"""Xem thử tư vấn cho một sinh viên mẫu.

Chạy:  python -m backend.du_lieu.load_data                      (một lần, để tạo chatbot.db có cả sinh viên mẫu)
       python -m cong_cu.demo_tu_van SV_MAU_03
Không có tham số: liệt kê các sinh viên mẫu.
"""
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.tu_van.giai_thich import tra_loi_tu_van
from backend.du_lieu.models import SinhVienMau
from backend.tu_van.tu_van import tu_van

sys.stdout.reconfigure(encoding="utf-8")
with Session(create_engine("sqlite:///chatbot.db")) as s:
    if len(sys.argv) < 2:
        for sv in s.scalars(select(SinhVienMau)):
            print(sv.ma, f"| khóa {sv.khoa} | học kỳ {sv.hoc_ky_hien_tai} | hướng {sv.huong or '-'} |", sv.mo_ta)
    else:
        print(tra_loi_tu_van(s, tu_van(s, sys.argv[1])))
