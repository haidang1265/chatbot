# Trợ lý ảo tư vấn đăng ký học phần

Chatbot tiếng Việt giúp sinh viên ngành BCSE (Trường Đại học Việt Nhật, ĐHQGHN) chọn môn, xếp thời khóa biểu và hiểu **vì sao** một lựa chọn được hay không được.

Trợ lý chỉ tư vấn, không đăng ký thay sinh viên. Chương trình chạy trên máy cá nhân.

![Thời khóa biểu do trợ lý xếp](docs/anh/thoi_khoa_bieu.png)

## Trợ lý làm được gì

| Việc | Ví dụ câu hỏi |
|---|---|
| Gợi ý môn theo lộ trình | "Mình khóa 2023, kỳ 5 nên học gì?" |
| Tra lớp và học phần | "Giải tích 1 còn lớp nào không?" |
| Xếp thời khóa biểu | "Xếp lịch khoảng 18 tín, tránh sáng thứ 2" |
| Sửa lịch đã xếp | "Bỏ Tiếng Anh chuyên ngành khỏi lịch" |
| Kiểm tra và giải thích trùng lịch | "Giải tích 1 nhóm 1 và Thiết kế luận lý số nhóm 1 có trùng không?" |

![Giải thích trùng lịch](docs/anh/giai_thich_trung_lich.png)

Phạm vi: khung chương trình 152 tín chỉ, sinh viên khóa 2022 đến 2025.

## Cách hoạt động

```mermaid
flowchart LR
    A[Câu hỏi] --> B[PhoBERT hoặc TF-IDF<br>đọc ý định]
    B --> C[Luật và dữ liệu<br>tính kết quả]
    C --> E[Hiển thị]
    C -. khi người dùng đồng ý .-> D[Gemini<br>viết lời, chọn lớp]
    D --> F[Máy đối chiếu lại]
    F --> E
```

- **Luật quyết định đúng sai.** Trùng lịch và lớp đầy luôn do luật tính, không giao cho mô hình ngôn ngữ.
- **Gemini chỉ được dùng khi người dùng đồng ý**, từng câu một, sau khi xem trước nội dung sẽ gửi. Máy kiểm tra lại lớp, giờ học, số chỗ và tín chỉ trước khi hiển thị.
- **Nhật ký được mã hóa** bằng mật khẩu của người dùng; email, số điện thoại và mã sinh viên bị che trước khi lưu.

## Cấu trúc thư mục

```
chatbot/
├── chay.py                 Khởi động chatbot (chay.bat: bấm đúp để chạy trên Windows)
├── backend/                Máy chủ và phần xử lý
│   ├── api.py              Các đường dẫn API (FastAPI)
│   ├── hoi_thoai.py        Điều khiển cuộc trò chuyện
│   ├── hieu_cau/           Hiểu câu: ý định, tên môn, giờ học
│   ├── tu_van/             Luật cứng, xếp lịch, lộ trình, lời giải thích
│   ├── gemini/             Gọi Gemini và đối chiếu câu trả lời
│   ├── an_toan/            Che thông tin cá nhân, mã hóa, nhật ký
│   └── du_lieu/            Bảng dữ liệu và chương trình nạp từ Excel
├── frontend/               Giao diện web (HTML, CSS, JavaScript thuần)
├── data/                   Học phần, lớp mở, mã tương đương, hồ sơ mô phỏng
├── nlu/                    Câu huấn luyện, mô hình TF-IDF, notebook huấn luyện PhoBERT
├── cong_cu/                Công cụ dòng lệnh: đo chỉ tiêu, thử nhanh, kiểm tra PhoBERT
├── tests/                  Kiểm thử tự động
└── docs/                   Tài liệu về bảo mật và xử lý tình huống xấu
```

## Cài đặt và chạy

Cần Python 3.11 trở lên. Các lệnh dưới đây dùng cho PowerShell trên Windows.

```powershell
git clone https://github.com/haidang1265/chatbot
cd chatbot
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m backend.du_lieu.load_data     # tạo chatbot.db từ file Excel, chỉ cần một lần
python chay.py
```

Lần đầu chạy, chương trình yêu cầu đặt mật khẩu nhật ký rồi tự mở trình duyệt. **Quên mật khẩu này thì không khôi phục được các cuộc trò chuyện đã lưu.**

### Dùng PhoBERT (tùy chọn)

Repo có sẵn mô hình TF-IDF nhẹ nên chạy được ngay. PhoBERT chính xác hơn, nhưng file trọng số khoảng 540 MB nên không nằm trong repo:

1. Chạy `nlu/phobert_colab.ipynb` trên Google Colab với dữ liệu `nlu/y_dinh.csv`.
2. Chép thư mục `phobert_y_dinh` tải về vào `nlu/`.
3. Cài thư viện và kiểm tra:

```powershell
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-phobert.txt
python -m cong_cu.thu_phobert
```

Có mô hình thì chương trình tự dùng PhoBERT. Máy ít RAM có thể mất hơn một phút để nạp.


