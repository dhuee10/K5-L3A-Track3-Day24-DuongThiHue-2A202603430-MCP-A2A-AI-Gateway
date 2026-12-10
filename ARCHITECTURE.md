# Architecture Record · Day 24 · Track 3

Tài liệu này mô tả thiết kế đã triển khai cùng source. Mục tiêu là mô tả các
quyết định có thể kiểm chứng, không ghi prompt bí mật hoặc chain-of-thought.

## 1. System overview

Mỗi case được CLI đọc từ `inputs/<case_id>.json` và truyền cùng `case_id` cho `solve_case()`.
Coordinator ghi `task_assigned`, gọi MCP chỉ thông qua `ResilientGateway`, và chuyển dữ liệu
theo case cho các specialist. Order, item, payment, shipment và refund agent chỉ truy cập miền
dữ liệu của mình. Policy agent đọc chính sách nghiệp vụ. Verifier không gọi tool; nó kiểm tiền,
evidence, entity và confidence trước khi ghi `verification_completed` và trả output.
CLI ghi `case_received`/`case_finalized` và cất output cùng trace.

```text
Input
  -> Coordinator
  -> Order/Item agent -> MCP
  -> Payment agent -> MCP
  -> Shipment agent -> MCP
  -> Refund agent -> MCP
  -> Policy agent -> MCP
  -> Verifier -> Output
                  -> Trace
```

## 2. Agent ownership

| Actor | Input | Trách nhiệm | Output/handoff |
| --- | --- | --- | --- |
| Coordinator | `case`, `gateway`, `trace` | Chọn thứ tự điều tra, ghép evidence, tạo output và giao việc | `task_assigned`, `handoff`, output |
| Order/item | `case_id`, `order_id` | Gọi `get_order` và `get_order_items`; xác định tồn tại đơn, trạng thái, item, seller và giá trị hàng/ship | `ORDER_FOUND`, `ORDER_NOT_FOUND` |
| Payment | `case_id`, `order_id` | Gọi `get_payments`; kiểm capture trùng, split hợp lệ và thu thừa | Kết quả thanh toán và evidence_refs |
| Shipment | `case_id`, `order_id` | Gọi `get_shipment`; đối chiếu bàn giao, giao tới và ngày dự kiến | Kết quả giao hàng và evidence_refs |
| Refund | `case_id`, `order_id` | Gọi `get_refunds`; xác định pending hoặc failed | Kết quả hoàn tiền và evidence_refs |
| Policy | `case_id`, `topic` | Gọi `get_policy(topic)` cho refund, payments, refund_sla, late_delivery hoặc data_sources | Luật nghiệp vụ đã áp dụng |
| Verifier | Output nháp, evidence_refs, entity | Kiểm tổng tiền, trạng thái, confidence, ref và entity; có thể hạ cấp kết luận | `PASS` hoặc `DOWNGRADE_INSUFFICIENT_EVIDENCE` |

## 3. Giao tiếp giữa các agent

Giao tiếp là giao việc ngắn theo `case_id`: coordinator phát `task_assigned` với
`target` và `decision_code`, specialist gọi đúng một miền tool rồi phát
`tool_result_consumed` kèm `evidence_ref` đã dùng và `handoff` kèm decision code.
Không truyền chuỗi suy luận hay dữ liệu cá nhân qua trace. Các vòng chạy tuần tự,
không có vòng lặp back-and-forth. Timeout/retry nằm trong `ResilientGateway`; mỗi
case chấm dứt sau verifier hoặc fallback.

## 4. Evidence lifecycle

Mọi MCP response đã được `mcp_gateway.py` kiểm schema evidence trước khi specialist
nhận. Chỉ `evidence_ref` thực tế của response được lưu trong danh sách `refs` theo
case và chỉ dùng ref đó trong output. `tool_result_consumed` được phát ngay khi agent
sử dụng evidence để suy luận. Cache gateway theo case/tool/args; `forget_case()` loại
bỏ cache khi case kết thúc, nên evidence không tái sử dụng giữa các case.

## 5. Failure policy

| Failure | Retry? | Fallback | Trace event/code |
| --- | --- | --- | --- |
| MCP timeout / 5xx / 429 | Có: tối đa 3 lần, exponential backoff + jitter, `call_timeout` 60s (`resilience.py`) | Hết lần retry thì `GatewayError(transient)`, case ra `insufficient_evidence` (`fallback.py`) | `verification_completed`, `FALLBACK_TOOL_TRANSIENT` |
| Not found | Không: cache âm theo idempotency key | `try_call` để agent hạ cấp kết luận, hoặc fallback của CLI | `FALLBACK_TOOL_NOT_FOUND` |
| Response sai evidence contract | Không | Fallback, không dùng dữ liệu đó | `FALLBACK_TOOL_INVALID_RESPONSE` |
| LLM lỗi / timeout / JSON hỏng | Failover qua provider kế tiếp, circuit breaker (`llm_gateway.py`) | Rule fallback bắt buộc | Không trace prompt; ghi `provider` vào attributes nếu cần |
| Source conflict | Không retry riêng; lấy `get_policy("data_sources")` | Dùng shipment là nguồn ngày giao authoritative, ghi nguồn đã chọn và mã resolution | `CARRIER_SOURCE_SELECTED` |
| Invalid specialist result | Không; dữ liệu response đã hợp schema | Downgrade hoặc bỏ claim thiếu entity; không đoán tiền | `DOWNGRADE_INSUFFICIENT_EVIDENCE` |

Kiểm thử offline: `day24 simulate` và `pytest` (xem `docs/resilience.md`).

Retry phải có giới hạn và idempotent. Không chuyển missing evidence thành dữ liệu phỏng đoán.

## 6. Verification invariants

Trước khi finalize, verifier kiểm:

1. tổng `refund_lines[].amount_brl` bằng `recommended_refund_brl` làm tròn 2 chữ số;
2. `no_action` không có refund và `insufficient_evidence` không có refund;
3. mọi ref trong output thuộc một case và đã xuất hiện trong gateway/audit;
4. order, item, seller, payment và shipment đều lấy từ evidence cùng case;
5. responsibility và action nhất quán với primary issue;
6. confidence thuộc [0,1] và kết luận thiếu nguồn có confidence thấp;
7. output đã qua JSON Schema.

Nếu invariant fail, kết luận hạ cấp thành `insufficient_evidence`,
`needs_investigation`, không hoàn tiền và hành động manual review.

## 7. Reproducibility

Lệnh chạy mặc định dùng dependency được pin trong `pyproject.toml`, MCP local trên
`127.0.0.1:8001/mcp` và Bearer key trong `.env` (không ghi key vào tài liệu).
Không dùng LLM hay random seed cho rule-based solver. Chạy toàn bộ 100 case tuần tự
bằng `day24 run --note "<điều kiện>"`; server local có thể chạy không lỗi hoặc inject
fault 0.05/0.2. Server/API tệp dữ liệu không được đọc trực tiếp bởi `workflow.py`.
