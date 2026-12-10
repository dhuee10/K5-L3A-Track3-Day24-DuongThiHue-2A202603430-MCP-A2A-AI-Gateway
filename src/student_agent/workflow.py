from __future__ import annotations

from typing import Any

from . import OUTPUT_SCHEMA_VERSION
from .resilience import ResilientGateway
from .trace import TraceWriter


async def solve_case(
    case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter
) -> dict[str, Any]:
    cid = case["case_id"]
    order_id = case["referenced_order_ids"][0] if case["referenced_order_ids"] else None
    message = str(case.get("customer_message", "")).lower()
    refs: list[str] = []
    tool_refs: dict[str, list[str]] = {}

    def assign(agent: str, code: str) -> None:
        trace.emit(
            case_id=cid, event_type="task_assigned", actor="coordinator",
            target=agent, decision_code=code,
        )

    def consumed(agent: str, tool: str, evidence: dict[str, Any]) -> None:
        ref = evidence["evidence_ref"]
        if ref not in refs:
            refs.append(ref)
        tool_refs.setdefault(tool, [])
        if ref not in tool_refs[tool]:
            tool_refs[tool].append(ref)
        trace.emit(
            case_id=cid, event_type="tool_result_consumed", actor=agent,
            tool_name=tool, evidence_refs=[ref],
        )

    def handoff(agent: str, code: str) -> None:
        trace.emit(
            case_id=cid, event_type="handoff", actor=agent,
            target="coordinator", decision_code=code,
        )

    def evidence_output(
        *,
        primary_issue: str,
        status: str,
        confidence: float,
        evidence_refs: list[str] | None = None,
        order_ids: list[str] | None = None,
        item_ids: list[str] | None = None,
        seller_ids: list[str] | None = None,
        payment_references: list[str] | None = None,
        shipment_ids: list[str] | None = None,
        causes: list[str] | None = None,
        parties: list[dict[str, Any]] | None = None,
        conflicts: list[dict[str, Any]] | None = None,
        refund_lines: list[dict[str, Any]] | None = None,
        actions: list[str] | None = None,
    ) -> dict[str, Any]:
        lines = refund_lines or []
        total = round(sum(float(line["amount_brl"]) for line in lines), 2)
        return {
            "schema_version": OUTPUT_SCHEMA_VERSION,
            "case_id": cid,
            "assessment": {
                "primary_issue": primary_issue,
                "case_status": status,
                "confidence": confidence,
            },
            "affected_entities": {
                "order_ids": list(dict.fromkeys(order_ids or ([order_id] if order_id else []))),
                "item_ids": list(dict.fromkeys(item_ids or [])),
                "seller_ids": list(dict.fromkeys(seller_ids or [])),
                "payment_references": list(dict.fromkeys(payment_references or [])),
                "shipment_ids": list(dict.fromkeys(shipment_ids or [])),
            },
            "root_cause_analysis": {
                "ranked_causes": [
                    {"cause_code": cause, "rank": rank}
                    for rank, cause in enumerate(causes or ["UNKNOWN_CAUSE"], start=1)
                ],
                "responsible_parties": parties or [{"party_type": "unknown", "party_id": None}],
            },
            "evidence_refs": list(
                dict.fromkeys(evidence_refs if evidence_refs is not None else refs)
            ),
            "data_conflicts": conflicts or [],
            "financial_resolution": {
                "currency": "BRL",
                "recommended_refund_brl": total,
                "refund_lines": lines,
            },
            "resolution_actions": list(dict.fromkeys(actions or [])),
        }

    assign("order-agent", "LOOKUP_ORDER")
    order_outcome = await gateway.try_call("get_order", case_id=cid, order_id=order_id or "")
    if not order_outcome.ok or order_outcome.evidence is None:
        trace.emit(case_id=cid, event_type="verification_completed", actor="verifier",
                   decision_code="INSUFFICIENT_SOURCE", evidence_refs=refs)
        handoff("order-agent", "ORDER_UNAVAILABLE")
        return evidence_output(
            primary_issue="insufficient_evidence", status="needs_investigation", confidence=0.2,
            causes=["SOURCE_UNAVAILABLE"], actions=["ESCALATE_TO_MANUAL_REVIEW"],
        )
    order_evidence = order_outcome.evidence
    consumed("order-agent", "get_order", order_evidence)
    order_data = order_evidence["data"]
    if not order_data.get("found", True):
        handoff("order-agent", "ORDER_NOT_FOUND")
        trace.emit(case_id=cid, event_type="verification_completed", actor="verifier",
                   decision_code="PASS_NOT_FOUND", evidence_refs=refs)
        return evidence_output(
            primary_issue="insufficient_evidence", status="needs_investigation", confidence=0.15,
            order_ids=[], causes=["ORDER_NOT_FOUND"], actions=["ESCALATE_TO_MANUAL_REVIEW"],
        )
    handoff("order-agent", "ORDER_FOUND")

    assign("order-agent", "LOOKUP_ORDER_ITEMS")
    items_outcome = await gateway.try_call(
        "get_order_items", case_id=cid, order_id=order_id or ""
    )
    items_evidence = items_outcome.evidence if items_outcome.ok else None
    items: list[dict[str, Any]] = []
    if items_evidence:
        consumed("order-agent", "get_order_items", items_evidence)
        item_data = items_evidence["data"]
        items = item_data.get("items", []) if isinstance(item_data, dict) else []
    item_ids = [str(item["item_id"]) for item in items if item.get("item_id")]
    seller_ids = list(dict.fromkeys(
        str(item["seller_id"]) for item in items if item.get("seller_id")
    ))

    expected = round(sum(
        float(item.get("price", 0)) + float(item.get("freight_value", 0))
        for item in items
    ), 2)

    assign("payment-agent", "CHECK_PAYMENTS")
    payments_outcome = await gateway.try_call(
        "get_payments", case_id=cid, order_id=order_id or ""
    )
    payments_evidence = payments_outcome.evidence if payments_outcome.ok else None
    payments: list[dict[str, Any]] = []
    if payments_evidence:
        consumed("payment-agent", "get_payments", payments_evidence)
        payments_data = payments_evidence["data"]
        payments = payments_data.get("payments", []) if isinstance(payments_data, dict) else []
    payment_refs = [
        str(payment["payment_reference"]) for payment in payments
        if payment.get("payment_reference")
    ]
    capture_total = round(sum(
        float(payment.get("payment_value", 0))
        for payment in payments
        if payment.get("status", "captured") == "captured"
    ), 2)
    handoff("payment-agent", "PAYMENTS_CHECKED")

    assign("shipment-agent", "CHECK_SHIPMENT")
    shipment_outcome = await gateway.try_call(
        "get_shipment", case_id=cid, order_id=order_id or ""
    )
    shipment_evidence = shipment_outcome.evidence if shipment_outcome.ok else None
    shipment: dict[str, Any] = {}
    shipment_ids: list[str] = []
    if shipment_evidence:
        consumed("shipment-agent", "get_shipment", shipment_evidence)
        shipment = shipment_evidence["data"]
        if shipment.get("shipment_id"):
            shipment_ids = [str(shipment["shipment_id"])]
    handoff("shipment-agent", "SHIPMENT_CHECKED")

    assign("refund-agent", "CHECK_REFUNDS")
    refunds_outcome = await gateway.try_call(
        "get_refunds", case_id=cid, order_id=order_id or ""
    )
    refunds_evidence = refunds_outcome.evidence if refunds_outcome.ok else None
    refunds: list[dict[str, Any]] = []
    if refunds_evidence:
        consumed("refund-agent", "get_refunds", refunds_evidence)
        refunds_data = refunds_evidence["data"]
        refunds = refunds_data.get("refunds", []) if isinstance(refunds_data, dict) else []
    handoff("refund-agent", "REFUNDS_CHECKED")

    conflicts: list[dict[str, Any]] = []
    order_delivered = order_data.get("order_delivered_customer_date")
    shipment_delivered = shipment.get("delivered_at")
    if (
        order_delivered
        and shipment_delivered
        and str(order_delivered)[:10] != str(shipment_delivered)[:10]
    ):
        assign("policy-agent", "RESOLVE_DATA_SOURCE")
        policy_outcome = await gateway.try_call(
            "get_policy", case_id=cid, topic="data_sources"
        )
        policy_evidence = policy_outcome.evidence if policy_outcome.ok else None
        if policy_evidence:
            consumed("policy-agent", "get_policy", policy_evidence)
        handoff("policy-agent", "CARRIER_SOURCE_SELECTED")
        conflicts.append({
            "field": "delivered_at",
            "sources": ["order.order_delivered_customer_date", "shipment.delivered_at"],
            "selected_source": "shipment.delivered_at",
            "resolution_code": "CARRIER_TRACKING_AUTHORITATIVE",
        })

    status = str(order_data.get("order_status", "")).lower()
    primary_issue: str
    case_status = "needs_investigation"
    confidence = 0.7
    causes: list[str] = []
    parties: list[dict[str, Any]] = [{"party_type": "unknown", "party_id": None}]
    refund_lines: list[dict[str, Any]] = []
    actions: list[str] = []

    duplicate_groups: dict[tuple[str, float], list[dict[str, Any]]] = {}
    for payment in payments:
        auth = str(payment.get("authorization_id", ""))
        amount = round(float(payment.get("payment_value", 0)), 2)
        if auth:
            duplicate_groups.setdefault((auth, amount), []).append(payment)
    duplicate_payment = next(
        (group for group in duplicate_groups.values() if len(group) > 1),
        None,
    )

    if refunds:
        latest = refunds[0]
        refund_status = str(latest.get("status", "")).lower()
        if refund_status == "pending":
            primary_issue = "refund_pending"
            case_status = "action_required"
            confidence = 0.9
            causes = ["REFUND_PROCESSING_PENDING"]
            parties = [{"party_type": "payment_provider", "party_id": None}]
            actions = ["WAIT_UNTIL_REFUND_SLA"]
        elif refund_status == "failed":
            primary_issue = "refund_failed"
            case_status = "action_required"
            confidence = 0.95
            amount = round(float(latest.get("amount", capture_total)), 2)
            refund_lines = [{
                "reason_code": "REFUND_PROVIDER_FAILED",
                "amount_brl": amount,
                "entity_id": str(latest.get("refund_id") or order_id),
            }]
            causes = ["PAYMENT_PROVIDER_REFUND_FAILED"]
            parties = [{"party_type": "payment_provider", "party_id": None}]
            actions = ["REISSUE_REFUND"]
        else:
            primary_issue = "insufficient_evidence"
            case_status = "needs_investigation"
            confidence = 0.4
            causes = ["REFUND_STATUS_UNCLEAR"]
            actions = ["ESCALATE_TO_MANUAL_REVIEW"]
    elif status == "canceled" and capture_total > 0:
        primary_issue = "canceled_order_paid"
        case_status = "action_required"
        confidence = 0.95
        refund_lines = [{
            "reason_code": "CANCELED_ORDER_FULL_CAPTURE",
            "amount_brl": capture_total,
            "entity_id": order_id,
        }]
        causes = ["CANCELED_ORDER_STILL_CAPTURED"]
        parties = [{"party_type": "seller", "party_id": seller_ids[0] if seller_ids else None}]
        actions = ["REFUND_FULL_CAPTURE"]
    elif not items and capture_total > 0:
        primary_issue = "unavailable_order_paid"
        case_status = "action_required"
        confidence = 0.9
        refund_lines = [{
            "reason_code": "UNAVAILABLE_ITEM_FULL_CAPTURE",
            "amount_brl": capture_total,
            "entity_id": order_id,
        }]
        causes = ["UNAVAILABLE_ITEM_STILL_CAPTURED"]
        parties = [{"party_type": "seller", "party_id": None}]
        actions = ["REFUND_FULL_CAPTURE"]
    elif duplicate_payment:
        primary_issue = "duplicate_charge"
        case_status = "action_required"
        confidence = 0.95
        duplicate_amount = round(float(duplicate_payment[0].get("payment_value", 0)), 2)
        entity_id = str(duplicate_payment[0].get("payment_reference") or order_id)
        refund_lines = [{
            "reason_code": "DUPLICATE_CAPTURE",
            "amount_brl": duplicate_amount,
            "entity_id": entity_id,
        }]
        causes = ["DUPLICATE_CAPTURE_SAME_AUTHORIZATION"]
        parties = [{"party_type": "payment_provider", "party_id": None}]
        actions = ["REFUND_DUPLICATE_CAPTURE"]
    elif expected > 0 and capture_total > expected:
        primary_issue = "payment_mismatch"
        case_status = "action_required"
        confidence = 0.95
        overcharge = round(capture_total - expected, 2)
        refund_lines = [{
            "reason_code": "OVERCHARGE_DIFFERENCE",
            "amount_brl": overcharge,
            "entity_id": order_id,
        }]
        causes = ["CAPTURED_TOTAL_EXCEEDS_ORDER_VALUE"]
        parties = [{"party_type": "payment_provider", "party_id": None}]
        actions = ["REFUND_OVERCHARGE"]
    elif (
        expected > 0
        and capture_total == expected
        and not any(
            word in message
            for word in ("late", "week late", "days late", "delayed", "not acceptable")
        )
    ):
        primary_issue = "valid_split_payment"
        case_status = "no_action"
        confidence = 0.9
        causes = ["SPLIT_PAYMENT_SUM_MATCHES_ORDER"]
        parties = [{"party_type": "unknown", "party_id": None}]
        actions = ["NO_REFUND"]
    elif any(
        word in message
        for word in ("late", "week late", "days late", "delayed", "not acceptable")
    ):
        delivered = shipment.get("delivered_at")
        estimated = shipment.get("estimated_delivery_date") or order_data.get(
            "order_estimated_delivery_date"
        )
        is_late = False
        if delivered and estimated:
            is_late = str(delivered)[:10] > str(estimated)[:10]
        if is_late:
            handed = shipment.get("handed_to_carrier_at")
            limits = [
                item.get("shipping_limit_date") for item in items
                if item.get("shipping_limit_date")
            ]
            seller_late = False
            if handed and limits:
                handed_dt = str(handed)
                latest_limit = max(str(limit) for limit in limits)
                seller_late = handed_dt > latest_limit
            freight = round(sum(float(item.get("freight_value", 0)) for item in items), 2)
            if seller_late:
                primary_issue = "late_delivery_seller"
                party_type = "seller"
                party_id = seller_ids[0] if seller_ids else None
                cause = "SELLER_HANDOFF_AFTER_SHIPPING_LIMIT"
            else:
                primary_issue = "late_delivery_logistics"
                party_type = "logistics_provider"
                party_id = shipment.get("carrier_id")
                cause = "CARRIER_DELIVERY_AFTER_ESTIMATE"
            case_status = "action_required"
            confidence = 0.95
            if freight > 0:
                refund_lines = [{
                    "reason_code": "LATE_DELIVERY_FREIGHT",
                    "amount_brl": freight,
                    "entity_id": order_id,
                }]
            causes = [cause]
            parties = [{"party_type": party_type, "party_id": party_id}]
            actions = ["REFUND_FREIGHT"]
        else:
            primary_issue = "unsupported_claim"
            case_status = "no_action"
            confidence = 0.9
            causes = ["DELIVERY_CLAIM_NOT_SUPPORTED_BY_EVIDENCE"]
            parties = [{"party_type": "customer", "party_id": None}]
            actions = ["NO_REFUND"]
    elif capture_total > 0 and duplicate_payment is None and expected == 0:
        primary_issue = "insufficient_evidence"
        case_status = "needs_investigation"
        confidence = 0.35
        causes = ["ITEM_VALUE_NOT_AVAILABLE"]
        actions = ["ESCALATE_TO_MANUAL_REVIEW"]
    else:
        primary_issue = "unsupported_claim"
        case_status = "no_action"
        confidence = 0.65
        causes = ["CUSTOMER_CLAIM_NOT_MATCHED_BY_EVIDENCE"]
        parties = [{"party_type": "customer", "party_id": None}]
        actions = ["NO_REFUND"]

    assign("policy-agent", "APPLY_BUSINESS_POLICY")
    policy_topic = {
        "refund_failed": "refund_sla",
        "refund_pending": "refund_sla",
        "late_delivery_seller": "late_delivery",
        "late_delivery_logistics": "late_delivery",
        "duplicate_charge": "payments",
        "payment_mismatch": "payments",
        "valid_split_payment": "payments",
        "canceled_order_paid": "refund",
        "unavailable_order_paid": "refund",
        "unsupported_claim": "late_delivery",
    }.get(primary_issue)
    if policy_topic:
        policy_outcome = await gateway.try_call(
            "get_policy", case_id=cid, topic=policy_topic
        )
        policy_evidence = policy_outcome.evidence if policy_outcome.ok else None
        if policy_evidence:
            consumed("policy-agent", "get_policy", policy_evidence)
    handoff("policy-agent", "POLICY_APPLIED")

    relevant_tools: dict[str, tuple[str, ...]] = {
        "insufficient_evidence": ("get_order",),
        "canceled_order_paid": ("get_order", "get_order_items", "get_payments", "get_policy"),
        "unavailable_order_paid": ("get_order", "get_order_items", "get_payments", "get_policy"),
        "late_delivery_seller": ("get_order", "get_order_items", "get_shipment", "get_policy"),
        "late_delivery_logistics": ("get_order", "get_order_items", "get_shipment", "get_policy"),
        "valid_split_payment": ("get_order_items", "get_payments", "get_policy"),
        "payment_mismatch": ("get_order_items", "get_payments", "get_policy"),
        "duplicate_charge": ("get_payments", "get_policy"),
        "refund_pending": ("get_refunds", "get_policy"),
        "refund_failed": ("get_refunds", "get_policy"),
        "unsupported_claim": ("get_order", "get_shipment", "get_policy"),
    }
    selected_refs = [
        ref
        for tool in relevant_tools.get(primary_issue, ())
        for ref in tool_refs.get(tool, [])
    ]
    selected_refs = list(dict.fromkeys(selected_refs))

    if primary_issue in {
        "duplicate_charge",
        "refund_pending",
        "refund_failed",
        "insufficient_evidence",
    }:
        output_item_ids: list[str] = []
        output_seller_ids: list[str] = []
    elif primary_issue in {"valid_split_payment", "payment_mismatch"}:
        output_item_ids = item_ids
        output_seller_ids = seller_ids
    else:
        output_item_ids = item_ids
        output_seller_ids = seller_ids

    if primary_issue == "insufficient_evidence":
        output_order_ids: list[str] = [] if order_id is None else [order_id]
        output_payment_refs: list[str] = []
        output_shipment_ids: list[str] = []
    elif primary_issue in {"duplicate_charge", "valid_split_payment", "payment_mismatch"}:
        output_order_ids = [order_id] if order_id else []
        output_payment_refs = payment_refs
        output_shipment_ids = [] if primary_issue != "valid_split_payment" else shipment_ids
    elif primary_issue in {"refund_pending", "refund_failed"}:
        output_order_ids = [order_id] if order_id else []
        output_payment_refs = []
        output_shipment_ids = []
    elif primary_issue in {"unsupported_claim", "late_delivery_seller", "late_delivery_logistics"}:
        output_order_ids = [order_id] if order_id else []
        output_payment_refs = [] if primary_issue.startswith("late_delivery") else payment_refs
        output_shipment_ids = shipment_ids
    else:
        output_order_ids = [order_id] if order_id else []
        output_payment_refs = payment_refs
        output_shipment_ids = []

    output = evidence_output(
        primary_issue=primary_issue,
        status=case_status,
        confidence=confidence,
        evidence_refs=selected_refs,
        order_ids=output_order_ids,
        item_ids=output_item_ids,
        seller_ids=output_seller_ids,
        payment_references=output_payment_refs,
        shipment_ids=output_shipment_ids,
        causes=causes,
        parties=parties,
        conflicts=conflicts,
        refund_lines=refund_lines,
        actions=actions,
    )

    verification_ok = True
    total = round(sum(float(line["amount_brl"]) for line in refund_lines), 2)
    if round(output["financial_resolution"]["recommended_refund_brl"], 2) != total:
        verification_ok = False
    if case_status == "no_action" and refund_lines:
        verification_ok = False
    if primary_issue == "insufficient_evidence" and refund_lines:
        verification_ok = False
    if not 0 <= confidence <= 1:
        verification_ok = False
    if not verification_ok:
        primary_issue = "insufficient_evidence"
        case_status = "needs_investigation"
        output = evidence_output(
            primary_issue=primary_issue,
            status=case_status,
            confidence=0.2,
            evidence_refs=selected_refs,
            order_ids=[order_id] if order_id else [],
            causes=["VERIFIER_DOWNGRADED_CONFLICT"],
            parties=[{"party_type": "unknown", "party_id": None}],
            conflicts=conflicts,
            actions=["ESCALATE_TO_MANUAL_REVIEW"],
        )
    trace.emit(
        case_id=cid, event_type="verification_completed", actor="verifier",
        decision_code="PASS" if verification_ok else "DOWNGRADE_INSUFFICIENT_EVIDENCE",
        evidence_refs=selected_refs,
    )
    return output
