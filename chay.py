"""Khởi động chatbot với đủ lớp bảo vệ: mật khẩu nhật ký và mã truy cập. Dùng:  python chay.py

  1. Hỏi mật khẩu nhật ký (lần đầu: đặt mật khẩu và mã hóa luôn dữ liệu cũ).
  2. Tạo mã truy cập ngẫu nhiên, khởi động máy chủ chỉ nghe 127.0.0.1, rồi mở trình duyệt bằng đường dẫn có mã.
  3. Máy chủ dừng bất ngờ thì tự chạy lại với cùng mật khẩu và mã, không hỏi lại. Dừng hẳn: Ctrl+C.

Tùy chọn: --cong 8000   --khong-mo (không tự mở trình duyệt)
Mật khẩu và mã chỉ nằm trong RAM (truyền cho máy chủ qua biến môi trường của tiến trình), không ghi vào file hay may_chu.log.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import getpass
import importlib.util
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from backend.an_toan import mat_ma
from backend.an_toan import nhat_ky

GOC = Path(__file__).resolve().parent
FILE_LOG = GOC / "may_chu.log"
CHET_NHANH_TOI_DA = 5                               # chết liên tiếp trước khi kịp sẵn sàng: chạy lại nữa cũng vô ích
DAU_SAN_SANG = "Application startup complete"


def _ten_co_san(khoi) -> set:
    """Các tên một module định nghĩa ở mức ngoài cùng (kể cả trong if/try)."""
    ten = set()
    for n in khoi:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            ten.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            ten |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.For, ast.With)):
            ten |= {x.id for x in ast.walk(n) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}
        for phan in ("body", "orelse", "finalbody"):
            if isinstance(n, (ast.If, ast.Try, ast.With, ast.For)):
                ten |= _ten_co_san(getattr(n, phan, []))
        for h in getattr(n, "handlers", []):
            ten |= _ten_co_san(h.body)
    return ten


def file_lech_ban(goc: Path = GOC, dau: str = "backend.api") -> list:
    """Soi mã nguồn (không chạy): từ backend/api.py lần theo các file .py của dự án, tìm tên được dùng mà file kia không có.
    Bắt lỗi hay gặp khi giải nén thiếu gói: file mới gọi hàm chưa có trong file cũ."""
    cay, loi, cho, xong = {}, [], [dau], set()
    duong = lambda m: goc.joinpath(*m.split(".")).with_suffix(".py")
    ten = lambda m: m.split(".")[-1] + ".py"
    cua_du_an = lambda m: m.split(".")[0] == "backend"

    def doc(m):
        if m not in cay:
            cay[m] = ast.parse(duong(m).read_text(encoding="utf-8-sig"))
        return cay[m]
    while cho:
        m = cho.pop()
        if m in xong:
            continue
        xong.add(m)
        if not duong(m).exists():
            loi.append(f"thiếu file {duong(m).relative_to(goc).as_posix()}")
            continue
        for n in doc(m).body:                      # chỉ xét import bắt buộc ở đầu file; thư viện tùy chọn (torch) nằm trong hàm hoặc try
            ds = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) and n.module else []
            for x in {d.split(".")[0] for d in ds}:
                if x != "__future__" and not cua_du_an(x) and importlib.util.find_spec(x) is None:
                    loi.append(f"thiếu thư viện {x} ({ten(m)} cần)")
        biet_danh = {}
        for n in ast.walk(doc(m)):
            if not (isinstance(n, ast.ImportFrom) and n.module and cua_du_an(n.module)):
                continue
            if duong(n.module).exists():                               # from backend.tu_van.luat import kiem_tra
                cho.append(n.module)
                co = _ten_co_san(doc(n.module).body)
                loi += [f"{ten(n.module)} là bản cũ (thiếu {a.name}, {ten(m)} cần)" for a in n.names if a.name != "*" and a.name not in co]
            else:                                                      # from backend.an_toan import bao_mat
                for a in n.names:
                    cho.append(f"{n.module}.{a.name}")
                    biet_danh[a.asname or a.name] = f"{n.module}.{a.name}"
        for n in ast.walk(doc(m)):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in biet_danh:
                kia = biet_danh[n.value.id]
                if duong(kia).exists() and n.attr not in _ten_co_san(doc(kia).body):
                    loi.append(f"{ten(kia)} là bản cũ (thiếu {n.attr}, {ten(m)} cần)")
    return sorted(set(loi))


def lay_mat_khau(url_db: str, hoi=getpass.getpass, toi_da: int = 3) -> str:
    """Trả mật khẩu đã kiểm tra đúng; lần đầu thì đặt mật khẩu và mã hóa dữ liệu cũ. Ném LoiMatKhau nếu sai quá số lần."""
    engine = nhat_ky.tao_engine(url_db, cho_phep_khoa=True)
    try:
        co_san = os.environ.get("CHATBOT_MAT_KHAU")
        if co_san:
            mat_ma.mo_khoa(engine, co_san)
            return co_san
        if not mat_ma.da_ma_hoa(engine):
            print("Nhật ký hội thoại chưa được mã hóa. Hãy đặt mật khẩu.\n"
                  "LƯU Ý: quên mật khẩu là mất nội dung hội thoại đã lưu, không khôi phục được.")
            mk = mat_ma.hoi_mat_khau_moi(hoi)
            mat_ma.mo_khoa(engine, mk)
            print("Đã mã hóa nhật ký.")
            return mk
        for lan in range(1, toi_da + 1):
            mk = hoi("Mật khẩu nhật ký: ")
            try:
                mat_ma.mo_khoa(engine, mk)
                return mk
            except mat_ma.LoiMatKhau as e:
                print(f"{e} (lần {lan}/{toi_da})")
        raise mat_ma.LoiMatKhau("Sai mật khẩu quá số lần cho phép.")
    finally:
        engine.dispose()


def cong_ban(cong: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", cong)) == 0


def _ghi(f, dong: str) -> None:
    print(dong, flush=True)
    f.write(dong + "\n")
    f.flush()


def _cho_san_sang(cong: int, tt: subprocess.Popen, giay: float = 90) -> bool:
    mo = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # máy có đặt proxy cũng không đi vòng
    het = time.monotonic() + giay
    while time.monotonic() < het and tt.poll() is None:
        try:
            if mo.open(f"http://127.0.0.1:{cong}/suc-khoe", timeout=2).status == 200:
                return True
        except OSError:
            time.sleep(0.4)
    return False


def chay(cong: int, mat_khau: str, ma: str, mo_trang: bool, nghi: float = 3.0, lenh=None) -> int:
    env = {**os.environ, "CHATBOT_MAT_KHAU": mat_khau, "CHATBOT_MA_TRUY_CAP": ma, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    lenh = lenh or [sys.executable, "-m", "uvicorn", "backend.api:app", "--host", "127.0.0.1", "--port", str(cong), "--no-access-log"]
    duong_dan = f"http://127.0.0.1:{cong}/#ma={ma}"

    def bao_san_sang(tt):
        if _cho_san_sang(cong, tt):
            print(f"\nTrợ lý đã sẵn sàng. Mở bằng đường dẫn này (chỉ in ra màn hình, không ghi vào nhật ký):\n  {duong_dan}\n", flush=True)
            if mo_trang:
                webbrowser.open(duong_dan)

    chet_nhanh, lan = 0, 0
    with open(FILE_LOG, "a", encoding="utf-8") as f:
        while True:
            lan += 1
            _ghi(f, f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] Khởi động máy chủ (lần {lan})")
            tt = subprocess.Popen(lenh, cwd=GOC, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                  encoding="utf-8", errors="replace")
            if lan == 1:
                threading.Thread(target=bao_san_sang, args=(tt,), daemon=True).start()
            san_sang = False
            try:
                for dong in tt.stdout:
                    san_sang = san_sang or DAU_SAN_SANG in dong
                    _ghi(f, dong.rstrip("\n"))
                tt.wait()
            except KeyboardInterrupt:
                tt.terminate()
                try:
                    tt.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    tt.kill()
                _ghi(f, "Đã dừng theo yêu cầu.")
                return 0
            chet_nhanh = 0 if san_sang else chet_nhanh + 1
            _ghi(f, f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] Máy chủ đã dừng (mã {tt.returncode}).")
            if chet_nhanh >= CHET_NHANH_TOI_DA or (lan == 1 and not san_sang):
                _ghi(f, "Máy chủ chưa kịp sẵn sàng đã dừng. Xem dòng lỗi cuối ở trên, sửa rồi chạy lại.")
                return 1
            time.sleep(nghi)


def main(argv=None) -> int:
    for luong in (sys.stdout, sys.stderr):
        if hasattr(luong, "reconfigure"):
            luong.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Khởi động chatbot với đủ lớp bảo vệ.")
    p.add_argument("--cong", type=int, default=8000)
    p.add_argument("--khong-mo", action="store_true", help="không tự mở trình duyệt")
    a = p.parse_args(argv)
    os.chdir(GOC)
    lech = file_lech_ban()
    if lech:
        print("Các file trong thư mục không cùng một bản nên chatbot không chạy được:\n- " + "\n- ".join(lech)
              + "\nHãy giải nén lại gói mã đầy đủ mới nhất, đè lên thư mục này.")
        return 1
    if cong_ban(a.cong):
        print(f"Cổng {a.cong} đang có chương trình khác dùng (có thể chatbot đang chạy sẵn). Tắt nó, hoặc thêm --cong 8001.")
        return 1
    try:
        mk = lay_mat_khau(os.environ.get("CHATBOT_LOG_DB", "sqlite:///nhat_ky.db"))
    except mat_ma.LoiMatKhau as e:
        print(e)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nĐã hủy.")
        return 1
    print("Gemini: " + ("có khóa; chỉ gửi khi người dùng bấm đồng ý từng câu." if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
                        else "chưa đặt GEMINI_API_KEY nên không dùng."))
    try:
        return chay(a.cong, mk, secrets.token_urlsafe(32), not a.khong_mo)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
