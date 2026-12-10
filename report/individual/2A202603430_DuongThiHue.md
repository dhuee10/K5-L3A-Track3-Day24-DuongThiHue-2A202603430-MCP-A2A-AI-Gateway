# Báo cáo Day 24 · Track 3 · Duong Thi Hue · 2A202603430

Fork: https://github.com/dhuee10/K5-L3A-Track3-Day24-DuongThiHue-2A202603430-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: 83c9739

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Không có lỗi ngẫu nhiên nên gateway không phát sinh retry hay fallback. |
| `fault=0.05` | 20 | 0 | Với 561 logical requests, 5% lỗi và retry tối đa 3 lần, phần lớn lỗi sẽ được che. |
| `fault=0.2` | 60 | 5 | Tỷ lệ 20% có thể chạm lỗi vượt retry; dự kiến vài case rơi `insufficient_evidence`. |

Sau khi chạy: dự đoán `fault=0.05` sai ở số retry: dự đoán 20 nhưng thực tế 33.
Dự đoán `fault=0.2` sai cả hai phía: thực tế có 121 retry và 0 fallback, trong khi dự đoán
60 retry và 5 fallback. Lý do sai là mỗi logical request có thể cần nhiều server call riêng
và retry che được phần lớn lỗi trước ngưỡng ba lần; lần chạy này không gặp một transient nào
vượt toàn bộ retry.

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | d86ca2608bc5 | 561 | 561 | 0 | 0 | 0 |
| `fault=0.05` | d86ca2608bc5 | 561 | 594 | 33 | 0 | 0 |
| `fault=0.2` | d86ca2608bc5 | 561 | 682 | 121 | 1 | 0 |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Ở điều kiện `fault=0.05`, 561 logical requests tạo 594 server calls và 33 retry; 0 fallback
  cho thấy retry che được mọi lỗi mẫu trong lần chạy này. Ở `fault=0.2`, 561 logical requests
  tạo 682 server calls, 121 retry và 1 final failure, nhưng 0 fallback.
- `server_calls` lớn hơn `requests` 33 lần ở `fault=0.05` và 121 lần ở `fault=0.2` vì mỗi
  retry là một lần gọi MCP bổ sung sau lỗi transient; không tính cache hit hay duplicate join.
- Không có case fallback ở `fault=0.2`, nên không có trường hợp kết luận bị hạ xuống
  `insufficient_evidence` trong lần đo này.

## 2. Naive so với resilient (`day24 simulate`)

| Kịch bản | Naive | Resilient |
|---|---|---|
| happy_path | OK, 4 calls | OK, 4 calls, 0 retry |
| transient_timeout | CRASH sau 2 calls | OK sau 3 calls, 1 retry |
| server_503_twice | CRASH sau 1 call | OK sau 4 calls, 2 retry |
| hung_call | OK sau 2 calls | OK sau 3 calls, 1 retry |
| full_outage | CRASH sau 2 calls | FALLBACK sau 4 calls, 2 retry |
| not_found | CRASH sau 1 call | FALLBACK sau 1 call, 0 retry |
| bad_response | CRASH sau 2 calls | FALLBACK sau 2 calls, 0 retry |
| duplicate_calls | OK sau 5 calls | OK sau 2 calls, 3 deduplicated |
| llm_primary_down | CRASH | OK với secondary |
| llm_bad_json | CRASH | OK với secondary |
| llm_all_down | CRASH | FALLBACK bằng rule |

Một kịch bản naive crash là `server_503_twice`: naive dừng sau một `503` với 1 call, còn
resilient thử lại 2 lần rồi thành công với 4 calls. Cơ chế trong `resilience.py` gồm retry
chỉ cho transient marker hoặc HTTP 429/5xx, exponential backoff + jitter, tối đa 3 attempts
và timeout. Với ba lời gọi trùng `get_order`, idempotency key và in-flight sharing làm chỉ
2 calls thực tế thay cho 5 calls naive.

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

Case `L3A_MOCK_007`: lời khách nói đã trả tiền cho đơn `17730abfa8d9d28e57620c6e99043790`
nhưng không nghe lại. Order agent gọi `get_order` và nhận `found=false`; evidence_ref là
`ev_MOCK_EM6-Z-RNdxlXDmNUZmaqNoPgOrK9THpN`. Vì đây là chứng cứ vắng mặt, không có dữ liệu
thanh toán hay item để kết luận, output là `insufficient_evidence`, confidence 0.15,
không refund và hành động `ESCALATE_TO_MANUAL_REVIEW`.

### 3.2 Một case có `data_conflicts`

Case `L3A_MOCK_021`: khách báo đến muộn 22 ngày. Order, item, shipment và policy evidence
cho thấy giao trễ; shipment có ngày giao khác order nên workflow ghi `data_conflicts`.
Evidence_refs gồm 7 ref, trong đó shipment là `ev_MOCK_Igd7KpItZrscpqpqG2tEFDutLNqEnV1e`
và policy là `ev_MOCK_gPdBtOZ9FjnXO_Vf7JiFaM4weToiKBoS`. Hệ thống chọn shipment làm nguồn
ngày giao authoritative, kết luận `late_delivery_logistics`, trách nhiệm logistics provider
`carrier_loggi`, hoàn 14.10 BRL tiền freight và confidence 0.95.

### 3.3 Một case bạn làm sai hoặc không chắc

Case `L3A_MOCK_002`: lời khách báo giao trễ. Trong phiên phát triển đầu tiên, valid split
payment đã được kiểm trước late branch nên case này từng được ghi `valid_split_payment`.
Sau khi đối chiếu evidence shipment và estimated date, tôi sửa thứ tự ưu tiên để nhánh late
được xử lý trước nhánh split khi lời khách có từ late/delayed/days late. Output cuối là
`late_delivery_logistics`, hoàn 23.70 BRL freight, trách nhiệm `carrier_loggi`, confidence
0.95; evidence shipment là `ev_MOCK_VTv6ksN8bSogAs9wnGJfEBK6u7dBTop1`.

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | Kết luận chỉ phản ánh các trường và tình huống trong world mô phỏng, không đánh giá dữ liệu vận hành thật. |
| Lời khiếu nại sinh từ mẫu câu | Cách phân loại từ khóa có thể thiếu ngữ cảnh; kết luận luôn bị kiểm chứng lại bằng MCP evidence thay vì tin lời khai. |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | Retry và fallback được đo trong điều kiện mô phỏng; chúng không mô phỏng mọi độ trễ hay lỗi của hệ thống thật. |
| Chấm bằng scorer so với đáp án có sẵn | Điểm mô tả mức khớp hợp đồng và evidence của bộ case, không phải đánh giá con người về chất lượng chăm sóc khách hàng. |

## 5. Ghi nhận hỗ trợ

AI đã dùng: GitHub Copilot SDK trong VS Code hỗ trợ viết `solve_case()`, dọn lint, cấu trúc báo cáo
và kiểm chứng lệnh. Tôi đã đọc README, RULES, GUIDE, RUBRIC, mock-server, resilience và CONTRACT
trước khi thay code. Tài liệu đã đọc gồm các tệp hướng dẫn tương ứng trong kho.
Người đã trao đổi: chưa ghi nhận trao đổi cụ thể.

## 6. Bonus (nếu làm)

Không làm bài nâng cao MCP Apps hoặc AG-UI trong phạm vi nộp bắt buộc.
