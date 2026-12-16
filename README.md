# Piano Coach — Django service

`POST /midi/upload` nhận project GarageBand, đọc metadata và giải mã các region
MIDI được hỗ trợ, trả JSON và in tóm tắt ra terminal. Mỗi upload thành công được
lưu thành bộ `.band`, `.mid` và ma trận CSV riêng trong `data/`. Service không sửa
package gốc và không cần database.

Sau mỗi lần phân tích thành công (API hoặc CLI), toàn bộ kết quả được ghi UTF-8,
thụt dòng vào `log.json` ở thư mục gốc project, không phụ thuộc thư mục chạy lệnh.
File lưu **kết quả mới nhất**, thay thế kết quả trước bằng thao tác atomic để tránh
JSON bị ghi dở. Nếu nhiều request cùng chạy, lần ghi hoàn tất sau cùng sẽ được giữ.
Upload lỗi không thay đổi log cũ. Nếu ghi log thất bại, API trả HTTP 500 với code
`log_write_failed`. `log.json` đã được bỏ qua trong Git theo rule `*.json`.

## Chạy

Python **3.12 trở lên**. Trên máy này đã tạo `.venv` bằng Python 3.13.

```bash
cd piano-coach
source .venv/bin/activate
python manage.py runserver 127.0.0.1:8000
```

Cài mới trên máy khác:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python manage.py check
python manage.py runserver 127.0.0.1:8000
```

Nếu `python3 --version` là 3.9 của Xcode, dùng `/opt/homebrew/bin/python3` hoặc
một Python >=3.12 khi tạo venv. Linux có thể cần thư viện hệ thống `libsndfile1`
nếu nền tảng không có wheel SoundFile kèm libsndfile.

## Link swagger
```
http://127.0.0.1:8000/docs
```

## Thu thập MIDI có license rõ ràng

Cài phần phụ thuộc crawler và chạy self-check:

```sh
.venv/bin/python -m pip install -e '.[crawler]'
.venv/bin/python -m piano_coach.midi_crawler --self-test
```

Xác minh AWS (chỉ in trạng thái, không in credentials), rồi tải và upload các bản MIDI được phép:

```sh
.venv/bin/python -m piano_coach.midi_crawler --check-aws
.venv/bin/python -m piano_coach.midi_crawler
```

Nếu đã tải dữ liệu nhưng S3 tạm từ chối ghi, chạy `.venv/bin/python -m piano_coach.midi_crawler --upload-pending` sau khi sửa quyền IAM để resume từ checkpoint mà không tải lại nguồn.

MIDI và metadata được lưu trong `data/crawler/`; `his.json` ghi `songName`, `author`, `link`, license, SHA-256, trạng thái và S3 key để tiếp tục sau gián đoạn. Crawler chỉ tải các mục Mutopia có license Public Domain, CC BY hoặc CC BY-SA được khai báo trên trang riêng; không truy cập Patreon, đăng nhập, paywall, hay các nguồn có quyền phân phối chưa được xác minh. Xem [crawl_data.md](documents/crawl_data.md) để biết lý do các tựa chưa có license rõ ràng được bỏ qua.

## Xem mô tả luồng api extract dữ liệu midi piano 
```
documents/flow.html
```

## Mô tả trường dữ liệu
```
documents/data_description.md
```

## Upload `.band`

`.band` trên macOS là một **thư mục package**, dù Finder hiển thị như một file.
Nén toàn bộ package trước khi upload; không chỉ lấy riêng `ProjectData`.

```bash
ditto -c -k --keepParent '/path/to/Buoi-tap.band' '/tmp/Buoi-tap.band.zip'

curl --fail-with-body -X POST http://127.0.0.1:8000/midi/upload \
  -F 'file=@/tmp/Buoi-tap.band.zip' \
  -o /tmp/band-analysis.json

python -m json.tool /tmp/band-analysis.json
```

Nhận multipart field **`file`**, đúng một file. Hỗ trợ `.band.zip`, `.zip` chứa
một package `.band`, hoặc `.band` có nội dung ZIP. ZIP chứa trực tiếp nội dung
package (ProjectData/Alternatives ở root) cũng được nhận. Không nhận raw MIDI,
raw ProjectData, `.patch` hoặc nhiều project trong một lần upload.

| Endpoint / query | Chức năng |
| --- | --- |
| `GET /hello` | API Hello World, trả về lời chào JSON |
| `GET /docs` | Tài liệu API tương tác bằng Swagger UI |
| `GET /openapi.json` | OpenAPI 3.0 schema |
| `POST /midi/upload` | Phân tích project, trả JSON; `/midi/upload/` cũng được nhận |
| `?alternative=000` | Chọn alternative trong package |
| `?include_candidates=true` | Thêm tối đa 100 chuỗi UTF-8 ứng viên từ ProjectData |
| `GET /health` | Kiểm tra service |

Mỗi response upload có `artifacts` chứa đường dẫn tương đối dưới `data/`, trạng
thái xuất, và số region/nốt/pedal. Mỗi request dùng thư mục riêng để không ghi đè
kết quả upload khác. Có thể đổi chỗ lưu bằng biến môi trường
`PIANO_COACH_DATA_DIR`. Tài liệu cột CSV và ví dụ thực tế nằm tại
[`documents/data_description.md`](documents/data_description.md).

## Dữ liệu trả về

| Nhóm | Nội dung |
| --- | --- |
| `project` | Tên package, dung lượng upload/giải nén, số file, alternative, ProjectInformation |
| `metrics` | Tempo, tử/mẫu số chỉ nhịp, giọng, thang âm, số track, sample rate; tên bài/nghệ sĩ/tác giả nếu metadata có |
| `metadata` | Đường dẫn và giá trị plist đọc được; output có giới hạn kích thước, binary chỉ hiện số byte |
| `project_data` | Định dạng, SHA-256, kích thước và trạng thái giải mã region/nốt |
| `audio_files` | Đường dẫn tương đối, độ dài audio nguồn, số kênh, sample rate, frames, format/subtype |
| `practice` | Số nốt khi parser đọc được MIDI; thông tin phiên tập chưa xác định được trả về `null` |
| `artifacts` | Đường dẫn `.band`, `.mid`, CSV dưới `data/` và số region/nốt/pedal |
| `warnings` | Giới hạn và lý do không thể suy ra thêm dữ liệu |

Mỗi metric chứa `value`, `status`, `source`, `meaning`. Ví dụ một phần response:

```json
{
  "status": "partial",
  "metrics": {
    "tempo_bpm": {
      "value": 72.5,
      "status": "extracted",
      "source": "Alternatives/000/MetaData.plist:BeatsPerMinute",
      "meaning": "Tempo được thiết lập; không phải tốc độ chơi đo từ audio."
    }
  },
  "practice": {
    "date": null,
    "duration_seconds": null,
    "take_count": null,
    "note_count": null,
    "song_names": null,
    "status": "requires_supported_region_decoder_and_session_information"
  }
}
```

Đây là ví dụ rút gọn, không phải dữ liệu luyện tập của bạn.

## Phạm vi parser

- Đã kiểm tra các khóa metadata bằng project mẫu thật trong GarageBand cài trên máy.
- Đọc plist XML/binary bằng `plistlib`; không thực thi hoặc khởi tạo lớp NSKeyedArchiver.
- Với package có nhiều alternative, mặc định chọn tên đầu tiên theo thứ tự sắp xếp
  (thường `000`) và báo cảnh báo. Không trộn metadata giữa các alternative.
- Parser `logicxkit` đọc region và sự kiện MIDI trong `ProjectData` của các phiên
  bản GarageBand/Logic được hỗ trợ; dữ liệu được xuất thành MIDI chuẩn và CSV.
  ProjectData/phiên bản không được hỗ trợ vẫn được lưu nguyên bản và response
  báo MIDI/ma trận unavailable. Thư viện yêu cầu Python >=3.12.
- `region_names` chỉ nhận nhãn tại khóa plist `regionName`/`RegionName` tường minh.
  Đây là khả năng kiểm tra plist, chưa được xác nhận là schema region của mọi GarageBand.
  Mảng rỗng **không có nghĩa** project không chứa region.
- `name_candidates` là kết quả quét chuỗi UTF-8 có offset và nguồn, **không phải tên
  bài hát đã xác nhận**. Có thể chứa tên plugin hoặc chuỗi không liên quan; không dùng
  để tự động tính thống kê bài hát. UTF-16 hoặc tên ở blob nén có thể không xuất hiện.
- WAV/AIFF/CAF và định dạng libsndfile hỗ trợ có thể đọc header. Codec không hỗ trợ
  (ví dụ một số AAC/M4A) vẫn được liệt kê với `unsupported_or_invalid_audio`.
- Không cộng độ dài audio thành thời gian tập. Không suy ra ngày tập từ ngày upload,
  số lần chơi từ số region, hoặc chất lượng chơi từ BPM thiết lập.
- File mẫu đã phân tích nằm trong `data/training_5_12_2026/`; nên đối chiếu output
  trên các project GarageBand khác trước khi dùng cho phiên bản project chưa hỗ trợ.

## Đọc trực tiếp package trên máy

```bash
piano-coach '/path/to/Buoi-tap.band'
piano-coach '/path/to/Buoi-tap.band.zip' --alternative 000 --include-candidates
```

CLI dùng cùng service, in JSON ra stdout; lỗi ra stderr và exit code 1.
Với thư mục `.band`, CLI tạo ZIP tạm rồi tự xóa khi xử lý xong.

## Lỗi và giới hạn

Lỗi trả dạng `{"error": {"code": "...", "message": "..."}}`.

| HTTP | Ý nghĩa |
| --- | --- |
| 400 | Thiếu field `file`, sai query, multipart không hợp lệ |
| 405 | Sai HTTP method |
| 413 | Vượt giới hạn upload, số file/field hoặc kích thước giải nén |
| 415 | Sai loại nội dung hoặc phần mở rộng |
| 422 | ZIP hỏng, không phải package, nhiều project, đường dẫn nguy hiểm hoặc định dạng không nhận diện được |

Mặc định: upload 128 MiB, tổng dung lượng giải nén khai báo 512 MiB, tối đa 2.048
mục ZIP, mỗi file 128 MiB, mỗi plist/ProjectData 16 MiB. Không giải nén ZIP ra ổ đĩa;
từ chối đường dẫn thoát thư mục, symlink, file đặc biệt, tên trùng và ZIP mã hóa.
Không truy cập các đường dẫn file ngoài package được ghi trong metadata.

Biến môi trường: `MAX_UPLOAD_BYTES`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`,
`DJANGO_SECRET_KEY`. API dành cho chạy local, chưa có xác thực. Nếu triển khai public,
cần thêm xác thực, giới hạn body/rate ở reverse proxy và WSGI server phù hợp;
`runserver` chỉ dùng phát triển. Endpoint upload không dùng session/cookie và được
miễn CSRF để gọi trực tiếp bằng curl.

## Kiểm thử

```bash
python manage.py check
pytest -q
ruff check .
```

Test gồm upload HTTP qua Django client, metadata binary plist, audio WAV, dữ liệu lỗi,
alternative, giới hạn upload/ZIP và đường dẫn nguy hiểm. Test project mẫu thật tự skip
nếu máy không cài GarageBand; các fixture tổng hợp không được coi là bằng chứng
giải mã region nhị phân thành công.

## Cấu trúc

```text
manage.py
src/piano_coach/
  settings.py, urls.py, wsgi.py   # Django
  views.py, uploads.py           # HTTP + giới hạn upload
  analyzer.py                    # Trích xuất metadata project
  artifacts.py, midi_matrix.py   # Lưu project, xuất MIDI và ma trận CSV
  archive.py                    # Đọc ZIP có kiểm tra giới hạn
  cli.py                        # Đọc package từ terminal
tests/test_upload.py
```
