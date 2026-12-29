"""Các đường dẫn API của phần đăng ký. Mã đăng nhập gửi trong tiêu đề X-Dang-Nhap (mỗi thẻ trình duyệt một tài khoản).

  POST /dang-nhap {ten, mat_khau}      POST /dang-xuat      GET /toi
Sinh viên:
  GET  /dang-ky                        các lớp đã đăng ký và đã hủy của tôi
  GET  /dang-ky/mon-mo                 mọi lớp đang mở, số chỗ còn lại
  GET  /dang-ky/so-cho                 chỉ số chỗ của từng lớp; trang đăng ký tự hỏi lại vài giây một lần khi đang mở
  GET  /dang-ky/ket-qua                dữ liệu phiếu kết quả đăng ký      GET /dang-ky/word   phiếu đó dạng file .docx
  POST /dang-ky/xem-truoc              {phien_id} lấy lịch trong cuộc trò chuyện, hoặc {lop: [...]}: soát từng lớp, CHƯA ghi gì
  POST /dang-ky/xac-nhan               {lop: [...], huy: [...], ma_yeu_cau}: đăng ký và hủy trong cùng một giao dịch. Chat và Gemini không gọi được tới đây
  POST /dang-ky/huy                    {ma_lop}
Quản trị:
  GET  /quan-tri/lop      GET /quan-tri/dang-ky?ma_lop=      GET /quan-tri/thao-tac
  POST /quan-tri/dot {mo}      POST /quan-tri/lop {ma_lop, si_so?, dong?}      POST /quan-tri/huy {id, ly_do}
"""
from __future__ import annotations

from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints

from backend.an_toan import bao_mat
from backend.dang_ky.kho import MK_DEMO, TOI_DA_LOP, LoiDangKy
from backend.dang_ky.xuat_word import phieu_word

MaLop = Annotated[str, StringConstraints(min_length=1, max_length=120)]
router = APIRouter()


class DangNhapVao(BaseModel):
    ten: str = Field(min_length=1, max_length=64)
    mat_khau: str = Field(min_length=1, max_length=200)


class XemTruocVao(BaseModel):
    phien_id: Optional[str] = Field(default=None, max_length=64)
    lop: Optional[List[MaLop]] = Field(default=None, max_length=TOI_DA_LOP)


class XacNhanVao(BaseModel):
    lop: List[MaLop] = Field(default=[], max_length=TOI_DA_LOP)
    huy: List[MaLop] = Field(default=[], max_length=2 * TOI_DA_LOP)
    ma_yeu_cau: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class HuyVao(BaseModel):
    ma_lop: MaLop


class DotVao(BaseModel):
    mo: bool


class SuaLopVao(BaseModel):
    ma_lop: MaLop
    si_so: Optional[int] = Field(default=None, ge=1, le=1000)
    dong: Optional[bool] = None


class AdminHuyVao(BaseModel):
    id: int
    ly_do: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


def ai(request: Request) -> Optional[dict]:
    return request.app.state.kho.ai_dang_dung(request.headers.get("x-dang-nhap"))


def _can(vai: str):
    def kiem(nguoi: Optional[dict] = Depends(ai)) -> dict:
        if nguoi is None:
            raise HTTPException(401, "Bạn cần đăng nhập.")
        if nguoi["vai_tro"] != vai:
            raise HTTPException(403, "Tài khoản này không dùng được chức năng này.")
        return nguoi
    return kiem


SinhVien = Annotated[dict, Depends(_can("sinh_vien"))]
Admin = Annotated[dict, Depends(_can("admin"))]


def _dong_bo(request: Request, ds: List[str]) -> None:
    with request.app.state.khoa_hv:
        request.app.state.kho.dong_bo(request.app.state.engine_hv, ds)


@router.post("/dang-nhap")
def dang_nhap(vao: DangNhapVao, request: Request):
    d = request.app.state.kho.dang_nhap(vao.ten, vao.mat_khau)
    qua_proxy = "x-forwarded-for" in request.headers or "forwarded" in request.headers
    if d["vai_tro"] == "admin" and vao.mat_khau == MK_DEMO and not bao_mat.tu_chinh_may(request.client.host if request.client else None, qua_proxy):
        request.app.state.kho.dang_xuat(d["ma"])           # mật khẩu mẫu ai cũng biết: không để người khác trong mạng dùng nó quản trị
        raise LoiDangKy("Tài khoản quản trị đang dùng mật khẩu mẫu nên chỉ đăng nhập được trên máy đang chạy chatbot, tại địa chỉ 127.0.0.1. "
                        "Muốn quản trị từ máy khác, hãy đổi mật khẩu admin trước.", 403)
    return d


@router.post("/dang-xuat")
def dang_xuat(request: Request):
    request.app.state.kho.dang_xuat(request.headers.get("x-dang-nhap"))
    return {"ok": True}


@router.get("/toi")
def toi(nguoi: Annotated[Optional[dict], Depends(ai)]):
    return {"nguoi": nguoi}


@router.get("/dang-ky")
def cua_toi(sv: SinhVien, request: Request):
    return request.app.state.kho.cua_toi(sv["ten"])


@router.get("/dang-ky/mon-mo")
def mon_mo(_: SinhVien, request: Request):
    return request.app.state.kho.mon_mo()


@router.get("/dang-ky/so-cho")
def so_cho(_: SinhVien, request: Request):
    return request.app.state.kho.so_cho()


@router.get("/dang-ky/ket-qua")
def ket_qua(sv: SinhVien, request: Request):
    return request.app.state.kho.ket_qua(sv)


@router.get("/dang-ky/word")
def word(sv: SinhVien, request: Request):
    d = request.app.state.kho.ket_qua(sv)
    if not d["lop"]:
        raise HTTPException(409, "Bạn chưa đăng ký môn nào nên chưa có gì để xuất.")
    return Response(phieu_word(d), media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="Ket_qua_dang_ky_{sv["ten"]}.docx"', "Cache-Control": "no-store"})


@router.post("/dang-ky/xem-truoc")
def xem_truoc(vao: XemTruocVao, sv: SinhVien, request: Request):
    lop = vao.lop if vao.lop is not None else request.app.state.doc_lop_chon(vao.phien_id)
    return request.app.state.kho.xem_truoc(sv["ten"], lop)


@router.post("/dang-ky/xac-nhan")
def xac_nhan(vao: XacNhanVao, sv: SinhVien, request: Request):
    if not vao.lop and not vao.huy:
        raise HTTPException(422, "Bạn chưa chọn môn nào để đăng ký hoặc hủy.")
    p = request.app.state.kho.xac_nhan(sv["ten"], vao.lop, vao.ma_yeu_cau, vao.huy)
    _dong_bo(request, [x["ma_lop"] for x in p["lop"] + p["da_huy"]])
    return p


@router.post("/dang-ky/huy")
def huy(vao: HuyVao, sv: SinhVien, request: Request):
    x = request.app.state.kho.huy(sv["ten"], vao.ma_lop)
    _dong_bo(request, [vao.ma_lop])
    return x


@router.get("/quan-tri/lop")
def ds_lop(_: Admin, request: Request):
    return request.app.state.kho.ds_lop()


@router.get("/quan-tri/dang-ky")
def ds_dang_ky(_: Admin, request: Request, ma_lop: Optional[MaLop] = None):
    return request.app.state.kho.ds_dang_ky(ma_lop)


@router.get("/quan-tri/thao-tac")
def ds_thao_tac(_: Admin, request: Request):
    return request.app.state.kho.ds_thao_tac()


@router.post("/quan-tri/dot")
def dot(vao: DotVao, ad: Admin, request: Request):
    request.app.state.kho.dat_dot(ad["ten"], vao.mo)
    return {"dot_mo": vao.mo}


@router.post("/quan-tri/lop")
def sua_lop(vao: SuaLopVao, ad: Admin, request: Request):
    tt = request.app.state.kho.sua_lop(ad["ten"], vao.ma_lop, vao.si_so, vao.dong)
    _dong_bo(request, [vao.ma_lop])
    return tt


@router.post("/quan-tri/huy")
def admin_huy(vao: AdminHuyVao, ad: Admin, request: Request):
    x = request.app.state.kho.admin_huy(ad["ten"], vao.id, vao.ly_do)
    _dong_bo(request, [x["ma_lop"]])
    return x
