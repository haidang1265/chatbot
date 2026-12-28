"""Backend FastAPI cho chatbot tư vấn đăng ký học phần.

Chạy:  python chay.py     (hỏi mật khẩu nhật ký, tạo mã truy cập, tự mở trình duyệt)
Chạy trần để thử khi phát triển, không mã hóa và không mã truy cập:  uvicorn backend.api:app --host 127.0.0.1 --port 8000
Tài liệu tự sinh: http://127.0.0.1:8000/docs

  POST /chat                 {cau, phien_id?, nguoi_thu?, ma_yeu_cau?}  -> trả lời + gợi ý nhanh + id lượt
                             ma_yeu_cau (id ngẫu nhiên do giao diện sinh): gửi lại cùng mã khi mất mạng thì KHÔNG bị xử lý hai lần
  POST /chat/gemini          {phien_id, luot_id, dong_y}   người dùng đồng ý/từ chối gửi câu vừa rồi tới Gemini (đường duy nhất tới Gemini)
  GET, POST /vao             kiểm tra / nộp mã truy cập, đổi lấy cookie
  POST /phan-hoi             {luot_id, huu_ich?, hieu_giai_thich?}   (👍/👎 và "bạn có hiểu lời giải thích không")
  POST /phien/{id}/ket-thuc  {ket_qua: thanh_cong|that_bai|chuyen_nguoi, ghi_chu?}
  DELETE /phien/{id}         xóa cuộc trò chuyện
  GET  /phien/{id}           trạng thái bot đang nhớ + toàn bộ lịch sử lượt
  GET  /suc-khoe             máy chủ còn sống không, đang dùng mô hình nào, có đang ở chế độ an toàn không
Đăng nhập, đăng ký học phần và trang /quan-tri: xem backend/dang_ky/duong_dan.py
Dành cho quản trị (chỉ máy chạy chính nó, hoặc gửi header X-Admin-Key nếu đặt CHATBOT_ADMIN_KEY):
  GET  /thong-ke             các chỉ số đề tài
  GET  /xuat-log             CSV (cau, y_dinh, tin cậy, nhãn người gắn) để bổ sung dữ liệu huấn luyện
  GET  /quan-tri/toan-ven    kết quả đối chiếu dữ liệu với manifest và số sự cố đã chặn
  GET  /quan-tri/agent       số lượt agent đã gọi / lỗi / bị ngắt / hết hạn mức (agent là bậc dự phòng, xem agent.py)

Biến môi trường: CHATBOT_NLU=auto|tfidf|phobert, CHATBOT_DB, CHATBOT_LOG_DB, CHATBOT_DK_DB (đăng ký; mặc định dang_ky.db cạnh nhật ký), CHATBOT_XLSX, CHATBOT_MANIFEST,
CHATBOT_CORS (mặc định: không mở CORS), CHATBOT_ADMIN_KEY, CHATBOT_RATE_CHAT (mặc định 40/phút/IP), CHATBOT_RATE_CHUNG (240),
CHATBOT_MAT_KHAU (mật khẩu nhật ký) và CHATBOT_MA_TRUY_CAP (mã mở trang): chay.py tự đặt, bạn không cần ghi vào đâu.
CHATBOT_TIN_PROXY=1 (chỉ đặt khi chạy sau nginx: lấy IP thật từ X-Forwarded-For).
Agent (tùy chọn): GEMINI_API_KEY bật, CHATBOT_AGENT=tat tắt; chi tiết các biến CHATBOT_AGENT_* ở đầu agent.py.
Lớp bảo mật nằm trong bao_mat.py; cách xử lý sự cố ghi trong BAO_MAT_VA_SU_CO.md.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import math
import os
import re
import socket
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.gemini import agent as agent_dp
from backend.an_toan import bao_mat
from backend.an_toan import mat_ma
from backend.an_toan import nhat_ky
from backend.dang_ky import duong_dan
from backend.dang_ky.kho import KhoDangKy, LoiDangKy
from backend.hieu_cau.gio_hoc import viet_gio
from backend.hoi_thoai import HoiThoai, PhanHoi, PhienChat
from backend.hieu_cau.nhan_dien import tao_nhan_dien
from backend.hieu_cau.rut_thong_tin import TuDien

log = logging.getLogger("chatbot.api")

DB_HOC_VU = os.environ.get("CHATBOT_DB", "sqlite:///chatbot.db")
DB_NHAT_KY = os.environ.get("CHATBOT_LOG_DB", "sqlite:///nhat_ky.db")
FILE_DANG_KY = os.environ.get("CHATBOT_DK_DB") or str(Path(DB_NHAT_KY.removeprefix("sqlite:///")).with_name("dang_ky.db"))
FILE_XLSX = os.environ.get("CHATBOT_XLSX", "data/BCSE_du_lieu.xlsx")
FILE_TOAN_VEN = os.environ.get("CHATBOT_MANIFEST", "toan_ven.json")
THU_MUC = Path(__file__).resolve().parents[1] / "frontend"
MA_TRUY_CAP = os.environ.get("CHATBOT_MA_TRUY_CAP", "").strip()     # chay.py tạo ngẫu nhiên mỗi lần khởi động; rỗng = không yêu cầu
CHIA_SE = os.environ.get("CHATBOT_CHIA_SE") == "1"                  # chay.py --chia-se: máy khác trong cùng mạng được vào (vẫn cần mã truy cập)
TEN_COOKIE = "tro_ly_truy_cap"
_CONG_KHAI = {"/", "/quan-tri", "/sw.js", "/suc-khoe", "/vao"}                   # vỏ giao diện và chỗ nộp mã: không chứa dữ liệu người dùng
GIOI_HAN_CAU = 500            # ký tự; câu dài hơn bị cắt để tránh lạm dụng
GIOI_HAN_BODY = 8 * 1024      # byte; yêu cầu lớn hơn bị từ chối ngay (một câu chat không bao giờ cần nhiều thế)
_KHOA = threading.Lock()      # bot tạo/hoàn tác sinh viên ảo trong chatbot.db (SQLite chỉ cho 1 người ghi) nên xử lý lần lượt; mỗi lượt <0,1 s
_CO_GIAI_THICH = re.compile(r"Căn cứ|Vì sao|Lý do")
_RE_ID_PHIEN = re.compile(r"[0-9a-f-]{36}")
_GH_CHAT = bao_mat.GioiHanTanSuat(int(os.environ.get("CHATBOT_RATE_CHAT", "40")))
_GH_CHUNG = bao_mat.GioiHanTanSuat(int(os.environ.get("CHATBOT_RATE_CHUNG", "240")))
_DA_XU_LY: "OrderedDict[str, ChatRa]" = OrderedDict()     # kết quả các yêu cầu gần đây theo ma_yeu_cau, để gửi lại không bị xử lý hai lần
_TOI_DA_DA_XU_LY = 500
CAU_DONG_Y = nhat_ky.CAU_DONG_Y            # ghi vào nhật ký làm dấu vết là người dùng đã đồng ý
_DANG_HOI: "dict[int, threading.Event]" = {}      # các lượt đang chờ Gemini (theo luot_id), để người dùng bấm thôi chờ
CAU_LOI_NOI_BO = ("Mình gặp lỗi khi xử lý câu này. Bạn thử diễn đạt lại, hoặc hỏi trực tiếp phòng đào tạo nếu việc đăng ký đang gấp. "
                  "Bạn vẫn tự đăng ký được ở mục “Đăng ký học phần”.")
_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'")
_KHONG_CSP = ("/docs", "/redoc", "/openapi.json")          # trang tài liệu Swagger cần tải thư viện từ CDN


class ChatVao(BaseModel):
    cau: str = Field(min_length=1, max_length=2000)
    phien_id: Optional[str] = Field(default=None, max_length=64)
    nguoi_thu: Optional[str] = Field(default=None, max_length=64)
    ma_yeu_cau: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class ChatRa(BaseModel):
    phien_id: str
    luot_id: int
    tra_loi: str
    goi_y: list[str]
    y_dinh: Optional[str]
    do_tin_cay: float
    can_hoi_lai: bool
    chuyen_nguoi: bool
    co_giai_thich: bool
    thoi_gian_ms: float
    xin_gemini_gan_day: Optional[str] = None  # các câu người dùng vừa hỏi, gửi kèm để Gemini hiểu ngữ cảnh
    xin_gemini_ho_so: Optional[str] = None    # thông tin học tập gửi kèm (khóa, kỳ, hướng, môn đạt/chưa đạt), hiện cho người dùng xem trước
    the: Optional[dict] = None                # thẻ xác nhận trong chat: {loai: dang_ky | huy, tieu_de, dong, nut, huy}. Bấm nút chỉ mở trang đăng ký, chưa ghi gì
    xin_gemini: Optional[str] = None          # khác None: đúng nguyên văn câu sẽ gửi tới Gemini NẾU người dùng đồng ý


class GeminiVao(BaseModel):
    phien_id: str = Field(max_length=64)
    luot_id: int
    dong_y: bool


class VaoCua(BaseModel):
    ma: str = Field(min_length=1, max_length=200)


class PhanHoiVao(BaseModel):
    luot_id: int
    huu_ich: Optional[bool] = None
    hieu_giai_thich: Optional[bool] = None


class KetThucVao(BaseModel):
    ket_qua: Literal["thanh_cong", "that_bai", "chuyen_nguoi"]
    ghi_chu: Optional[str] = Field(default=None, max_length=1000)


@asynccontextmanager
async def vong_doi(app: FastAPI):
    app.state.engine_hv = bao_mat.mo_csdl_hoc_vu(DB_HOC_VU)          # bản sao trong RAM: chạy xong không ghi vào file thật
    app.state.engine_nk = nhat_ky.tao_engine(DB_NHAT_KY, os.environ.get("CHATBOT_MAT_KHAU"))   # sai/thiếu mật khẩu: dừng ngay, có hướng dẫn
    app.state.ma_hoa = mat_ma.da_ma_hoa(app.state.engine_nk)
    if not app.state.ma_hoa or not MA_TRUY_CAP:
        log.warning("Đang chạy KHÔNG đủ lớp bảo vệ (mã hóa: %s, mã truy cập: %s). Dùng 'python chay.py' để bật cả hai.",
                    "bật" if app.state.ma_hoa else "tắt", "bật" if MA_TRUY_CAP else "tắt")
    try:                                                        # chỉ giữ nhật ký CHATBOT_GIU_NGAY ngày (mặc định 90; 0 = không tự xóa)
        giu = int(os.environ.get("CHATBOT_GIU_NGAY", "90"))
    except ValueError:
        giu = 90
    app.state.giu_ngay = giu
    if giu > 0:
        with Session(app.state.engine_nk) as nk:
            da_xoa = nhat_ky.xoa_nhat_ky_cu(nk, giu)
        if da_xoa:
            log.info("Đã tự xóa %d lượt chat cũ hơn %d ngày.", da_xoa, giu)
    nd = tao_nhan_dien()
    app.state.agent = agent_dp.tao_tu_moi_truong()               # None nếu chưa có GEMINI_API_KEY hoặc CHATBOT_AGENT=tat
    app.state.ht = HoiThoai(nd, TuDien.tu_xlsx(FILE_XLSX), agent=app.state.agent)
    app.state.ten_mo_hinh = nd.ten
    app.state.su_co = {"khong_nhat_quan": 0, "loi_he_thong": 0, "bi_gioi_han_tan_suat": 0}
    # đối chiếu dữ liệu với manifest (lần chạy đầu: ghi nhận dữ liệu hiện tại là chuẩn)
    manifest = bao_mat.doc_manifest(FILE_TOAN_VEN)
    if manifest is None:
        try:
            bao_mat.ghi_manifest(FILE_TOAN_VEN, bao_mat.tao_manifest(FILE_XLSX, app.state.engine_hv))
            log.warning("Chưa có %s: đã ghi nhận dữ liệu hiện tại làm bản chuẩn.", FILE_TOAN_VEN)
        except OSError as e:
            log.warning("Không ghi được %s: %s", FILE_TOAN_VEN, e)
        app.state.khac_toan_ven = []
    else:
        app.state.khac_toan_ven = bao_mat.so_manifest(manifest, FILE_XLSX, app.state.engine_hv)
    app.state.an_toan = not app.state.khac_toan_ven
    if app.state.khac_toan_ven:
        log.error("DỮ LIỆU KHÁC MANIFEST, chuyển sang chế độ an toàn: %s", app.state.khac_toan_ven)
    app.state.kho = app.state.ht.kho = KhoDangKy(FILE_DANG_KY, app.state.engine_hv)    # sau bước đối chiếu manifest: từ đây số chỗ trong RAM đổi theo đăng ký
    app.state.khoa_hv, app.state.doc_lop_chon = _KHOA, _doc_lop_chon
    app.state.kho.dong_bo(app.state.engine_hv)
    yield


app = FastAPI(title="Chatbot tư vấn đăng ký học phần (BCSE, khung 152 TC)", lifespan=vong_doi)
app.add_middleware(CORSMiddleware, allow_origins=[o for o in os.environ.get("CHATBOT_CORS", "").split(",") if o],
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-Admin-Key"])


def _ten_host(gia_tri: str) -> str:
    """"Localhost:8000" -> "localhost"; "[::1]:8000" -> "::1"."""
    g = (gia_tri or "").strip().lower()
    if g.startswith("["):
        return g[1:g.find("]")] if "]" in g else g
    return g.rsplit(":", 1)[0] if g.count(":") == 1 else g


def _host_cho_phep(host: str) -> bool:
    """Chỉ nhận yêu cầu gửi tới chính máy này. Chặn kiểu tấn công DNS rebinding: trang web lạ trỏ tên miền của nó về 127.0.0.1
    để trình duyệt của bạn gọi vào máy chủ cục bộ; khi đó tiêu đề Host là tên miền lạ nên bị từ chối."""
    them = {h.strip().lower() for h in os.environ.get("CHATBOT_HOST_CHO_PHEP", "").split(",") if h.strip()}
    ten = _ten_host(host)
    if ten in ({"127.0.0.1", "localhost", "::1"} | them):
        return True
    if not CHIA_SE:
        return False
    try:                                                      # chia sẻ trong mạng: nhận mọi địa chỉ IP (IP có thể đổi khi đổi Wi-Fi) và tên của máy này.
        ipaddress.ip_address(ten)                             # Kiểu tấn công trên cần một TÊN MIỀN của kẻ xấu nên vẫn bị chặn.
        return True
    except ValueError:
        may = socket.gethostname().lower()
        return ten in {may, may + ".local"}


def _nguon_cho_phep(request: Request) -> bool:
    """Yêu cầu ghi (POST/DELETE) từ trình duyệt luôn kèm Origin. Chỉ nhận khi cùng nguồn với trang đã tải (hoặc nằm trong CHATBOT_CORS)."""
    nguon = request.headers.get("origin")
    if nguon is None:                                         # không phải trình duyệt (curl, test, script của bạn)
        return True
    cho_phep = {o.rstrip("/") for o in os.environ.get("CHATBOT_CORS", "").split(",") if o}
    return nguon.rstrip("/") in cho_phep or nguon.split("://", 1)[-1] == request.headers.get("host", "")


def _chuan_ma(ma: str) -> bytes:
    """Người dùng gõ tay mã trên máy khác: không phân biệt hoa thường, bỏ gạch nối và khoảng trắng."""
    return re.sub(r"[\s-]", "", ma).upper().encode()


def _cookie_dung() -> str:
    """Giá trị cookie suy ra từ mã (không phải chính mã), để cookie lộ ra cũng không dùng để mở trang ở trình duyệt khác bằng đường dẫn."""
    return hmac.new(MA_TRUY_CAP.encode(), b"cookie-v1", hashlib.sha256).hexdigest()


def _da_vao(request: Request) -> bool:
    if not MA_TRUY_CAP:
        return True
    ck, hd = request.cookies.get(TEN_COOKIE, ""), request.headers.get("x-ma-truy-cap", "")       # header dành cho script của bạn
    return hmac.compare_digest(ck.encode(), _cookie_dung().encode()) or hmac.compare_digest(hd.encode(), MA_TRUY_CAP.encode())


def _ip(request: Request) -> str:
    if os.environ.get("CHATBOT_TIN_PROXY") == "1":
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()[:64]
    return request.client.host if request.client else "?"


@app.middleware("http")
async def bao_ve(request: Request, call_next):
    """Chỉ nhận Host/Origin của chính máy này, giới hạn tần suất theo IP, giới hạn kích thước yêu cầu, thêm header bảo mật."""
    if not _host_cho_phep(request.headers.get("host", "")):
        return JSONResponse(status_code=421, content={"loi": "Máy chủ này chỉ nhận truy cập từ chính máy chạy nó. Muốn cho máy khác trong cùng mạng vào, khởi động bằng: python chay.py --chia-se"})
    if request.method not in ("GET", "HEAD", "OPTIONS") and not _nguon_cho_phep(request):
        return JSONResponse(status_code=403, content={"loi": "Yêu cầu từ trang web khác bị từ chối."})
    ok, cho = (_GH_CHAT if request.url.path.startswith("/chat") or request.url.path == "/vao" else _GH_CHUNG).kiem_tra(_ip(request))
    if not ok:
        giay = max(1, math.ceil(cho))
        if hasattr(request.app.state, "su_co"):
            request.app.state.su_co["bi_gioi_han_tan_suat"] += 1
        return JSONResponse(status_code=429, headers={"Retry-After": str(giay)},
                            content={"loi": "Bạn gửi hơi nhanh, đợi một chút rồi thử lại nhé.", "thu_lai_sau_giay": giay})
    if request.url.path not in _CONG_KHAI and not request.url.path.startswith("/static/") and not _da_vao(request):
        return JSONResponse(status_code=401, content={"loi": "Cần mã truy cập. Xem mã trong cửa sổ đang chạy chatbot (bấm Enter ở đó để hiện lại)."})
    dai = request.headers.get("content-length", "")
    if dai.isdigit() and int(dai) > GIOI_HAN_BODY:
        return JSONResponse(status_code=413, content={"loi": "Yêu cầu quá lớn."})
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path not in _KHONG_CSP:
        resp.headers["Content-Security-Policy"] = _CSP
    if request.url.path not in ("/sw.js",) and not request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(Exception)
async def loi_chung(request: Request, exc: Exception):
    """Không để lộ chi tiết lỗi ra ngoài; ghi đầy đủ vào nhật ký máy chủ kèm mã sự cố để tra."""
    ma = uuid.uuid4().hex[:8]
    log.error("Lỗi chưa xử lý [%s] %s %s", ma, request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"loi": "Máy chủ gặp lỗi, bạn thử lại sau ít phút.", "ma_su_co": ma})


@app.exception_handler(LoiDangKy)
async def loi_dang_ky(request: Request, exc: LoiDangKy):
    return JSONResponse(status_code=exc.ma, content={"detail": exc.loi, "lop": exc.chi_tiet})


def can_quan_tri(request: Request):
    qua_proxy = "x-forwarded-for" in request.headers or "forwarded" in request.headers
    if not bao_mat.la_quan_tri(request.client.host if request.client else None, request.headers.get("x-admin-key"), qua_proxy):
        raise HTTPException(403, "Chỉ dành cho quản trị")


app.include_router(duong_dan.router)
app.mount("/static", StaticFiles(directory=str(THU_MUC)), name="static")


@app.get("/", include_in_schema=False)
def trang_chu():
    return FileResponse(THU_MUC / "index.html")


@app.get("/quan-tri", include_in_schema=False)
def trang_quan_tri():
    return FileResponse(THU_MUC / "quan-tri.html")               # chỉ là vỏ trang; dữ liệu đòi đăng nhập bằng tài khoản quản trị


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """Phải phục vụ từ gốc "/" để phạm vi của nó là cả trang; giúp mở lại giao diện khi mất mạng."""
    return FileResponse(THU_MUC / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/suc-khoe")
def suc_khoe(request: Request):
    ag = app.state.agent
    return {"ok": True, "may_khac": not bao_mat.tu_chinh_may(request.client.host if request.client else None), "mo_hinh": app.state.ten_mo_hinh, "che_do_an_toan": not app.state.an_toan,
            "agent": ag.trang_thai() if ag else "tat", "giu_ngay": app.state.giu_ngay, "ma_hoa": app.state.ma_hoa}


@app.get("/vao")
def xem_cua(request: Request):
    return {"da_vao": _da_vao(request)}


@app.post("/vao")
def vao_cua(vao: VaoCua):
    """Đổi mã truy cập lấy cookie. JavaScript không đọc được cookie (HttpOnly), trang khác không kèm được cookie (SameSite=Strict)."""
    if MA_TRUY_CAP and not hmac.compare_digest(_chuan_ma(vao.ma), _chuan_ma(MA_TRUY_CAP)):
        raise HTTPException(403, "Mã không đúng")
    r = JSONResponse({"da_vao": True})
    if MA_TRUY_CAP:
        r.set_cookie(TEN_COOKIE, _cookie_dung(), httponly=True, samesite="strict", path="/")     # cookie phiên: đóng trình duyệt là hết
    return r


def _luu_luot(nk, phien_id, phien, cau, ph: PhanHoi, ms, nguoi_thu) -> nhat_ky.LuotChat:
    nhat_ky.luu_phien(nk, phien_id, phien.to_dict(), nguoi_thu)
    thu_tu = nk.query(nhat_ky.LuotChat).filter_by(phien_id=phien_id).count() + 1
    luot = nhat_ky.LuotChat(phien_id=phien_id, thu_tu=thu_tu, cau=cau, tra_loi=ph.noi_dung, y_dinh=ph.y_dinh,
                            do_tin_cay=ph.do_tin_cay, can_hoi_lai=ph.can_hoi_lai, chuyen_nguoi=ph.chuyen_nguoi,
                            co_giai_thich=not ph.can_hoi_lai and bool(_CO_GIAI_THICH.search(ph.noi_dung)), thoi_gian_ms=ms)
    nk.add(luot)
    nk.commit()
    return luot


def _chay_bot(phien: PhienChat, phien_id: str, viec, ten: Optional[str] = None) -> PhanHoi:
    """Chạy một bước của bot với đủ lớp chặn: chế độ an toàn, kiểm chứng độc lập kết luận "hợp lệ", và lỗi bất ngờ."""
    if not app.state.an_toan:
        return PhanHoi(bao_mat.CAU_CHE_DO_AN_TOAN, [], "che_do_an_toan", 0.0, False, True)
    phien.ten_sv = ten                                          # chỉ trong lượt này, không lưu vào phiên
    try:
        with app.state.kho.goc_nhin(app.state.engine_hv, ten), Session(app.state.engine_hv) as hv:
            ph = viec(hv)
            van_de = bao_mat.kiem_chung_lop(hv, phien.lop_chon) \
                if phien.lop_chon and bao_mat.bot_khang_dinh_hop_le(ph.noi_dung) else []
        if van_de:                                              # bot nói "hợp lệ" nhưng kiểm chứng độc lập không đồng ý: không hiển thị
            log.error("Kiểm chứng độc lập không khớp kết luận của bot: %s", van_de)
            app.state.su_co["khong_nhat_quan"] += 1
            phien.lop_chon, phien.lan_cuoi, phien.xin_gemini = [], None, None
            return PhanHoi(bao_mat.CAU_KHONG_NHAT_QUAN, [], "loi_nhat_quan", ph.do_tin_cay, False, True)
        return ph
    except Exception:                                          # lỗi bất ngờ trong bot hoặc CSDL: trả lời an toàn, không làm sập phiên
        log.exception("Lỗi khi xử lý câu trong phiên %s", phien_id)
        app.state.su_co["loi_he_thong"] += 1
        phien.cho_hoi = phien.xin_gemini = None
        return PhanHoi(CAU_LOI_NOI_BO, [], "loi_he_thong", 0.0, False, True)


def _doc_phien(p) -> PhienChat:
    try:
        return PhienChat.from_dict(bao_mat.lam_sach_trang_thai(json.loads(p.trang_thai)))
    except ValueError:
        return PhienChat()


def _doc_lop_chon(phien_id: Optional[str]) -> list:
    """Lịch đang có trong một cuộc trò chuyện, để tích sẵn trên trang đăng ký."""
    with Session(app.state.engine_nk) as nk:
        p = nk.get(nhat_ky.PhienLuu, phien_id) if phien_id and _RE_ID_PHIEN.fullmatch(phien_id) else None
        return list(_doc_phien(p).lop_chon) if p else []


def _ten_sinh_vien(request: Request) -> Optional[str]:
    nguoi = duong_dan.ai(request)
    return nguoi["ten"] if nguoi and nguoi["vai_tro"] == "sinh_vien" else None


def _dung_ra(phien_id, luot, phien, ph: PhanHoi, ms) -> ChatRa:
    return ChatRa(phien_id=phien_id, luot_id=luot.id, tra_loi=ph.noi_dung, goi_y=list(ph.goi_y or []), y_dinh=ph.y_dinh,
                  do_tin_cay=ph.do_tin_cay, can_hoi_lai=ph.can_hoi_lai, chuyen_nguoi=ph.chuyen_nguoi,
                  co_giai_thich=luot.co_giai_thich, thoi_gian_ms=round(ms, 1), the=ph.the,
                  xin_gemini=phien.xin_gemini["cau"] if phien.xin_gemini else None,
                  xin_gemini_ho_so=(phien.xin_gemini.get("ho_so") or None) if phien.xin_gemini else None,
                  xin_gemini_gan_day=(" · ".join(x["hoi"] for x in phien.xin_gemini.get("gan_day") or []) or None) if phien.xin_gemini else None)


@app.post("/chat", response_model=ChatRa)
def chat(vao: ChatVao, request: Request):
    ten_sv = _ten_sinh_vien(request)
    cau = bao_mat.lam_sach_cau(vao.cau, GIOI_HAN_CAU)
    if not cau:
        raise HTTPException(422, "Câu trống")
    cau, loai_pii = bao_mat.che_thong_tin_ca_nhan(cau)        # thông tin cá nhân không bao giờ vào bot, phiên hay nhật ký
    nguoi_thu = bao_mat.che_thong_tin_ca_nhan(bao_mat.lam_sach_cau(vao.nguoi_thu, 64))[0] or None
    if vao.phien_id and not _RE_ID_PHIEN.fullmatch(vao.phien_id):
        raise HTTPException(404, "Không tìm thấy phiên; hãy bỏ phien_id để bắt đầu phiên mới")
    with _KHOA:
        da = _DA_XU_LY.get(vao.ma_yeu_cau) if vao.ma_yeu_cau else None
        if da is not None and vao.phien_id in (None, da.phien_id):
            return da                                          # giao diện gửi lại do mất mạng: trả đúng kết quả cũ, không xử lý lần hai
        with Session(app.state.engine_nk) as nk:
            if vao.phien_id:
                p = nk.get(nhat_ky.PhienLuu, vao.phien_id)
                if p is None:
                    raise HTTPException(404, "Không tìm thấy phiên; hãy bỏ phien_id để bắt đầu phiên mới")
                phien = _doc_phien(p)
                phien_id = vao.phien_id
            else:
                phien, phien_id = PhienChat(), str(uuid.uuid4())
            t0 = time.perf_counter()
            ph = _chay_bot(phien, phien_id, lambda hv: app.state.ht.tra_loi(hv, phien, cau), ten_sv)
            if loai_pii:
                ph.noi_dung += "\n\n" + bao_mat.LOI_NHAC_THONG_TIN_CA_NHAN
            ms = (time.perf_counter() - t0) * 1000
            luot = _luu_luot(nk, phien_id, phien, cau, ph, ms, nguoi_thu)
            ra = _dung_ra(phien_id, luot, phien, ph, ms)
            if vao.ma_yeu_cau:
                _DA_XU_LY[vao.ma_yeu_cau] = ra
                while len(_DA_XU_LY) > _TOI_DA_DA_XU_LY:
                    _DA_XU_LY.popitem(last=False)
            return ra


def _luot_cuoi(nk, phien_id):
    return nk.query(nhat_ky.LuotChat.id).filter_by(phien_id=phien_id).order_by(nhat_ky.LuotChat.id.desc()).limit(1).scalar()


@app.post("/chat/gemini", response_model=Optional[ChatRa])
def chat_gemini(vao: GeminiVao, request: Request):
    """Người dùng trả lời lời xin phép gửi câu tới Gemini. Đây là đường DUY NHẤT dẫn tới Gemini.
    Máy tra bằng luật + CSDL, Gemini viết câu trả lời từ kết quả tra, máy đối chiếu lại. Bot chưa chắc ý của câu thì trước đó có thêm một lượt
    nhờ Gemini cho biết câu hỏi về việc gì.
    Câu và hồ sơ gửi đi lấy từ trạng thái phiên trên máy chủ (đã che thông tin cá nhân), không nhận từ trình duyệt; mỗi lời xin phép dùng một lần."""
    with _KHOA, Session(app.state.engine_nk) as nk:
        p = nk.get(nhat_ky.PhienLuu, vao.phien_id) if _RE_ID_PHIEN.fullmatch(vao.phien_id) else None
        if p is None:
            raise HTTPException(404, "Không có phiên này")
        dang = _DANG_HOI.get(vao.luot_id)
        if dang is not None and not vao.dong_y and _luot_cuoi(nk, vao.phien_id) == vao.luot_id:
            dang.set()                                          # "Không chờ nữa": bỏ kết quả dù Gemini trả lời sau đó
            return None
        phien = _doc_phien(p)
        xin, phien.xin_gemini = phien.xin_gemini, None
        if xin is None or _luot_cuoi(nk, vao.phien_id) != vao.luot_id:
            raise HTTPException(409, "Lời xin phép này không còn hiệu lực")
        nhat_ky.luu_phien(nk, vao.phien_id, phien.to_dict())
        nk.commit()
    if not vao.dong_y:
        return None
    ten_sv, t0 = _ten_sinh_vien(request), time.perf_counter()
    dung = _DANG_HOI[vao.luot_id] = threading.Event()
    ht = app.state.ht

    def con_hieu_luc(nk):
        p = nk.get(nhat_ky.PhienLuu, vao.phien_id)
        if dung.is_set() or p is None or _luot_cuoi(nk, vao.phien_id) != vao.luot_id:
            raise HTTPException(409, "Bạn đã thôi chờ, hoặc cuộc trò chuyện đã sang câu khác")     # kể cả khi phiên vừa bị xóa
        return p

    lich_cu = {}                                                # lịch sinh viên đang có trước câu này

    def tinh(kqa):
        """Phần đụng CSDL của một lượt: tra bằng luật rồi gom dữ liệu cho Gemini viết."""
        nonlocal phien
        de = None

        def tra(hv):
            nonlocal de
            lich_cu.update({k: copy.deepcopy(getattr(phien, k)) for k in ("lop_chon", "co_dinh", "lan_cuoi", "mon_goi_y", "uu_tien")})
            ph = ht.sau_dong_y(hv, phien, xin, kqa)
            de = ht.chuan_bi_viet(hv, phien, xin, kqa, ph)
            return ph
        with _KHOA, Session(app.state.engine_nk) as nk:
            phien = _doc_phien(con_hieu_luc(nk))
            ph = _chay_bot(phien, vao.phien_id, tra, ten_sv)
        return ph, (None if ph.y_dinh in ("loi_he_thong", "loi_nhat_quan", "che_do_an_toan") else de)

    try:
        ph, _, cach = ht.hoi_va_viet(xin, tinh, dung)            # gọi mạng NGOÀI khóa: Gemini chậm không làm người khác phải chờ
        lich = ph.thong_tin.get("lich_gemini") if cach == "viet" else None
        if lich:                                                # lịch của Gemini chỉ thay lịch đang có khi sinh viên bấm "Dùng lịch này"
            with _KHOA, app.state.kho.goc_nhin(app.state.engine_hv, ten_sv), Session(app.state.engine_hv) as hv:
                van_de = bao_mat.kiem_chung_lop(hv, lich)       # kiểm chứng độc lập bằng SQL riêng trước khi hiện "không trùng lịch"
            if van_de:
                log.error("Lịch của Gemini không qua kiểm chứng độc lập: %s", van_de)
                app.state.su_co["khong_nhat_quan"] += 1
                ph = PhanHoi("Lịch Gemini đề xuất không qua được bước kiểm tra nên mình không hiển thị. Bạn thử hỏi lại nhé.", ph.goi_y[2:], "loi_nhat_quan")
            else:
                phien.__dict__.update(lich_cu)
                phien.lich_cho, phien.moi_dk = lich, bool(lich)
        if cach == "viet" and phien.gan_day:
            phien.gan_day[-1] = {**phien.gan_day[-1], "dap": ph.noi_dung[:700]}      # câu sau hỏi tiếp thì hiểu theo câu Gemini vừa trả lời
        if cach == "loi" and ht.agent.trang_thai() == "bat":
            phien.xin_gemini = dict(xin)                        # cho bấm gửi lại; vẫn phải bấm đồng ý lần nữa mới gửi
        with _KHOA, Session(app.state.engine_nk) as nk:
            con_hieu_luc(nk)
            ms = (time.perf_counter() - t0) * 1000
            return _dung_ra(vao.phien_id, _luu_luot(nk, vao.phien_id, phien, CAU_DONG_Y, ph, ms, None), phien, ph, ms)
    finally:
        _DANG_HOI.pop(vao.luot_id, None)


@app.post("/phan-hoi")
def phan_hoi(vao: PhanHoiVao):
    with Session(app.state.engine_nk) as nk:
        l = nk.get(nhat_ky.LuotChat, vao.luot_id)
        if l is None:
            raise HTTPException(404, "Không có lượt này")
        if vao.huu_ich is not None:
            l.huu_ich = vao.huu_ich
        if vao.hieu_giai_thich is not None:
            l.hieu_giai_thich = vao.hieu_giai_thich
        nk.commit()
    return {"ok": True}


@app.post("/phien/{phien_id}/ket-thuc")
def ket_thuc(phien_id: str, vao: KetThucVao):
    with Session(app.state.engine_nk) as nk:
        p = nk.get(nhat_ky.PhienLuu, phien_id) if _RE_ID_PHIEN.fullmatch(phien_id) else None
        if p is None:
            raise HTTPException(404, "Không có phiên này")
        p.ket_qua, p.ghi_chu = vao.ket_qua, bao_mat.che_thong_tin_ca_nhan(vao.ghi_chu or "")[0] or None
        nk.commit()
    return {"ok": True}


@app.get("/phien/{phien_id}")
def xem_phien(phien_id: str):
    with Session(app.state.engine_nk) as nk:
        p = nk.get(nhat_ky.PhienLuu, phien_id) if _RE_ID_PHIEN.fullmatch(phien_id) else None
        if p is None:
            raise HTTPException(404, "Không có phiên này")
        luot = nk.query(nhat_ky.LuotChat).filter_by(phien_id=phien_id).order_by(nhat_ky.LuotChat.thu_tu).all()
        try:
            nho = bao_mat.lam_sach_trang_thai(json.loads(p.trang_thai))
            nho["tranh"] = viet_gio(nho["tranh"]) or None          # chữ cho người dùng đọc, ví dụ "sáng thứ 2"
        except ValueError:
            nho = {}
        return {"phien_id": p.id, "ket_qua": p.ket_qua, "bot_dang_nho": nho,
                "lich_su": [{"luot_id": l.id, "cau": l.cau, "tra_loi": l.tra_loi, "y_dinh": l.y_dinh,
                             "do_tin_cay": l.do_tin_cay, "huu_ich": l.huu_ich} for l in luot]}


@app.delete("/phien/{phien_id}")
def xoa_phien(phien_id: str):
    """Người dùng tự xóa cuộc trò chuyện của mình: lượt chat, trạng thái phiên và kết quả đã lưu đệm trong RAM."""
    with _KHOA:
        with Session(app.state.engine_nk) as nk:
            if not _RE_ID_PHIEN.fullmatch(phien_id) or nk.get(nhat_ky.PhienLuu, phien_id) is None:
                raise HTTPException(404, "Không có phiên này")
            n = nk.query(nhat_ky.LuotChat).filter_by(phien_id=phien_id).delete()
            nk.query(nhat_ky.PhienLuu).filter_by(id=phien_id).delete()
            nk.commit()
        for k in [k for k, v in _DA_XU_LY.items() if v.phien_id == phien_id]:
            del _DA_XU_LY[k]
    return {"ok": True, "da_xoa_luot": n}


# ------------------------------------------------------------ chỉ dành cho quản trị
@app.get("/thong-ke", dependencies=[Depends(can_quan_tri)])
def thong_ke():
    with Session(app.state.engine_nk) as nk:
        return nhat_ky.thong_ke(nk)


@app.get("/quan-tri/toan-ven", dependencies=[Depends(can_quan_tri)])
def toan_ven():
    return {"che_do_an_toan": not app.state.an_toan, "khac_biet": app.state.khac_toan_ven, "su_co": app.state.su_co}


@app.get("/quan-tri/agent", dependencies=[Depends(can_quan_tri)])
def trang_thai_agent():
    ag = app.state.agent
    return {"bat": ag is not None, **(ag.thong_ke() if ag else {})}          # không bao giờ có khóa API trong kết quả


def _an_cong_thuc(v):
    """Ô CSV bắt đầu bằng = + - @ bị Excel hiểu là công thức; thêm dấu ' phía trước (chống CSV injection khi quản trị mở bằng Excel)."""
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


@app.get("/xuat-log", response_class=PlainTextResponse, dependencies=[Depends(can_quan_tri)])
def xuat_log():
    with Session(app.state.engine_nk) as nk:
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["luot_id", "phien_id", "cau", "y_dinh_bot", "do_tin_cay", "can_hoi_lai", "huu_ich", "y_dinh_dung"])
        for l in nk.query(nhat_ky.LuotChat).order_by(nhat_ky.LuotChat.id):
            if l.cau == CAU_DONG_Y:                             # dấu vết đồng ý, không phải câu hỏi để huấn luyện
                continue
            w.writerow([l.id, l.phien_id, _an_cong_thuc(l.cau), l.y_dinh, round(l.do_tin_cay or 0, 3), int(l.can_hoi_lai), l.huu_ich,
                        l.y_dinh_dung or ""])
        return "﻿" + out.getvalue()      # BOM để Excel mở đúng tiếng Việt
