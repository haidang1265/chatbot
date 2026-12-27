"""Nhận diện ý định: MỘT điểm vào duy nhất cho backend, thay mô hình thế nào cũng không phải sửa nơi gọi.

    nd = tao_nhan_dien()                       # tự chọn: PhoBERT nếu có thư mục mô hình, không thì TF-IDF
    kq = nd.du_doan("xếp thời khóa biểu giúp mình")
    kq.y_dinh          -> 'xep_thoi_khoa_bieu'  hoặc 'CAN_HOI_LAI' khi mô hình không chắc
    kq.do_tin_cay      -> 0.91
    kq.can_hoi_lai     -> False

Hai mô hình:
  - "phobert": thư mục nlu/phobert_y_dinh tải về từ Colab (cần torch, transformers, pyvi; ~1,5 GB RAM).
  - "tfidf"  : nlu/co_so.joblib (chạy mọi máy, độ chính xác thấp hơn ~10 điểm). Dùng khi phát triển trên máy yếu.
Chọn bằng tham số `loai` hoặc biến môi trường CHATBOT_NLU=phobert|tfidf.

Hạ ngưỡng theo ngữ cảnh: khi bot vừa hỏi một thông tin (ví dụ "Bạn học khóa mấy?") thì truyền
`mong_doi={"khai_bao_thong_tin"}`; nếu mô hình đoán đúng ý định đang chờ, ngưỡng chỉ còn 60%.
"""
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

import numpy as np

GOC = Path(__file__).resolve().parents[2]
THU_MUC_PHOBERT = GOC / "nlu" / "phobert_y_dinh"
DUONG_TFIDF = GOC / "nlu" / "co_so.joblib"
CAN_HOI_LAI = "CAN_HOI_LAI"
HE_SO_NGU_CANH = 0.6
NGUONG_TFIDF = 0.40               # hiệu chỉnh trên tập test của co_so.py (hỏi lại ~12%, đúng ~81% khi trả lời)


@dataclass
class KetQuaYDinh:
    y_dinh: str                                   # ý định cuối cùng, hoặc CAN_HOI_LAI
    y_dinh_tot_nhat: str                          # ý định mô hình nghiêng về nhất (kể cả khi hỏi lại)
    do_tin_cay: float
    top: List[Tuple[str, float]] = field(default_factory=list)       # 3 ý định cao nhất
    mo_hinh: str = ""

    @property
    def can_hoi_lai(self) -> bool:
        return self.y_dinh == CAN_HOI_LAI

    def dict(self) -> dict:
        return {"y_dinh": self.y_dinh, "y_dinh_tot_nhat": self.y_dinh_tot_nhat,
                "do_tin_cay": round(self.do_tin_cay, 3), "top": [(a, round(b, 3)) for a, b in self.top],
                "mo_hinh": self.mo_hinh}


log = logging.getLogger("chatbot.nlu")


class NhanDien:
    """Lớp chung: nhận một "bộ xác suất" (xac_suat(cau) -> mảng theo thứ tự `nhan`) và quyết định có hỏi lại không."""

    def __init__(self, nhan: Sequence[str], nguong: float, ten: str):
        self.nhan = list(nhan)
        self.nguong = float(nguong)
        self.ten = ten

    def xac_suat(self, cau: str) -> np.ndarray:           # lớp con cài đặt
        raise NotImplementedError

    def du_doan(self, cau: str, mong_doi: Optional[Iterable[str]] = None) -> KetQuaYDinh:
        cau = (cau or "").strip()
        if not cau:                                       # câu rỗng: không đoán
            return KetQuaYDinh(CAN_HOI_LAI, CAN_HOI_LAI, 0.0, [], self.ten)
        p = np.asarray(self.xac_suat(cau), dtype=float)
        thu_tu = np.argsort(-p)
        tot = self.nhan[int(thu_tu[0])]
        do_tin = float(p[thu_tu[0]])
        nguong = self.nguong * (HE_SO_NGU_CANH if mong_doi is not None and tot in set(mong_doi) else 1.0)
        top = [(self.nhan[int(i)], float(p[i])) for i in thu_tu[:3]]
        return KetQuaYDinh(tot if do_tin >= nguong else CAN_HOI_LAI, tot, do_tin, top, self.ten)


class NhanDienTfidf(NhanDien):
    def __init__(self, duong_dan: Path = DUONG_TFIDF, nguong: float = NGUONG_TFIDF):
        import joblib
        self.mo_hinh = joblib.load(duong_dan)
        super().__init__(self.mo_hinh.classes_, nguong, "tfidf")

    def xac_suat(self, cau: str) -> np.ndarray:
        return self.mo_hinh.predict_proba([cau.lower()])[0]


class NhanDienPhoBERT(NhanDien):
    def __init__(self, thu_muc: Path = THU_MUC_PHOBERT):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")        # mô hình đã nằm sẵn trong thư mục: không bao giờ thử tải qua mạng
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        import torch                                       # nhập muộn: máy không cài torch vẫn dùng được TF-IDF
        from pyvi import ViTokenizer
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        thu_muc = Path(thu_muc)
        cau_hinh = json.loads((thu_muc / "cau_hinh.json").read_text(encoding="utf-8"))
        self._torch, self._tach = torch, ViTokenizer.tokenize
        self._max_len = int(cau_hinh.get("max_length", 48))
        self._tok = AutoTokenizer.from_pretrained(str(thu_muc))
        self._mo_hinh = AutoModelForSequenceClassification.from_pretrained(str(thu_muc)).eval()
        super().__init__(cau_hinh["nhan"], cau_hinh["nguong"], "phobert")

    def xac_suat(self, cau: str) -> np.ndarray:
        torch = self._torch
        x = self._tok(self._tach(cau.lower()), truncation=True, max_length=self._max_len, return_tensors="pt")
        with torch.no_grad():
            return torch.softmax(self._mo_hinh(**x).logits, dim=-1)[0].numpy()


def tao_nhan_dien(loai: Optional[str] = None, thu_muc_phobert: Path = THU_MUC_PHOBERT,
                  duong_tfidf: Path = DUONG_TFIDF) -> NhanDien:
    """loai: 'phobert' | 'tfidf' | None/'auto' (mặc định; đọc thêm biến môi trường CHATBOT_NLU)."""
    loai = (loai or os.environ.get("CHATBOT_NLU") or "auto").lower()
    if loai in ("phobert", "auto") and (Path(thu_muc_phobert) / "cau_hinh.json").exists():
        try:
            return NhanDienPhoBERT(thu_muc_phobert)
        except ImportError as e:
            if loai == "phobert":
                raise RuntimeError(f"Thiếu thư viện cho PhoBERT: {e}. Cài: pip install torch transformers pyvi") from e
            log.warning("Thiếu thư viện cho PhoBERT (%s): dùng TF-IDF thay thế.", e)
        except Exception as e:                              # file mô hình hỏng, thiếu RAM...: chế độ auto vẫn phải chạy được
            if loai == "phobert":
                raise
            log.warning("Không nạp được PhoBERT (%s: %s): dùng TF-IDF thay thế.", type(e).__name__, e)
    elif loai == "phobert":
        raise FileNotFoundError(f"Không thấy mô hình PhoBERT ở {thu_muc_phobert}")
    if Path(duong_tfidf).exists():
        return NhanDienTfidf(duong_tfidf)
    raise FileNotFoundError("Không có mô hình nào: thiếu cả nlu/phobert_y_dinh và nlu/co_so.joblib (chạy nlu/co_so.py).")
