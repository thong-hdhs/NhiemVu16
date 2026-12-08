# Football News Roundup

CLI không giao diện: 5 link trong `news_links.json` → đọc toàn văn bài → Gemini biên tập → Microsoft Edge TTS (`edge-tts`) đọc bằng voice `vi-VN-NamMinhNeural` không cần API key TTS → Remotion dựng MP4 16:9 có âm thanh và phụ đề đồng bộ.

## Cài đặt

Yêu cầu Python 3.10+, Node.js/npm và FFmpeg/FFprobe trong `PATH`. Dán đúng 5 URL công khai vào mảng `article_links` trong `news_links.json`.

```powershell
cd D:\BC_HKDN\NhiemVu\NhiemVu16
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cd remotion
npm install
cd ..
```

Sao chép `.env.example` thành `.env` rồi điền Gemini API key. Voice TTS mặc định là `vi-VN-NamMinhNeural`, có thể đổi bằng `EDGE_TTS_VOICE`; Edge TTS không cần key. Edge TTS dùng endpoint trực tuyến không chính thức, nên có thể bị Microsoft thay đổi/giới hạn.

```powershell
Copy-Item .env.example .env
```

## Tạo video

```powershell
python video_pipeline.py
```

Mặc định lệnh sẽ tạo MP4 rồi tự upload **công khai** lên channel YouTube đang liên kết với tài khoản Google OAuth. Dùng `--privacy private` hoặc `--privacy unlisted` nếu không muốn công khai ngay. Có thể chọn model qua `GEMINI_MODEL` (mặc định `gemini-3.8-flash`) và voice qua `EDGE_TTS_VOICE` (mặc định `vi-VN-NamMinhNeural`). Bot tải và trích nội dung từ 5 URL; trang paywall hoặc chặn bot sẽ báo lỗi. MP4 và kịch bản được lưu trong `output/`.

Để chạy biên tập, tạo audio và manifest mà chưa render:

```powershell
python video_pipeline.py --skip-render
```

`--skip-render` cũng tự bỏ bước upload. Nếu chỉ muốn render MP4 và không upload, chạy `python video_pipeline.py --no-upload`.

## Đăng YouTube

Để đăng tự động, tạo OAuth Desktop Client trong Google Cloud Console, bật YouTube Data API v3, rồi đặt tệp tải xuống là `client_secret.json` ở thư mục dự án. Lần chạy đầu mở trình duyệt để bạn chọn tài khoản Google và cấp quyền; bot kiểm tra channel trước khi gọi Gemini/Azure Speech để tránh tiêu quota nếu chưa có channel.

```powershell
python video_pipeline.py
```

Token được lưu cục bộ trong `youtube-token.json`. Channel không tạo từ code: nó thuộc tài khoản Google bạn chọn ở bước OAuth; nếu chưa có channel, hãy tạo channel trên YouTube trước. Ứng dụng OAuth đang ở chế độ Testing/chưa được xác minh có thể bị YouTube từ chối hoặc giới hạn upload công khai; cần hoàn tất cấu hình/xác minh OAuth theo yêu cầu Google. Không đưa `client_secret.json` hoặc token lên Git.

## Chi phí và kiểm tra nội dung

Gemini cần API key; Edge TTS không cần key riêng. Edge TTS word-boundary timestamps dùng để đồng bộ phụ đề. Upload YouTube cần OAuth đã cấu hình.

Gemini nhận nội dung trích xuất từ 5 bài và được yêu cầu không thêm dữ kiện. Lệnh mặc định phát hành công khai; hãy tự kiểm tra nội dung, phát âm và quyền sử dụng nguồn trước khi chạy.

## Kiểm thử

```powershell
python -m unittest discover -s tests -v
cd remotion
npm exec -- tsc --noEmit
```


Push-Location D:\BC_HKDN\NhiemVu\NhiemVu16; .\.venv\Scripts\python.exe video_pipeline.py --model gemini-2.5-flash --privacy private; $runExit = $LASTEXITCODE; Pop-Location; exit $runExit