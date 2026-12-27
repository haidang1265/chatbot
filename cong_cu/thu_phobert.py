"""Kiểm tra PhoBERT sau khi cài. Chạy trong thư mục dự án:  python -m cong_cu.thu_phobert
Chỉ đọc, không sửa gì. In ra: thư viện, RAM, thời gian mỗi câu, độ chính xác so với TF-IDF trên 308 câu kiểm tra."""
import csv, ctypes, importlib, os, platform, sys, time
from pathlib import Path
sys.path.insert(0, os.getcwd())
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass
WIN = platform.system() == "Windows"

def ram_may():                                   # (tổng, còn trống) tính bằng GB
    if WIN:
        class M(ctypes.Structure):
            _fields_ = [("dai", ctypes.c_ulong), ("tai", ctypes.c_ulong)] + [(f"x{i}", ctypes.c_ulonglong) for i in range(7)]
        m = M(); m.dai = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)); return m.x0 / 2**30, m.x1 / 2**30
    d = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}; return d["MemTotal"] / 2**20, d["MemAvailable"] / 2**20

def ram_dinh():                                  # RAM cao nhất chương trình này đã dùng, GB
    if WIN:
        class P(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("loi", ctypes.c_ulong)] + [(f"x{i}", ctypes.c_size_t) for i in range(8)]
        k = ctypes.windll.kernel32; k.GetCurrentProcess.restype = ctypes.c_void_p; k.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        p = P(); p.cb = ctypes.sizeof(P); k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(p), p.cb); return p.x0 / 2**30
    import resource; return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20

def dung(t): print("\n=> CHƯA ĐƯỢC: " + t); sys.exit(1)

print(f"[1] Python {platform.python_version()} | {platform.system()} | {sys.executable}")
tong, trong = ram_may(); print(f"    RAM: {tong:.1f} GB, đang trống {trong:.1f} GB")
if trong < 1.6: print("    CHÚ Ý: RAM trống dưới 1,6 GB, máy có thể rất chậm. Nên đóng bớt trình duyệt và ứng dụng khác.")
for ten in ("torch", "transformers", "pyvi", "sklearn"):
    try: m = importlib.import_module(ten); print(f"    {ten:13} {getattr(m, '__version__', 'có')}")
    except ModuleNotFoundError as e: dung(f"thiếu thư viện {e.name}. Chạy lại lệnh pip install.")
    except OSError as e: dung(f"{ten} đã cài nhưng Windows không nạp được ({e}).\n   Thường do thiếu Microsoft Visual C++ Redistributable (x64).")
from backend.hieu_cau import nhan_dien
D = nhan_dien.THU_MUC_PHOBERT
print(f"[2] Mô hình: {D}")
for f in ("cau_hinh.json", "config.json", "vocab.txt", "bpe.codes"):
    if not (D / f).exists(): dung(f"thiếu file {f} trong thư mục mô hình. Tải lại thư mục phobert_y_dinh từ Google Drive.")
if not any((D / f).exists() for f in ("model.safetensors", "pytorch_model.bin")): dung("thiếu file trọng số model.safetensors (khoảng 540 MB).")
t = time.perf_counter()
try: nd = nhan_dien.NhanDienPhoBERT(D)
except Exception as e: dung(f"không nạp được mô hình: {type(e).__name__}: {e}")
print(f"    Nạp xong sau {time.perf_counter() - t:.1f} giây | ngưỡng tin cậy {nd.nguong}")
print("[3] Thử vài câu")
for c in ("xếp thời khóa biểu giúp mình", "mình rớt giải tích 1", "ky nay minh nen hoc gi"):
    k = nd.du_doan(c); print(f"    {c:32} -> {k.y_dinh_tot_nhat} ({k.do_tin_cay:.0%})")
tep = next((p for p in (Path("nlu/y_dinh.csv"),) if p.exists()), None)
kem = False
if tep:
    ds = [r for r in csv.DictReader(open(tep, encoding="utf-8-sig")) if r.get("tap") == "test"]
    def cham(m):
        dung_, hoi, sai, tg = 0, 0, 0, []
        dat = 0
        for r in ds:
            t = time.perf_counter(); k = m.du_doan(r["cau"]); tg.append((time.perf_counter() - t) * 1000)
            dung_ += str(k.y_dinh_tot_nhat) == r["y_dinh"]; hoi += k.can_hoi_lai; dat += str(k.y_dinh) == r["y_dinh"]
        tg.sort(); n = len(ds); return dung_ / n, dat / n, hoi / n, 1 - dat / n - hoi / n, tg[n // 2], tg[int(.95 * n)], tg[-1]
    kq = {}
    print(f"[4] {len(ds)} câu kiểm tra\n    {'':9}{'chính xác':>11}{'| có ngưỡng: đúng':>19}{'hỏi lại':>9}{'sai':>8}{'| ms/câu: trung vị':>20}{'p95':>8}{'lớn nhất':>10}")
    for ten, m in (("PhoBERT", nd), ("TF-IDF", nhan_dien.NhanDienTfidf() if nhan_dien.DUONG_TFIDF.exists() else None)):
        if m: a = cham(m); kq[ten] = a[0]; print(f"    {ten:9}{a[0]:>11.1%}{a[1]:>19.1%}{a[2]:>9.1%}{a[3]:>8.1%}{a[4]:>20.1f}{a[5]:>8.1f}{a[6]:>10.1f}")
    kem = kq["PhoBERT"] < kq.get("TF-IDF", 0)
else: print("[4] Không thấy y_dinh.csv nên bỏ qua phần đo độ chính xác.")
print(f"[5] RAM cao nhất chương trình này đã dùng: {ram_dinh():.2f} GB")
if kem: dung("mô hình nạp được nhưng đoán kém hơn TF-IDF, có thể thư mục mô hình không đúng bản đã huấn luyện. Gửi lại kết quả này để kiểm tra.")
print("\n=> PhoBERT DÙNG ĐƯỢC. Chạy lại chatbot là bot tự dùng PhoBERT.")
