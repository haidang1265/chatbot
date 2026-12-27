# Khởi động chatbot (hỏi mật khẩu, mở trình duyệt, tự chạy lại nếu dừng bất ngờ). Mọi việc nằm trong chay.py.
# Dùng:  powershell -ExecutionPolicy Bypass -File chay_may_chu.ps1
# Dừng hẳn: bấm Ctrl+C trong cửa sổ này. Nhật ký máy chủ ghi vào may_chu.log.
Set-Location -Path $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
& $py chay.py @args
