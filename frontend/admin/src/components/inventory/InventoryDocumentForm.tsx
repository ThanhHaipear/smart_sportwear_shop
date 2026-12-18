"use client";

import { formatVariantSize } from "@/modules/ui/variant-size";
import Link from "@/components/ui/OperationsNavigation";
import { useState } from "react";
import { postInventoryDocument, saveInventoryDraft } from "@/modules/inventory/browser-api";
import { formatDocumentQuantity, inventoryUnitFactor, inventoryUnitLabel, MAX_STOCK_QUANTITY } from "@/modules/inventory/quantity";
import type { DocumentKind, InventoryDocument, InventoryDocumentLine, InventoryItemResponse, InventoryUnit } from "@/modules/inventory/types";
import { inventoryError, stockTime } from "./inventory-view";
import { VariantCombobox } from "./VariantCombobox";

const inputTime = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Ho_Chi_Minh", dateStyle: "short", timeStyle: "short"
});

function localDateTime(at: string | Date) {
  return inputTime.format(new Date(at)).replace(" ", "T");
}

function toInstant(at: string) {
  return new Date(`${at}:00+07:00`).toISOString();
}

type FormLine = {
  key: string; variantId: string; quantity: number; time: string; selected?: InventoryItemResponse;
  unit?: InventoryUnit; unitFactor?: number; previousLineId?: string;
};
const units: InventoryUnit[] = ["BASE", "TUBE", "CASE"];

function fromDocumentLine(line: InventoryDocumentLine, initial: InventoryDocument): FormLine {
  return {
    key: line.id, previousLineId: line.id, variantId: line.variantId, quantity: line.entered?.quantity ?? line.quantity,
    unit: line.entered?.unit, unitFactor: line.entered?.factor,
    time: line.occurredAt === initial.header.occurredAt ? "" : localDateTime(line.occurredAt),
    selected: { variantId: line.variantId, sku: line.sku, productName: line.productName, size: line.size, color: line.color,
      productId: "", thumbnail: null, stockQuantity: 0, reservedQuantity: 0, availableQuantity: 0, packaging: line.packaging }
  };
}

export function InventoryDocumentForm({ id, kind: initialKind, initial, options, onSaved, onClose }: {
  id: string;
  kind: DocumentKind;
  initial?: InventoryDocument;
  options: InventoryItemResponse[];
  onSaved: () => void;
  onClose: () => void;
}) {
  const [document, setDocument] = useState(initial);
  const [kind, setKind] = useState(initialKind);
  const [time, setTime] = useState(() => localDateTime(initial?.header.occurredAt ?? new Date()));
  const [note, setNote] = useState(initial?.header.note ?? "");
  const [title, setTitle] = useState(initial?.header.title ?? "");
  const [relatedOrderCode, setRelatedOrderCode] = useState(initial?.header.relatedOrderCode ?? "");
  const [lines, setLines] = useState<FormLine[]>(() => initial
    ? initial.lines.map((line) => fromDocumentLine(line, initial))
    : [{ key: id, variantId: "", quantity: 1, time: "" }]);
  const [dirty, setDirty] = useState(!initial);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);
  const inbound = kind === "IMPORT";
  const resend = kind === "RESEND";
  const posted = document?.header.postedAt;

  function changeLine(key: string, updates: Partial<FormLine>) {
    setDirty(true);
    setLines((current) => current.map((line) => line.key === key ? { ...line, ...updates } : line));
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (lines.some((line) => !line.variantId || !Number.isInteger(line.quantity) || line.quantity < 1)) {
      setFailed(true);
      setMessage("Hãy chọn mã hàng và nhập số lượng lớn hơn 0 cho từng dòng.");
      return;
    }
    if (lines.some((line) => line.quantity * (line.unitFactor ?? 1) > MAX_STOCK_QUANTITY)) {
      setFailed(true);
      setMessage("Số lượng quy đổi vượt giới hạn.");
      return;
    }
    await run(async () => {
      const draft = { id, kind, occurredAt: toInstant(time), note: note.trim(), title: title.trim(),
        relatedOrderCode: resend ? relatedOrderCode.trim() : "",
        lines: lines.map((line) => ({ variantId: line.variantId, quantity: line.quantity,
          unit: line.unit, unitFactor: line.unitFactor, previousLineId: line.previousLineId,
          occurredAt: inbound && line.time ? toInstant(line.time) : undefined })) };
      let saved = await saveInventoryDraft(draft, document?.header.revision);
      // A lost response from draft creation may replay the original draft after the form was edited.
      if (!document && !saved.header.postedAt && (
        Date.parse(saved.header.occurredAt) !== Date.parse(draft.occurredAt) || (saved.header.note ?? "") !== draft.note
        || (saved.header.title ?? "") !== draft.title || (saved.header.relatedOrderCode ?? "") !== draft.relatedOrderCode
        || saved.lines.length !== draft.lines.length || saved.lines.some((line, index) => {
          const input = draft.lines[index];
          return !input || line.variantId !== input.variantId || (line.entered?.quantity ?? line.quantity) !== input.quantity ||
            (line.entered?.unit ?? "BASE") !== (input.unit ?? "BASE") ||
            (line.entered?.factor ?? 1) !== (input.unitFactor ?? 1) ||
            Date.parse(line.occurredAt) !== Date.parse(input.occurredAt ?? draft.occurredAt);
        })
      )) saved = await saveInventoryDraft(draft, saved.header.revision);
      return saved;
    }, "Đã lưu phiếu nháp.");
  }

  async function run(operation: () => Promise<InventoryDocument>, success: string) {
    setBusy(true);
    setMessage("");
    setFailed(false);
    try {
      const updated = await operation();
      setDocument(updated);
      setKind(updated.header.kind);
      setLines(updated.lines.map((line) => fromDocumentLine(line, updated)));
      setTime(localDateTime(updated.header.occurredAt));
      setNote(updated.header.note ?? "");
      setTitle(updated.header.title ?? "");
      setRelatedOrderCode(updated.header.relatedOrderCode ?? "");
      setDirty(false);
      setMessage(success);
      onSaved();
    } catch (failure) {
      setMessage(inventoryError(failure));
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return <section className="card panel">
    <div className="panel-header">
      <h2>{inbound ? "Phiếu nhập kho" : resend ? "Phiếu xuất giao lại" : "Phiếu xuất kho"}{document && ` · ${document.header.documentCode}`}</h2>
      <button type="button" className="admin-btn secondary" onClick={onClose}>Đóng</button>
    </div>
    {message && <p className="action-message" role={failed ? "alert" : "status"}>{message}</p>}
    {posted && document ? <>
      <p>Đã chốt lúc {stockTime.format(new Date(posted))} · {document.header.postedBy}</p>
      <p>{inbound ? "Nhận hàng" : resend ? "Xuất giao lại" : "Bán tại quầy"} lúc {stockTime.format(new Date(document.header.occurredAt))}</p>
      {document.header.title && <p><strong>Tên phiếu</strong> · {document.header.title}</p>}
      {document.header.relatedOrderCode && <p><strong>Mã đơn gốc</strong> · <Link href={`/orders?keyword=${encodeURIComponent(document.header.relatedOrderCode)}`}>{document.header.relatedOrderCode}</Link></p>}
      {document.header.note && <p>{document.header.note}</p>}
      <div className="table-scroll"><table className="data-table">
        <thead><tr><th title="Mã riêng của từng phiên bản màu sắc và kích cỡ">Mã hàng (SKU)</th><th>Sản phẩm</th><th>Kích cỡ / màu</th><th>Số lượng</th>{inbound && <th>Thực nhận</th>}</tr></thead>
        <tbody>{document.lines.map((line) => <tr key={line.id}><td>{line.sku}</td><td>{line.productName}</td>
          <td>{formatVariantSize(line.size) || "–"} / {line.color ?? "–"}</td><td>{formatDocumentQuantity(line.quantity, line.entered)}</td>
          {inbound && <td>{stockTime.format(new Date(line.occurredAt))}</td>}
        </tr>)}</tbody>
      </table></div>
      <div className="admin-inline-form wrap">
        <Link className="admin-btn secondary" href={`/inventory/documents/${id}/print`}>Xem / in phiếu kho</Link>
        {document.header.salesCode && <Link className="admin-btn" href={`/inventory/documents/${id}/print?kind=sale`}>Xem / in phiếu bán hàng</Link>}
      </div>
    </> : <form onSubmit={save}>
      <fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0 }}>
        <div className="admin-inline-form wrap">
          {!inbound && <label>Loại xuất <select className="select" value={kind} disabled={!!document} onChange={(event) => {
            setKind(event.target.value === "RESEND" ? "RESEND" : "STORE_SALE"); setDirty(true);
          }}>
            <option value="STORE_SALE">Bán trực tiếp</option><option value="RESEND">Giao lại đơn online</option>
          </select></label>}
          <label>Tên phiếu <input className="admin-input" maxLength={160} placeholder={resend ? "Ví dụ: Giao lại lần 2 – H01" : "Nhập tên để dễ tra cứu"}
            value={title} onChange={(event) => { setTitle(event.target.value); setDirty(true); }} /></label>
          {resend && <label>Mã đơn gốc <input className="admin-input" required maxLength={100} placeholder="Ví dụ: ORD-A6603660"
            value={relatedOrderCode} onChange={(event) => { setRelatedOrderCode(event.target.value); setDirty(true); }} /></label>}
          <label>{inbound ? "Ngày giờ nhập (VN)" : "Ngày giờ xuất (VN)"} <input className="admin-input" type="datetime-local" required value={time} onChange={(event) => { setTime(event.target.value); setDirty(true); }} /></label>
          <label>Ghi chú <input className="admin-input" maxLength={1000} value={note} onChange={(event) => { setNote(event.target.value); setDirty(true); }} /></label>
        </div>
        {lines.map((line, index) => {
          const packaging = line.selected?.packaging;
          const unit = line.unit ?? "BASE";
          const factor = line.unitFactor ?? 1;
          return <div className="admin-inline-form wrap" key={line.key}>
            <span>Dòng {index + 1}</span>
            <VariantCombobox options={line.selected ? [line.selected, ...options] : options} value={line.variantId}
              onChange={(item) => changeLine(line.key, {
                variantId: item.variantId, selected: item, unit: undefined, unitFactor: undefined, previousLineId: undefined
              })} />
            <label>Số lượng <input className="admin-input" type="number" min={1} max={Math.floor(MAX_STOCK_QUANTITY / factor)} required value={line.quantity || ""}
              onChange={(event) => changeLine(line.key, { quantity: event.target.valueAsNumber || 0 })} /></label>
            {packaging && <label>Đơn vị <select className="select" value={unit} onChange={(event) => {
              const next = event.target.value as InventoryUnit;
              changeLine(line.key, { unit: next, unitFactor: inventoryUnitFactor(next, packaging), previousLineId: undefined });
            }}>
              {units.map((option) => <option key={option} value={option}>{inventoryUnitLabel(option, packaging.baseUnit)}</option>)}
            </select></label>}
            {packaging && unit !== "BASE" && <span className="table-subtle">
              Ghi sổ {line.quantity * factor} {packaging.baseUnit}
              {factor !== inventoryUnitFactor(unit, packaging) && ` · Quy cách đã lưu: 1 ${inventoryUnitLabel(unit, packaging.baseUnit)} = ${factor} ${packaging.baseUnit}`}
            </span>}
            {inbound && <label>Giờ nhận riêng (nếu có) <input className="admin-input" type="datetime-local" value={line.time}
              onChange={(event) => changeLine(line.key, { time: event.target.value })} /></label>}
            <button type="button" className="admin-btn secondary" disabled={lines.length <= 1} onClick={() => {
              setLines((current) => current.filter((item) => item.key !== line.key)); setDirty(true);
            }}>Bỏ dòng</button>
          </div>;
        })}
        <div className="admin-inline-form wrap">
          <button type="button" className="admin-btn secondary" disabled={lines.length >= 100} onClick={() => {
            setLines((current) => [...current, { key: crypto.randomUUID(), variantId: "", quantity: 1, time: "" }]); setDirty(true);
          }}>Thêm mặt hàng</button>
          <button className="admin-btn secondary" disabled={!dirty}>Lưu nháp</button>
          <button type="button" className="admin-btn" disabled={!document || dirty} onClick={() => {
            if (document && !busy) void run(() => postInventoryDocument(id, document.header.revision), "Đã chốt phiếu và cập nhật tồn kho.");
          }}>Chốt phiếu</button>
        </div>
      </fieldset>
    </form>}
  </section>;
}
