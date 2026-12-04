"use client";

import { useRef, useState } from "react";
import { ApiRequestError } from "@/modules/api/common";
import { receiveReturnedShipment } from "@/modules/orders/browser-api";
import type { AdminOrderResponse } from "@/modules/orders/types";

const conditions = {
  UNOPENED: "Chưa mở",
  LIKE_NEW: "Còn bán được",
  USED: "Đã qua sử dụng",
  DAMAGED: "Hư hỏng"
};

export function WarehouseReturnForm({ order }: { order: AdminOrderResponse }) {
  const [drafts, setDrafts] = useState<Record<string, { quantity?: number; conditionStatus?: string }>>({});
  const [note, setNote] = useState("");
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    const items = order.items.flatMap(({ id }) => {
      const value = drafts[id];
      return value?.quantity ? [{ orderItemId: id, quantity: value.quantity, conditionStatus: value.conditionStatus ?? "" }] : [];
    });
    if (!items.length || items.some((item) => !item.conditionStatus)) {
      setResult("Nhập số lượng và chọn tình trạng của các mặt hàng thực nhận.");
      return;
    }
    request.current ??= crypto.randomUUID();
    setBusy(true);
    try {
      const receipt = await receiveReturnedShipment(order.id, { requestId: request.current, items, note: note.trim() || undefined });
      setResult(`Đã xác nhận nhận hàng · ${receipt.returnCode}`);
      request.current = null;
      setDrafts({});
      setNote("");
    } catch (error) {
      setResult(error instanceof ApiRequestError
        ? (error.payload as { message?: string } | null)?.message ?? "Không ghi nhận được hàng hoàn."
        : "Không ghi nhận được hàng hoàn. Hãy thử lại.");
    } finally {
      setBusy(false);
    }
  }

  return <details>
    <summary>Nhận kiện hoàn về kho</summary>
    <form onSubmit={(event) => void submit(event)}>
      <fieldset disabled={busy}>
        <legend>Hàng thực nhận từ đơn {order.orderCode}</legend>
        {order.items.map((item) => <div className="admin-inline-form wrap" key={item.id}>
          <span>{item.sku} · {item.productName}</span>
          <label>Số lượng <input className="admin-input" type="number" min={0} max={item.quantity}
            value={drafts[item.id]?.quantity ?? 0} onChange={(event) => {
              const quantity = event.target.valueAsNumber || 0;
              setDrafts((current) => ({ ...current, [item.id]: { ...current[item.id], quantity } }));
            }} /></label>
          <label>Tình trạng <select className="select" value={drafts[item.id]?.conditionStatus ?? ""} onChange={(event) => {
            const conditionStatus = event.target.value;
            setDrafts((current) => ({ ...current, [item.id]: { ...current[item.id], conditionStatus } }));
          }}>
            <option value="">Chọn tình trạng</option>
            {Object.entries(conditions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
        </div>)}
        <label>Ghi chú <input className="admin-input" value={note} maxLength={1000} onChange={(event) => setNote(event.target.value)} /></label>
        <button className="admin-btn secondary">Xác nhận nhận lại hàng</button>
      </fieldset>
    </form>
    {result && <p role="status">{result}</p>}
  </details>;
}
