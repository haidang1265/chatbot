# Hệ thống đăng ký học cho sinh viên BCSE

Hệ thống đăng ký học phần có trợ lý ảo tiếng Việt, giúp sinh viên ngành BCSE (Trường Đại học Việt Nhật, ĐHQGHN) chọn môn, xếp thời khóa biểu và hiểu **vì sao** một lựa chọn được hay không được.

Sinh viên xếp lịch ngay trong khung chat rồi tự bấm xác nhận để đăng ký. Đồ án môn Tương tác người và máy: đăng ký được lưu trong `dang_ky.db` trên máy chạy chương trình, dùng tài khoản demo. Chương trình chạy trên máy cá nhân.

![Thời khóa biểu do trợ lý xếp](docs/anh/thoi_khoa_bieu.png)

## Trợ lý làm được gì

| Việc | Ví dụ câu hỏi |
|---|---|
| Gợi ý môn theo lộ trình | "Mình khóa 2023, kỳ 5 nên học gì?" |
| Tra lớp và học phần | "Giải tích 1 còn lớp nào không?" |
| Xếp thời khóa biểu | "Xếp lịch khoảng 18 tín, tránh sáng thứ 2" |
| Sửa lịch đã xếp | "Bỏ Tiếng Anh chuyên ngành khỏi lịch" |
| Nhờ đăng ký: trợ lý xếp lịch trước, bạn tự xác nhận | "Đăng ký giúp tôi khoảng 24 tín cho kỳ 1" |
| Mở trang đăng ký, tích sẵn lịch vừa xếp | "Đăng ký lịch này", "Đăng ký các môn trên" |
| Hủy môn đã đăng ký: trợ lý hiện thẻ, bạn tự xác nhận | "Hủy hết các môn vừa đăng ký", "Hủy Giải tích 1" |
| Kiểm tra và giải thích trùng lịch | "Giải tích 1 nhóm 1 và Thiết kế luận lý số nhóm 1 có trùng không?" |

![Giải thích trùng lịch](docs/anh/giai_thich_trung_lich.png)

Phạm vi: khung chương trình 152 tín chỉ, sinh viên khóa 2022 đến 2025. Khóa khác vẫn hỏi được, nhưng mỗi gợi ý đều nhắc là khóa đó chưa có khung riêng.

## Đăng ký học phần

Môn được đăng ký là 51 môn có lớp trong học kỳ (157 lớp). Sĩ số và số đã đăng ký lấy từ `data/BCSE_du_lieu.xlsx`.

1. Sinh viên đăng nhập, nhờ trợ lý xếp lịch, rồi nhắn "đồng ý" hoặc bấm **Đăng ký lịch này**.
2. Nếu lịch khác lịch trước hoặc khác các môn đã đăng ký, trợ lý nói rõ thêm môn nào, bỏ môn nào. Sau đó trang đăng ký mở ra với các môn đã tích sẵn: bên trái là mọi lớp đang mở kèm lý do không chọn được, bên phải là đăng ký của bạn.
3. Sinh viên bấm nút xác nhận. Máy kiểm tra lại trùng giờ và số chỗ đúng lúc đó, đăng ký và hủy trong cùng một lần: ghi nhận tất cả hoặc không ghi gì. Số chỗ trên trang tự cập nhật 5 giây một lần; môn đang tích vừa hết chỗ thì được báo ngay kèm lớp thay thế.
4. Trang **Kết quả đăng ký** hiện phiếu và thời khóa biểu, in được hoặc xuất ra file Word.

Muốn hủy, sinh viên bỏ tích môn đã đăng ký rồi xác nhận, hoặc nhắn "hủy hết giúp mình". Trợ lý hiện thẻ nêu các môn sẽ hủy và môn nào chỉ còn 1 chỗ; đồng ý thì sang trang đăng ký với các môn đó đã bỏ tích.

Sinh viên cũng tự tích môn được mà không cần qua trợ lý. Câu chat và câu trả lời của Gemini chỉ mở được trang và tích hoặc bỏ tích sẵn, không tự đăng ký hay hủy.

![Thẻ hủy trong khung chat](docs/anh/the_huy.png)

![Trang đăng ký học phần](docs/anh/xac_nhan_dang_ky.png)

![Phiếu kết quả đăng ký](docs/anh/phieu_ket_qua.png)

| Tài khoản demo | Mật khẩu | Làm được gì |
|---|---|---|
| `sinhvien1` | `12345` | Đăng ký, hủy, xem và xuất phiếu kết quả |
| `sinhvien2` | `12345` | Như trên |
| `admin` | `12345` | Vào `/quan-tri`: đóng mở đợt đăng ký, sửa sĩ số, đóng lớp, hủy đăng ký kèm lý do, xem nhật ký thao tác |

Mỗi thẻ trình duyệt giữ một tài khoản, nên mở được sinh viên và quản trị cùng lúc. Mật khẩu trên ngắn và công khai, chỉ dùng để thử trên máy cá nhân; phải đổi trước khi cho máy khác truy cập, bằng `python -m backend.dang_ky.kho doi-mat-khau admin`. Muốn xóa hết đăng ký để thử lại từ đầu, tắt chương trình rồi xóa file `dang_ky.db`.

![Trang quản trị](docs/anh/quan_tri.png)

## Cách hoạt động

```mermaid
flowchart LR
    A[Câu hỏi] --> B[PhoBERT hoặc TF-IDF<br>đọc ý định]
    B --> C[Luật và dữ liệu<br>tính kết quả]
    C --> E[Hiển thị]
    C -. khi người dùng đồng ý .-> D[Gemini<br>viết lời, chọn lớp]
    D --> F[Máy đối chiếu lại]
    F --> E
    E --> G[Sinh viên<br>bấm xác nhận]
    G --> H[Kiểm tra lại<br>rồi ghi nhận đăng ký]
```

- **Luật quyết định đúng sai.** Trùng lịch và lớp đầy luôn do luật tính, không giao cho mô hình ngôn ngữ.
- **Gemini chỉ được dùng khi người dùng đồng ý**, từng câu một, sau khi xem trước nội dung sẽ gửi. Máy kiểm tra lại lớp, giờ học, số chỗ và tín chỉ trước khi hiển thị.
- **Nhật ký được mã hóa** bằng mật khẩu của người dùng; email, số điện thoại và mã sinh viên bị che trước khi lưu.

## Cấu trúc thư mục

```
chatbot/
├── chay.py                 Khởi động chatbot (bấm đúp chay.bat, hoặc chay_chia_se.bat để máy khác cùng mạng vào được)
├── backend/                Máy chủ và phần xử lý
│   ├── api.py              Các đường dẫn API (FastAPI)
│   ├── hoi_thoai.py        Điều khiển cuộc trò chuyện
│   ├── hieu_cau/           Hiểu câu: ý định, tên môn, giờ học
│   ├── tu_van/             Luật cứng, xếp lịch, lộ trình, lời giải thích
│   ├── dang_ky/            Tài khoản, đăng ký học phần, chức năng quản trị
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

Lần đầu chạy, chương trình yêu cầu đặt mật khẩu nhật ký. **Quên mật khẩu này thì không khôi phục được các cuộc trò chuyện đã lưu.** Sau đó cửa sổ hiện đường dẫn và mã truy cập, đợi nạp xong rồi tự mở trình duyệt.

Có ba thứ dễ nhầm:

| | Dùng ở đâu | Lấy ở đâu |
|---|---|---|
| Mật khẩu nhật ký | Gõ trong PowerShell khi khởi động | Bạn tự đặt ở lần chạy đầu |
| Mã truy cập, dạng `K7P4-9QXM` | Ô "Cần mã truy cập" trên trang web | Cửa sổ PowerShell đang chạy (bấm Enter để hiện lại); mỗi lần khởi động là mã mới |
| Mật khẩu tài khoản | Màn hình đăng nhập sinh viên, quản trị | Bảng tài khoản demo ở trên |

### Cho máy khác trong cùng mạng truy cập

Bình thường chỉ máy đang chạy vào được. Muốn máy khác hoặc điện thoại vào, bấm đúp `chay_chia_se.bat` hoặc chạy:

```powershell
python chay.py --chia-se
```

Gửi cho người dùng dòng **Trên máy khác** hiện trong cửa sổ. Nếu họ không vào được:

1. Hai máy phải cùng một mạng Wi-Fi hoặc LAN.
2. Windows hỏi về tường lửa thì chọn **Cho phép**. Lỡ bấm hủy thì mở PowerShell bằng quyền quản trị và chạy:

   ```powershell
   New-NetFirewallRule -DisplayName "Tro ly dang ky" -Direction Inbound -Protocol TCP -LocalPort 8000 -RemoteAddress LocalSubnet -Action Allow
   ```
3. Nhiều mạng Wi-Fi của trường hoặc quán cà phê chặn các máy nhìn thấy nhau. Khi đó hãy phát Wi-Fi từ điện thoại rồi cho cả hai máy nối vào.

Chế độ này chỉ dành cho mạng tin cậy: dữ liệu đi trong mạng không được mã hóa. Tài khoản `admin` còn dùng mật khẩu mẫu thì chỉ đăng nhập được trên máy đang chạy.

### Dùng PhoBERT (tùy chọn)

Repo có sẵn mô hình TF-IDF nhẹ nên chạy được ngay. PhoBERT chính xác hơn, nhưng file trọng số khoảng 540 MB nên không nằm trong repo:

1. Chạy `nlu/phobert_colab.ipynb` trên Google Colab với dữ liệu `nlu/y_dinh.csv`.
2. Chép thư mục `phobert_y_dinh` tải về vào `nlu/`.
3. Cài thư viện và kiểm tra:

```powershell
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-phobert.txt
python -m cong_cu.thu_phobert
AQ.Ab8RN6I4_nv33aCcv3Am7DMopc5z_rg1f31KhlZYljkKBf0URA
```
$env:GEMINI_API_KEY + "AQ.Ab8RN6I4_nv33aCcv3Am7DMopc5z_rg1f31KhlZYljkKBf0URA"

Có mô hình thì chương trình tự dùng PhoBERT. Máy ít RAM có thể mất hơn một phút để nạp.
