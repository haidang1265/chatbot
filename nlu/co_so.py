"""Mô hình cơ sở (baseline): TF-IDF ký tự + Logistic Regression. Chạy nhanh trên máy yếu, không cần GPU.

Chạy:  python nlu/co_so.py
In độ chính xác trên tập kiểm tra (chia theo mẫu câu), khoảng tin cậy 95%, độ nhớ lại theo từng ý định
và các cặp ý định hay bị nhầm nhau. Lưu mô hình vào co_so.joblib.
"""
import csv
import math
import sys
import time
from collections import Counter
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

DIR = Path(__file__).parent
sys.stdout.reconfigure(encoding="utf-8")


def doc(tap):
    with open(DIR / "y_dinh.csv", encoding="utf-8-sig", newline="") as f:
        r = [x for x in csv.DictReader(f) if x["tap"] == tap]
    return [x["cau"].lower() for x in r], [x["y_dinh"] for x in r]


def khoang_tin_cay(dung, n, z=1.96):
    """Khoảng tin cậy Wilson 95% cho tỉ lệ."""
    p = dung / n
    mau = 1 + z * z / n
    tam = (p + z * z / (2 * n)) / mau
    bien = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / mau
    return tam - bien, tam + bien


if __name__ == "__main__":
    xtr, ytr = doc("train")
    xte, yte = doc("test")
    mo_hinh = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
                            LogisticRegression(max_iter=2000, C=10))
    t0 = time.time()
    mo_hinh.fit(xtr, ytr)
    t_train = time.time() - t0
    t0 = time.time()
    du_doan = mo_hinh.predict(xte)
    t_du_doan = (time.time() - t0) / len(xte) * 1000
    dung = sum(a == b for a, b in zip(du_doan, yte))
    lo, hi = khoang_tin_cay(dung, len(yte))
    print(f"Train {len(xtr)} câu | Test {len(xte)} câu | huấn luyện {t_train:.1f}s | dự đoán {t_du_doan:.2f} ms/câu")
    print(f"Độ chính xác: {dung / len(yte):.1%}  (khoảng tin cậy 95%: {lo:.1%} – {hi:.1%})\n")
    print("Độ nhớ lại theo ý định:")
    tong, dung_y = Counter(yte), Counter(a for a, b in zip(yte, du_doan) if a == b)
    for y in sorted(tong):
        print(f"  {y:<24} {dung_y[y]}/{tong[y]}  {dung_y[y] / tong[y]:.0%}")
    nham = Counter((a, b) for a, b in zip(yte, du_doan) if a != b)
    print("\nCác cặp hay bị nhầm (thật -> đoán):")
    for (a, b), n in nham.most_common(8):
        print(f"  {a} -> {b}: {n}")
    sai = [(x, a, b) for x, a, b in zip(xte, yte, du_doan) if a != b]
    print(f"\nMột số câu sai ({len(sai)} câu):")
    for x, a, b in sai[:12]:
        print(f"  “{x}”  thật: {a} | đoán: {b}")
    joblib.dump(mo_hinh, DIR / "co_so.joblib")
