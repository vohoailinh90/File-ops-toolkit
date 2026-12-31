# File Ops Toolkit

Tool lấy file hàng loạt: đọc một file Excel, mở từng thư mục trên server, tìm các file có tên được liệt kê
và sao chép toàn bộ về một thư mục do bạn chọn. Giao diện web (React, dựng từ
[Automation-UI-Kit](https://github.com/vohoailinh90/Automation-UI-Kit)) chạy ngay trên máy Windows của bạn
để truy cập được thư mục mạng. Giao diện có tiếng Việt / English / 日本語.

## File Excel đầu vào

| | A | B |
|---|---|---|
| 1 | `Address` | `File_Name` |
| 2 | `\\server\share\Folders_For_QMC22\19QMC_0039_230005433535` | `Report_0501.xlsx` |
| 3 | `\\server\share\Folders_For_QMC22\19QMC_0042_230005433544` | `Report_0128` |

- Dòng 1 là tiêu đề; dữ liệu từ dòng 2. Dòng trống bị bỏ qua.
- Cột A có thể là chữ đường dẫn UNC / ổ đĩa, ô có hyperlink (`file://...`), hoặc công thức `=HYPERLINK(...)`.
  Nếu ô hiển thị chữ thân thiện (vd "Mở thư mục"), tool dùng địa chỉ của hyperlink.
- Cột B là tên file. Không phân biệt hoa thường. Tool lấy **mọi file có tên chứa** chữ trong ô B, nên báo cáo bị ghi
  thêm tên dự án vẫn tìm được: `Report_0128` tìm được `Report_0128.pdf`, `Report_0128_TenDuAn.pdf` và
  `TenDuAn_Report_0128.xlsx`. Chỉ tên file được so, không so tên thư mục. Phần đuôi không bị tìm trong tên:
  nếu ô B **không có đuôi file** (vd `Report_0128`) thì khớp mọi đuôi; nếu **có đuôi** (vd `Report_0501.xlsx`) thì
  file phải có đúng đuôi đó (`Report_0501_TenDuAn.xlsx` khớp, `Report_0501.xlsx.bak` không khớp).
  Ô số định dạng `0000` được hiểu là `0005`, không phải `5`.
- Vì khớp theo "chứa", tên quá ngắn hoặc quá chung sẽ lấy nhiều file ngoài ý muốn (`0005` cũng khớp `10005.pdf`):
  hãy nhập tên đủ dài để chỉ ra đúng báo cáo.
- Cột A phải là đường dẫn tuyệt đối (UNC, ổ đĩa, `file:`); chữ thường hoặc đường dẫn tương đối bị báo "Không phải đường dẫn thư mục".
- Mặc định tìm cả trong thư mục con; mọi file có tên chứa tên ở cột B đều được lấy.

## Chạy

Cần Python 3.10+ và (lần đầu, để dựng giao diện) Node.js 22+.

```bat
start.bat
```

hoặc:

```bash
pip install -r requirements.txt
cd web && npm ci && npm run build && cd ..
python app.py                 # mở giao diện tại http://127.0.0.1:8765
python app.py run list.xlsx D:\fetched --report report.csv   # không cần giao diện
```

Trong giao diện: chọn file Excel → chọn thư mục đích (gõ đường dẫn hoặc "Duyệt…") → **Bắt đầu**. Kết quả từng
dòng hiện theo thời gian thực và có thể xuất CSV.

## Lịch sử tải và tải lại

- Áp dụng cho việc lấy file theo tên; công cụ tìm report PDF có danh sách kết quả riêng.
- Mọi lần chạy (giao diện web lẫn `app.py run`) ghi kết quả từng file, thành công hay không, kèm ngày giờ chạy, vào
  một file SQLite duy nhất: `%LOCALAPPDATA%\FileOpsToolkit\history.db` (đổi chỗ bằng biến môi trường `FOT_HISTORY_DB`).
- Mỗi cặp (thư mục, tên file) có một dòng; chạy lại sẽ **ghi đè** kết quả cũ của file đó.
- Dòng chưa xử lý vì bấm Hủy, lỗi hoặc đóng tool giữa chừng được ghi là "Chưa chạy tới" (nếu file đó chưa có kết quả cũ).
- Phần **Lịch sử tải** lọc được "Chưa thành công" / "Tất cả". **Xuất Excel để tải lại** xuất các dòng đang lọc theo đúng mẫu
  đầu vào (A: thư mục, B: tên file; thêm C: `Previous_Folder`, D: trạng thái, E: ngày).
- Sửa cột A sang thư mục mới (nếu cần), chọn lại file đó ở bước 1 rồi chạy. Khi file được tải từ thư mục mới, dòng
  "chưa thành công" của thư mục cũ (cột C) được thay thế; vì vậy hãy giữ nguyên cột C.
- Không ghi được lịch sử thì việc sao chép vẫn chạy bình thường và tool sẽ báo.

## Tìm report PDF theo report number

Tab **Tìm report PDF**: tìm trong nhiều thư mục, tải file về thư mục đích, rồi trả lại danh sách đã cập nhật.

1. Bấm **Tải file mẫu** để lấy file Excel nhập sẵn định dạng, hoặc dùng file của bạn: **cột A** là report number,
   dòng 1 là tiêu đề. Các cột khác tùy ý. Chọn file đó.
2. Nhập các thư mục cần tìm (tối đa 50): ổ mạng, ổ đĩa, hoặc thư viện SharePoint **đã đồng bộ về máy qua OneDrive**.
   Link web `https://…sharepoint.com` chưa được hỗ trợ. Trình duyệt nhớ các thư mục này cho lần sau.
3. Chọn thư mục đích → **Bắt đầu** → **Tải danh sách đã cập nhật**.

```bash
python app.py find-reports list.xlsx D:\fetched --folder "\\server\share\reports" --folder "D:\reports"
```

(Chạy bằng lệnh thì danh sách đã cập nhật được lưu luôn vào thư mục đích.)

- **Cách khớp**: tên file `.pdf` phải chứa trọn vẹn số. `123` khớp `QMC_123_rev1.pdf`, không khớp `1234.pdf` hay `0123.pdf`.
  Không phân biệt hoa thường và chữ số toàn góc. Dấu `-`, `_` và khoảng trắng được coi như nhau: `1K01-12B-005` khớp
  `1K01_12B_005.pdf` (nhưng `1K0112B005`, không có dấu, thì không khớp). `123` vẫn khớp `123-1.pdf` và `123A.pdf`, nên hãy ghi đủ số trong danh sách.
- Ô số được đọc **như Excel hiển thị** (`"QMC-"0000` với giá trị 12 là `QMC-0012`). Định dạng không đọc được, hoặc ô bị Excel
  đổi thành ngày tháng, được báo lỗi để bạn nhập lại dạng Text.
- **Nhiều file khớp**: chỉ tải file có ngày sửa đổi mới nhất; các bản cũ hơn được ghi trong danh sách.
- **Danh sách đã cập nhật** là bản sao `<tên>_result.xlsx`; file gốc giữ nguyên. Các cột thêm vào: kết quả tải, lỗi,
  file đã tải, file nguồn, bản cũ hơn, thời gian. Lỗi gồm: không tìm thấy file, report number không hợp lệ, không mở được
  thư mục, sao chép lỗi (kèm lý do)… Biểu đồ và hình ảnh trong file gốc không được giữ trong bản sao.
- Một thư mục không mở được không làm dừng cả lần chạy: các thư mục khác vẫn được tìm, và dòng bị ảnh hưởng có ghi chú.

## Tạo file exe (Windows)

Cần Python 3.10+ và Node.js 22+. Chạy trên máy Windows (PyInstaller không build chéo từ Linux/macOS):

```bat
scripts\build_exe.bat
```

Script cài PyInstaller, dựng giao diện web rồi đóng gói thành `dist\FileOpsToolkit.exe`. Bấm đúp để mở giao diện;
chạy không giao diện bằng `dist\FileOpsToolkit.exe run list.xlsx D:\fetched`. Nếu exe khởi động chậm hoặc antivirus
báo nhầm, dùng `scripts\build_exe.bat onedir` để ra thư mục `dist\FileOpsToolkit\` (copy cả thư mục).
Exe chưa ký số nên Windows SmartScreen có thể cảnh báo lần đầu.

## An toàn dữ liệu

- Chỉ **đọc** từ server: không sửa, không xóa, không di chuyển gì ở nguồn.
- Không bao giờ **ghi đè** file trong thư mục đích. Chạy lại cùng danh sách thì file đã có (giống hệt) được báo
  "Đã có sẵn"; file khác nhưng trùng tên được lưu thành `tên (2).đuôi`. Tùy chọn "mỗi thư mục nguồn một thư
  mục con" tránh va chạm tên.
- Thư mục đích **không được nằm trong** (hoặc trùng) một thư mục nguồn, vì như vậy sẽ ghi vào server.
- File CSV xuất ra vô hiệu hóa ô bắt đầu bằng `=`, `+`, `-`, `@` để Excel không chạy thành công thức.
- Máy chủ chỉ lắng nghe `127.0.0.1`, mỗi lần chạy có token riêng, và kiểm tra header Host. (Token nằm trong trang web nên tool dành cho máy một người dùng.)
- Chưa hỗ trợ liên kết web (SharePoint, Google Drive): dòng đó báo "Chưa hỗ trợ liên kết web".

## Phát triển

Repo này mang theo bộ agent routing (roster, chính sách T0–T3, ngân sách agent, hook) để làm việc với Claude Code;
xem [`CLAUDE.md`](CLAUDE.md). Kiểm tra: `pytest`, `python scripts/mutation_check.py --all`,
`python scripts/i18n_check.py`, `python scripts/layout_check.py`, và `npm run typecheck && npm run lint && npm run build` trong `web/`.

Thành phần giao diện sao chép từ Automation-UI-Kit (MIT, dựa trên shadcn/ui): xem `web/THIRD_PARTY_NOTICES.md`.
