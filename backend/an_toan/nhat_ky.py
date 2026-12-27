"""Lưu phiên chat và nhật ký từng lượt (CSDL riêng nhat_ky.db, tách khỏi chatbot.db để dữ liệu học vụ luôn sạch).

Nhật ký này phục vụ 3 việc: (1) đo các chỉ số đề tài (thành công ≥90%, chuyển người ≤10%, độ trễ ≤2s, hiểu giải thích ≥80%),
(2) phát hiện câu bot hiểu sai để bổ sung dữ liệu huấn luyện, (3) tái hiện lỗi khi người dùng báo.
Các cột VanBanMat được mã hóa khi có mật khẩu (xem mat_ma.py).
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from backend.an_toan import mat_ma
from backend.an_toan.mat_ma import VanBanMat


CAU_DONG_Y = "Gửi câu này tới Gemini"      # lượt ghi lại việc người dùng đồng ý hỏi Gemini


class Goc(DeclarativeBase):
    pass


def _bay_gio() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class PhienLuu(Goc):
    __tablename__ = "phien"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    trang_thai: Mapped[str] = mapped_column(VanBanMat("phien.trang_thai"))                    # PhienChat.to_dict() dạng JSON
    nguoi_thu: Mapped[Optional[str]] = mapped_column(VanBanMat("phien.nguoi_thu"))          # tên/mã người thử, tùy chọn
    bat_dau: Mapped[dt.datetime] = mapped_column(DateTime, default=_bay_gio)
    cap_nhat: Mapped[dt.datetime] = mapped_column(DateTime, default=_bay_gio)
    ket_qua: Mapped[Optional[str]] = mapped_column(String(16))            # thanh_cong | that_bai | chuyen_nguoi
    ghi_chu: Mapped[Optional[str]] = mapped_column(VanBanMat("phien.ghi_chu"))


class LuotChat(Goc):
    __tablename__ = "luot_chat"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phien_id: Mapped[str] = mapped_column(ForeignKey("phien.id"), index=True)
    thu_tu: Mapped[int] = mapped_column(Integer)
    cau: Mapped[str] = mapped_column(VanBanMat("luot_chat.cau"))
    tra_loi: Mapped[str] = mapped_column(VanBanMat("luot_chat.tra_loi"))
    y_dinh: Mapped[Optional[str]] = mapped_column(String(32))
    do_tin_cay: Mapped[Optional[float]] = mapped_column(Float)
    can_hoi_lai: Mapped[bool] = mapped_column(Boolean, default=False)
    chuyen_nguoi: Mapped[bool] = mapped_column(Boolean, default=False)
    co_giai_thich: Mapped[bool] = mapped_column(Boolean, default=False)   # câu trả lời có phần "Căn cứ"
    thoi_gian_ms: Mapped[float] = mapped_column(Float)
    thoi_diem: Mapped[dt.datetime] = mapped_column(DateTime, default=_bay_gio)
    huu_ich: Mapped[Optional[bool]] = mapped_column(Boolean)              # người dùng bấm 👍/👎
    hieu_giai_thich: Mapped[Optional[bool]] = mapped_column(Boolean)      # "Bạn có hiểu lời giải thích không?"
    y_dinh_dung: Mapped[Optional[str]] = mapped_column(String(32))        # người gắn nhãn sau này (để làm tập kiểm tra thật)


def tao_engine(url: str = "sqlite:///nhat_ky.db", mat_khau: Optional[str] = None, cho_phep_khoa: bool = False):
    """Mở nhật ký. Có mat_khau: mở khóa (hoặc bật mã hóa nếu file chưa mã hóa). File đã mã hóa mà không có mật khẩu thì báo lỗi rõ,
    trừ khi cho_phep_khoa=True (việc không cần đọc nội dung, như dọn nhật ký cũ)."""
    engine = create_engine(url, hide_parameters=True)          # lỗi CSDL ghi vào log không được kèm nội dung câu hỏi

    @event.listens_for(engine, "connect")
    def _xoa_sach(ket_noi, _):
        ket_noi.execute("PRAGMA secure_delete = ON")           # dòng bị xóa được ghi đè bằng số 0, không nằm lại trong file

    Goc.metadata.create_all(engine)
    if mat_khau:
        engine.dialect.hop_khoa = mat_ma.mo_khoa(engine, mat_khau)
    elif mat_ma.da_ma_hoa(engine):
        if not cho_phep_khoa:
            engine.dispose()
            raise mat_ma.LoiMatKhau("Nhật ký đã mã hóa nên cần mật khẩu. Hãy khởi động bằng:  python chay.py")
        engine.dialect.hop_khoa = mat_ma.DangKhoa()
    return engine


def luu_phien(ses: Session, phien_id: str, trang_thai: dict, nguoi_thu: Optional[str] = None) -> PhienLuu:
    p = ses.get(PhienLuu, phien_id)
    if p is None:
        p = PhienLuu(id=phien_id, trang_thai="{}", nguoi_thu=nguoi_thu)
        ses.add(p)
    p.trang_thai = json.dumps(trang_thai, ensure_ascii=False)
    p.cap_nhat = _bay_gio()
    return p


def thong_ke(ses: Session) -> dict:
    """Các chỉ số đối chiếu với yêu cầu của giảng viên hướng dẫn."""
    luot = ses.query(LuotChat).all()
    phien = ses.query(PhienLuu).all()
    n = len(luot)

    def ty_le(tu, mau):
        return round(tu / mau, 4) if mau else None

    def do_tre(ds):
        tg = sorted(l.thoi_gian_ms for l in ds)
        p = lambda q: round(tg[min(int(q * len(tg)), len(tg) - 1)], 1) if tg else None
        return {"p50": p(0.5), "p95": p(0.95), "toi_da": tg[-1] if tg else None, "dat_duoi_2s": ty_le(sum(t <= 2000 for t in tg), len(tg))}

    gemini = [l for l in luot if l.cau == CAU_DONG_Y]           # người dùng tự chọn chờ: không áp chỉ tiêu 2 giây, báo cáo riêng
    da_ket_thuc = [x for x in phien if x.ket_qua]
    gt = [l for l in luot if l.co_giai_thich]
    gt_co_nhan = [l for l in gt if l.hieu_giai_thich is not None]
    y_dinh = {}
    for l in luot:
        y_dinh[l.y_dinh] = y_dinh.get(l.y_dinh, 0) + 1
    return {
        "so_phien": len(phien), "so_phien_da_ket_thuc": len(da_ket_thuc), "so_luot": n,
        "do_tre_ms": do_tre([l for l in luot if l.cau != CAU_DONG_Y]),
        "hoi_gemini": {"so_luot": len(gemini), "do_tre_ms": {k: v for k, v in do_tre(gemini).items() if k != "dat_duoi_2s"}},
        "ty_le_hoi_lai": ty_le(sum(l.can_hoi_lai for l in luot), n),
        "ty_le_phien_thanh_cong": ty_le(sum(x.ket_qua == "thanh_cong" for x in da_ket_thuc), len(da_ket_thuc)),
        "ty_le_phien_chuyen_nguoi": ty_le(sum(x.ket_qua == "chuyen_nguoi" for x in da_ket_thuc), len(da_ket_thuc)),
        "ty_le_hieu_giai_thich": ty_le(sum(bool(l.hieu_giai_thich) for l in gt_co_nhan), len(gt_co_nhan)),
        "so_cau_tra_loi_co_giai_thich": len(gt),
        "ty_le_huu_ich": ty_le(sum(bool(l.huu_ich) for l in luot if l.huu_ich is not None), sum(l.huu_ich is not None for l in luot)),
        "phan_bo_y_dinh": dict(sorted(y_dinh.items(), key=lambda kv: -kv[1])),
    }


def xoa_nhat_ky_cu(ses: Session, so_ngay: int = 90) -> int:
    """Xóa lượt chat và phiên cũ hơn `so_ngay` ngày (giảm lượng dữ liệu người dùng phải giữ). Trả số lượt đã xóa."""
    moc = _bay_gio() - dt.timedelta(days=so_ngay)
    cu = [i for (i,) in ses.query(PhienLuu.id).filter(PhienLuu.cap_nhat < moc)]
    n = 0
    for pid in cu:
        n += ses.query(LuotChat).filter_by(phien_id=pid).delete()
        ses.query(PhienLuu).filter_by(id=pid).delete()
    ses.commit()
    return n
