# Mô tả ma trận dữ liệu MIDI

## Cách đọc file

Mỗi dòng là một sự kiện trên dòng thời gian của bản nhạc: một nốt bắt đầu, hoặc
một lần pedal sustain được nhấn/thả. Đây không phải bảng “mỗi dòng là một lần
tập”. Các cột không áp dụng cho một loại sự kiện được để trống.

Ví dụ xuyên suốt lấy từ
[`training_5_12_2026_matrix.csv`](../data/training_5_12_2026/training_5_12_2026_matrix.csv):
file có 16.300 sự kiện, gồm 13.244 nốt và 3.056 sự kiện pedal, thuộc 32 MIDI
region. `track` là tên track GarageBand nguồn (ở đây là `Steinway Grand Piano`);
`region` là tên một đoạn nhạc trong track (ở đây là `Classic Electric Piano`).
File MIDI được xuất có 32 track vì công cụ xuất mỗi region thành một MIDI track.
Điều đó không có nghĩa project GarageBand ban đầu có 32 track.

Ví dụ nốt đầu dưới đây bắt đầu ở gần phách thứ tư của ô nhịp thứ nhất. Nó là nốt
A ở quãng tám 3, phát ra với velocity 22, kéo dài 550 tick. Một ví dụ pedal ở
cùng file có giá trị 127, nghĩa là pedal đang nhấn.

## Từ điển cột

| Trường | Ý nghĩa | Ví dụ trong file | Cách hiểu |
| --- | --- | --- | --- |
| `track` | Tên track nhạc cụ trong project GarageBand/Logic nguồn. Track là một làn ghi nhạc, thường gắn với một nhạc cụ. | `Steinway Grand Piano` | Tên nhạc cụ/làn chứa đoạn nhạc. Đây là nhãn của track nguồn, không phải số MIDI track trong file xuất. |
| `region` | Tên region, tức một đoạn nhạc nằm trên track. | `Classic Electric Piano` | Một track có thể có nhiều region, ví dụ các đoạn thu ở những thời điểm khác nhau. |
| `region_number` | Số thứ tự region do parser cấp khi đọc project, bắt đầu từ 1. | `1` | Dùng để phân biệt các đoạn, kể cả khi chúng trùng tên. Đây không phải số lần tập. |
| `event_type` | Loại sự kiện được ghi trên dòng. `note` là một nốt; `sustain_pedal` là một thay đổi pedal. | `note`; `sustain_pedal` | Cột này cho biết nên đọc các trường nốt hay các trường pedal ở phần còn lại của dòng. |
| `bar` | Vị trí ô nhịp trên dòng thời gian; bắt đầu từ ô nhịp 1 và có thể có phần thập phân. | `1.734896` | Nằm khoảng 73% quãng đường qua ô nhịp 1. Phần thập phân biểu diễn phần đường đi vào ô nhịp đó. Đây là vị trí bắt đầu của nốt/sự kiện, không phải độ dài. |
| `beat_in_bar` | Vị trí phách bên trong ô nhịp, bắt đầu từ 1; có thể là số thập phân khi sự kiện nằm giữa hai phách. | `3.939583` | Sự kiện gần phách 4 của ô nhịp thứ nhất. Phách là các mốc đều đặn giúp đếm nhịp khi nghe nhạc. |
| `tick_from_bar_1` | Vị trí bắt đầu tính bằng tick, lấy đầu ô nhịp 1 làm mốc 0. Trong MIDI, tick là đơn vị chia nhỏ thời gian. | `2822` | Dùng để sắp xếp và tính toán chính xác hơn số ô nhịp/phách đã làm tròn. File mẫu dùng 960 tick cho một phách nốt đen. |
| `channel` | Kênh MIDI của sự kiện. MIDI dùng các kênh để tách luồng điều khiển nhạc cụ trong một track. | `1` | Hầu hết project GarageBand dùng channel 1 cho sự kiện piano. Đây là số kênh MIDI, không phải số track. |
| `pitch_midi` | Số MIDI biểu diễn cao độ nốt. Số lớn hơn một đơn vị tương ứng cao hơn một nửa cung. | `57` | Số này tương ứng với A3. Dùng được cho phần mềm ngay cả khi người dùng không đọc tên nốt. |
| `note_name` | Tên nốt dễ đọc, được chuyển từ `pitch_midi`. | `A3` | `A` là nốt La; `3` là quãng tám. Quy ước ở đây coi MIDI 60 là C4. |
| `velocity` | Cường độ nhấn phím trong dữ liệu MIDI, thường từ 1 đến 127. | `22` | Số cao thường được phát thành tiếng mạnh hơn. Đây là giá trị điều khiển MIDI, không phải đơn vị âm lượng tuyệt đối hay điểm đánh giá kỹ thuật. |
| `duration_ticks` | Độ dài nốt tính bằng tick, từ lúc bắt đầu đến lúc kết thúc theo dữ liệu MIDI. | `550` | Cho biết phím được giữ bao lâu trong bản MIDI. Không áp dụng cho dòng pedal. |
| `duration_beats` | Cùng độ dài nốt nhưng tính theo phách nốt đen: `duration_ticks / 960` với file mẫu. | `0.572917` | Nốt kéo dài khoảng 0,57 phách. Giá trị dạng phách thuận tiện so sánh ở các tempo khác nhau. |
| `duration_seconds` | Độ dài nốt tính theo giây, quy đổi theo tempo tại thời điểm nốt diễn ra. | `0.286458` | Trong ví dụ, tempo là 120 BPM nên 0,57 phách kéo dài khoảng 0,29 giây. Tempo thay đổi thì cùng số phách có thể thành số giây khác. |
| `controller` | Mã điều khiển MIDI trên sự kiện controller. Với pedal sustain, mã là 64 (CC64). | `64` | Chỉ có giá trị ở dòng `sustain_pedal`; để trống ở dòng nốt. |
| `controller_value` | Giá trị controller MIDI, thường từ 0 đến 127. Với CC64, 64 trở lên là nhấn; dưới 64 là thả. | `127` | `127` nghĩa pedal nhấn hết. Giá trị `0` là tín hiệu thả pedal hợp lệ, không phải ô trống. |
| `pedal_state` | Trạng thái dễ đọc được suy ra từ giá trị CC64: `down` hoặc `up`. | `down` | Cho biết pedal sustain đang được nhấn hay thả tại thời điểm sự kiện. Các nốt thường để trống trường này. |

### Ví dụ đầy đủ

| Loại dòng | Vị trí | Cao độ / pedal | Thời lượng |
| --- | --- | --- | --- |
| Nốt (`note`) | Ô nhịp `1.734896`, phách `3.939583`, tick `2822` | MIDI `57` = `A3`, velocity `22` | `550` tick = `0.572917` phách = `0.286458` giây |
| Pedal (`sustain_pedal`) | Ô nhịp `6.853125`, phách `4.4125`, tick `22476` | Controller `64`, giá trị `127`, trạng thái `down` | Không có thời lượng ở dòng này; một dòng kế tiếp với trạng thái `up` ghi nhận lúc pedal được thả |

Giá trị trống nghĩa là trường đó không áp dụng cho loại sự kiện ấy. Ví dụ, dòng
nốt không có `controller_value`; dòng pedal không có `pitch_midi`. Phân biệt ô
trống với số `0`: `controller_value = 0` là một sự kiện pedal thả có thật.

## Giới hạn khi diễn giải

- CSV mô tả những sự kiện MIDI được parser đọc, không cho biết người chơi đã tập
  bao nhiêu lần hay chơi đúng/sai.
- Độ dài nốt là thời gian giữ nốt trong MIDI. Khi pedal đang nhấn, âm thanh có
  thể vang tiếp sau thời điểm nốt kết thúc; CSV không kéo dài `duration_*` theo
  phần vang đó.
- Loop region được ghi theo các sự kiện trong vùng gốc, không nhân bản các vòng
  lặp. Nếu project có loop, response API sẽ đưa ra cảnh báo.
- File mẫu có một tempo thiết lập 120 BPM và nhịp 4/4. Với project có đổi tempo
  hoặc số chỉ nhịp, thời gian giây được cộng theo tempo trên từng đoạn; vị trí
  ô nhịp/phách theo số chỉ nhịp tương ứng.
- `velocity` không nên dùng một mình để so sánh âm lượng giữa các nhạc cụ hoặc
  bản thu khác nhau.
