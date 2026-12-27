"""Cấu hình chung cho pytest: các test KHÔNG BAO GIỜ được gọi Gemini thật (tốn hạn mức, chậm, kết quả không lặp lại được, và gửi câu thử ra ngoài).

Dù trên máy bạn đã đặt GEMINI_API_KEY, mọi test đều chạy với agent tắt; test_agent.py tự dựng agent giả hoặc máy chủ giả trên 127.0.0.1.

Phải làm ngay lúc pytest khởi động (pytest_configure), không chỉ trong fixture từng test: fixture cấp module (như máy chủ của
test_ngoai_tuyen.py) được tạo TRƯỚC fixture cấp hàm, nên nếu chỉ tắt trong fixture thì máy chủ ấy vẫn thấy khóa thật.
"""
import os

import pytest

KHOA_ENV = ("GEMINI_API_KEY", "GOOGLE_API_KEY")


def pytest_configure(config):
    os.environ["CHATBOT_AGENT"] = "tat"
    os.environ["CHATBOT_HOST_CHO_PHEP"] = "testserver"       # TestClient của FastAPI gửi Host: testserver
    for k in (*KHOA_ENV, "CHATBOT_MAT_KHAU", "CHATBOT_MA_TRUY_CAP"):
        os.environ.pop(k, None)


@pytest.fixture(autouse=True)
def _khong_goi_agent_that(monkeypatch):
    monkeypatch.setenv("CHATBOT_AGENT", "tat")
    for k in KHOA_ENV:
        monkeypatch.delenv(k, raising=False)
