# Project: Piano MIDI Crawler

## Objective

Xây dựng agent Nightcrawler để tìm kiếm, thu thập,
phân loại các file piano MIDI và upload lên AWS S3.

## Priority Songs

1. Hungarian Sonata
2. Canon in D
3. Prelude in C Major
4. Passacaglia
5. Waltz in A Minor

## Sources

- GitHub public repositories
- https://www.patreon.com/cw/animepiano
- https://www.piano-midi.de/
- MAESTRO Dataset
- Mutopia Project
- Các nguồn piano MIDI công khai khác

Chỉ sử dụng nội dung được phép truy cập và tải xuống.
Không vượt qua paywall hoặc cơ chế xác thực.

## AWS Configuration

Bucket: piano-midi
Region: us-east-1

Environment variables: (file .env)

- piano_midi_access_key
- piano_midi_secret_key
- piano_midi_default_region

Không in credentials ra terminal hoặc log.
Không commit credentials vào Git.

## S3 Naming Convention

<song_name>.<author_name>/<song_name>.midi

Example:

canon_in_d.johann_pachelbel/canon_in_d.midi

Các bản phối khác nhau của cùng bài và cùng tác giả
phải nằm trong cùng một folder.

Nếu trùng tên nhưng khác nội dung, thêm hash vào tên file.

## Processing Requirements

- Ưu tiên MIDI piano.
- Kiểm tra định dạng MIDI hợp lệ.
- Loại bỏ file trùng bằng SHA-256.
- Chuẩn hóa tên file bằng lowercase và underscore.
- Không ghi đè object đã tồn tại trên S3.
- Lưu metadata, source URL và trạng thái upload.
- Hỗ trợ retry khi gặp lỗi mạng tạm thời.
- Hỗ trợ checkpoint và resume.
- Báo cáo tiến độ sau mỗi batch.
- Tôn trọng rate limit của từng nguồn.

## Technical Stack

- Python 3
- boto3
- mido
- requests
- beautifulsoup4
- lưu checkpoint vào file his.json với cấu trúc dữ liệu:
  +) songName
  +) author
  +) link

## Current Progress

- AWS bucket đã được xác nhận tên là piano-midi.
- AWS credentials đã xác thực qua STS tại region `us-east-1`.
- Đã chuyển 1.302 MIDI của ASAP vào `data/crawler/custom/<author>/<song_name>/<midi_file>.midi`; dữ liệu nguồn, license, metadata và annotation được giữ tại `data/crawler/custom/_metadata/asap-dataset/`.
- ASAP được cấp phép CC BY-NC-SA 4.0; bucket chứa bộ dữ liệu này chỉ được dùng cho mục đích phi thương mại và cần giữ thông tin ghi công/license.
- Thư mục `data/crawler/external/asap-dataset/` đã được dọn sau khi xác minh bản chuẩn hóa và bản provenance trong `custom/`.
- Đã upload thành công **1.319 file** trong `data/crawler/custom/` lên bucket `piano-midi`, giữ cấu trúc key tương ứng với đường dẫn tương đối bên trong `custom/`. Không có file lỗi hoặc object bị ghi đè.
- Log từng file thành công nằm trong `data/push_s3_log.json`; log ghi key S3, SHA-256, kích thước, license và nguồn.
- Có thể chạy lại uploader an toàn bằng `.venv/bin/python -m piano_coach.s3_custom_uploader`; conditional write không ghi đè object khác và log được cập nhật sau từng file.

## Execution

Chủ động thực hiện công việc cho đến khi hoàn thành.
Nếu tiến trình bị gián đoạn, tiếp tục từ checkpoint.
Thiết kế crawler có thể chạy độc lập với phiên Codex.
