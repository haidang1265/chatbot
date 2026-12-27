import csv
from pathlib import Path

import numpy as np
import pytest

from backend.hieu_cau import nhan_dien
from backend.hieu_cau.nhan_dien import CAN_HOI_LAI, NhanDien, tao_nhan_dien

GOC = Path(__file__).resolve().parents[1]


class Gia(NhanDien):
    """Mô hình giả trả về xác suất cố định, để thử riêng logic ngưỡng."""
    def __init__(self, p, nguong=0.8):
        super().__init__(["a", "b", "c"], nguong, "gia")
        self.p = np.array(p)

    def xac_suat(self, cau):
        return self.p


def test_tin_cay_cao_thi_tra_loi_ngay():
    kq = Gia([0.9, 0.06, 0.04]).du_doan("abc")
    assert (kq.y_dinh, kq.can_hoi_lai) == ("a", False) and kq.top[0][0] == "a" and len(kq.top) == 3


def test_tin_cay_thap_thi_hoi_lai_nhung_van_biet_nghieng_ve_dau():
    kq = Gia([0.5, 0.4, 0.1]).du_doan("abc")
    assert kq.can_hoi_lai and kq.y_dinh == CAN_HOI_LAI and kq.y_dinh_tot_nhat == "a"


def test_ngu_canh_ha_nguong_chi_khi_dung_y_dinh_dang_cho():
    m = Gia([0.55, 0.40, 0.05])                                     # 0.55 >= 0.8*0.6=0.48
    assert m.du_doan("x").can_hoi_lai
    assert not m.du_doan("x", mong_doi={"a"}).can_hoi_lai
    assert m.du_doan("x", mong_doi={"b"}).can_hoi_lai               # chờ ý định khác thì không hạ ngưỡng
    assert Gia([0.40, 0.35, 0.25]).du_doan("x", mong_doi={"a"}).can_hoi_lai   # vẫn quá thấp


def test_cau_rong_khong_doan():
    kq = Gia([1, 0, 0]).du_doan("   ")
    assert kq.can_hoi_lai and kq.do_tin_cay == 0


def test_dict_cho_api():
    d = Gia([0.9, 0.06, 0.04]).du_doan("abc").dict()
    assert d["y_dinh"] == "a" and d["mo_hinh"] == "gia" and len(d["top"]) == 3


def test_khong_co_mo_hinh_thi_bao_loi_ro_rang(tmp_path):
    with pytest.raises(FileNotFoundError):
        tao_nhan_dien("auto", thu_muc_phobert=tmp_path / "khong_co", duong_tfidf=tmp_path / "khong_co.joblib")
    with pytest.raises(FileNotFoundError):
        tao_nhan_dien("phobert", thu_muc_phobert=tmp_path / "khong_co")


def test_tfidf_that_tu_csv(tmp_path):
    pytest.importorskip("sklearn")
    import joblib
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    csv_path = GOC / "nlu" / "y_dinh.csv"
    if not csv_path.exists():
        pytest.skip("không có nlu/y_dinh.csv")
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        r = [x for x in csv.DictReader(f) if x["tap"] == "train"]
    mh = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
                       LogisticRegression(max_iter=2000, C=10))
    mh.fit([x["cau"].lower() for x in r], [x["y_dinh"] for x in r])
    joblib.dump(mh, tmp_path / "m.joblib")
    nd = tao_nhan_dien("tfidf", duong_tfidf=tmp_path / "m.joblib")
    assert nd.ten == "tfidf" and len(nd.nhan) == 13
    kq = nd.du_doan("xếp thời khóa biểu giúp mình")
    assert kq.y_dinh_tot_nhat == "xep_thoi_khoa_bieu"
    assert nd.du_doan("mình rớt giải tích 1").y_dinh_tot_nhat == "khai_bao_mon_chua_dat"
