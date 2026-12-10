# Báo cáo Day 24 · Track 3 · Duong Thi Hue · 2A202603430

Fork: https://github.com/dhuee10/K5-L3A-Track3-Day24-DuongThiHue-2A202603430-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: sẽ cập nhật sau commit này

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Không có lỗi ngẫu nhiên nên gateway không phát sinh retry hay fallback. |
| `fault=0.05` | 20 | 0 | Với 561 logical requests, 5% lỗi và retry tối đa 3 lần, phần lớn lỗi sẽ được che. |
| `fault=0.2` | 60 | 5 | Tỷ lệ 20% có thể chạm lỗi vượt retry; dự kiến vài case rơi `insufficient_evidence`. |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

Phần đối chiếu sẽ được điền bằng số đo thực tế sau khi chạy ba điều kiện.

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | <điền bằng SHA từ runs.csv> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.05` | <điền bằng SHA từ runs.csv> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.2` | <điền bằng SHA từ runs.csv> | <điền> | <điền> | <điền> | <điền> | <điền> |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? <điền sau thí nghiệm>
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? <điền sau thí nghiệm>
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? <điền sau thí nghiệm>

## 2. Naive so với resilient (`day24 simulate`)

<điền bảng kết quả `day24 simulate`>

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó:
<điền sau `day24 simulate`>

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

<điền case_id và phân tích sau khi mở output và trace>

### 3.2 Một case có `data_conflicts`

<điền case_id và phân tích; nếu bộ output không có conflict, đổi bằng case giao trễ và ghi rõ>

### 3.3 Một case bạn làm sai hoặc không chắc

<điền case_id, vì sao sai hoặc không chắc, sẽ sửa thế nào>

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
