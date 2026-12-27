"""Lược đồ cơ sở dữ liệu. Chạy được trên MySQL (triển khai) và SQLite (kiểm thử).

Kết nối MySQL:  mysql+pymysql://root:MATKHAU@localhost:1265/chatbot_db?charset=utf8mb4
"""
from sqlalchemy import (Boolean, CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------- danh mục (từ PDF khung 152 TC)
class HocPhan(Base):
    __tablename__ = "hoc_phan"
    ma_hoc_phan: Mapped[str] = mapped_column(String(16), primary_key=True)
    ten_hoc_phan: Mapped[str] = mapped_column(String(200))
    so_tin_chi: Mapped[int] = mapped_column(Integer)
    khoi_m: Mapped[str] = mapped_column(String(16))                    # M1..M5 hoặc DIEU_KIEN
    loai_mon: Mapped[str] = mapped_column(String(16))                  # bat_buoc | tu_chon | dieu_kien
    nhom_tu_chon: Mapped[str | None] = mapped_column(String(32))
    hoc_ky_khuyen_nghi: Mapped[int | None] = mapped_column(Integer)    # 1..8, chỉ môn bắt buộc
    ky_he: Mapped[str | None] = mapped_column(String(16))              # he_sau_hk2 | he_sau_hk6
    hoc_ky_tu: Mapped[int | None] = mapped_column(Integer)
    hoc_ky_den: Mapped[int | None] = mapped_column(Integer)
    nam_khuyen_nghi: Mapped[int | None] = mapped_column(Integer)
    la_cot_loi: Mapped[bool | None] = mapped_column(Boolean)           # dấu ★
    ghi_chu: Mapped[str | None] = mapped_column(Text)

    huong = relationship("HocPhanHuong", back_populates="hoc_phan", cascade="all, delete-orphan")


class HocPhanHuong(Base):
    """Hướng chuyên sâu gợi ý: AI_DS, SE, IOT, IC, FINTECH (một môn có thể thuộc nhiều hướng)."""
    __tablename__ = "hoc_phan_huong"
    ma_hoc_phan: Mapped[str] = mapped_column(ForeignKey("hoc_phan.ma_hoc_phan"), primary_key=True)
    huong: Mapped[str] = mapped_column(String(16), primary_key=True)
    hoc_phan = relationship("HocPhan", back_populates="huong")


class TienQuyetKhuyenNghi(Base):
    """Lời khuyên học trước (không chặn đăng ký, vì trường không bắt buộc)."""
    __tablename__ = "tien_quyet_khuyen_nghi"
    ma_hoc_phan: Mapped[str] = mapped_column(ForeignKey("hoc_phan.ma_hoc_phan"), primary_key=True)
    ma_tien_quyet: Mapped[str] = mapped_column(ForeignKey("hoc_phan.ma_hoc_phan"), primary_key=True)


class QuyTacTuChon(Base):
    """Số tín chỉ tự chọn phải đủ theo từng khối (theo sơ đồ: M2 8, M3 2, M5 21)."""
    __tablename__ = "quy_tac_tu_chon"
    khoi_m: Mapped[str] = mapped_column(String(16), primary_key=True)
    tc_can_dat: Mapped[int] = mapped_column(Integer)
    ghi_chu: Mapped[str | None] = mapped_column(Text)


class MonKhongCoLop(Base):
    """Học phần kỳ này không có lớp mở, kèm câu thông báo cho sinh viên."""
    __tablename__ = "mon_khong_co_lop"
    ma_hoc_phan: Mapped[str] = mapped_column(ForeignKey("hoc_phan.ma_hoc_phan"), primary_key=True)
    thong_bao: Mapped[str] = mapped_column(Text)


# ---------------------------------------------------------------- lớp mở kỳ này
class LopHocPhan(Base):
    __tablename__ = "lop_hoc_phan"
    ma_lop: Mapped[str] = mapped_column(String(120), primary_key=True)
    ma_hoc_phan: Mapped[str] = mapped_column(ForeignKey("hoc_phan.ma_hoc_phan"), index=True)
    nhom: Mapped[str] = mapped_column(String(8))
    thuc_hanh: Mapped[bool] = mapped_column(Boolean, default=False)
    si_so_toi_da: Mapped[int] = mapped_column(Integer)
    da_dang_ky: Mapped[int] = mapped_column(Integer)            # đã chỉnh để mỗi lớp còn >= 1 chỗ (dữ liệu mô phỏng)
    da_dang_ky_goc: Mapped[int | None] = mapped_column(Integer)  # số liệu gốc, chỉ để đối chiếu

    buoi = relationship("BuoiHoc", back_populates="lop", cascade="all, delete-orphan")


class BuoiHoc(Base):
    __tablename__ = "buoi_hoc"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ma_lop: Mapped[str] = mapped_column(ForeignKey("lop_hoc_phan.ma_lop"), index=True)
    thu: Mapped[int] = mapped_column(Integer)          # 2..7, CN = 8
    tiet_bd: Mapped[int] = mapped_column(Integer)
    tiet_kt: Mapped[int] = mapped_column(Integer)
    phong: Mapped[str | None] = mapped_column(String(80))
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (CheckConstraint("tiet_bd <= tiet_kt", name="ck_tiet"),)
    lop = relationship("LopHocPhan", back_populates="buoi")


# ---------------------------------------------------------------- sinh viên (mẫu/ảo, không có điểm)
class SinhVienMau(Base):
    __tablename__ = "sinh_vien_mau"
    ma: Mapped[str] = mapped_column(String(32), primary_key=True)     # mã giả, ví dụ SV_MAU_01
    khoa: Mapped[int] = mapped_column(Integer)
    hoc_ky_hien_tai: Mapped[int] = mapped_column(Integer)
    huong: Mapped[str | None] = mapped_column(String(16))
    mo_ta: Mapped[str | None] = mapped_column(Text)


class SinhVienMon(Base):
    """Trạng thái từng môn của sinh viên. Không lưu điểm; chỉ đạt / chưa đạt."""
    __tablename__ = "sinh_vien_mon"
    ma_sv: Mapped[str] = mapped_column(ForeignKey("sinh_vien_mau.ma"), primary_key=True)
    ma_hoc_phan: Mapped[str] = mapped_column(ForeignKey("hoc_phan.ma_hoc_phan"), primary_key=True)
    trang_thai: Mapped[str] = mapped_column(String(16))               # dat | chua_dat
    __table_args__ = (CheckConstraint("trang_thai in ('dat','chua_dat')", name="ck_trang_thai"),)
