"use client";

import { formatVariantSize } from "@/modules/ui/variant-size";
import Link from "@/components/ui/OperationsNavigation";
import { CalendarBlank } from "@phosphor-icons/react/CalendarBlank";
import { useEffect, useRef, useState } from "react";
import { postInventoryDocument, saveInventoryDraft } from "@/modules/inventory/browser-api";
import { formatDocumentQuantity, inventoryBaseUnitLabel, inventoryUnitFactor, inventoryUnitLabel, MAX_STOCK_QUANTITY } from "@/modules/inventory/quantity";
import type { DocumentKind, InventoryDocument, InventoryDocumentLine, InventoryItemResponse, InventoryUnit } from "@/modules/inventory/types";
import { inventoryError, stockTime } from "./inventory-view";
import { VariantCombobox } from "./VariantCombobox";
import styles from "./InventoryWorkspace.module.css";

const inputTime = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Ho_Chi_Minh", dateStyle: "short", timeStyle: "short"
});

function localDateTime(at: string | Date) {
  const [date, time] = inputTime.format(new Date(at)).split(" ");
  return `${date.split("-").reverse().join("/")} ${time}`;
}

function toInstant(at: string) {
  const match = at.trim().match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})\s+(\d{1,2}):(\d{2})$/);
  if (!match) return null;
  const [, day, month, year, hour, minute] = match;
  const date = `${year}-${month.padStart(2, "0")}-${day.padStart(2, "0")}`;
  const time = `${hour.padStart(2, "0")}:${minute}`;
  const instant = new Date(`${date}T${time}:00+07:00`);
  if (!Number.isFinite(instant.getTime()) || inputTime.format(instant) !== `${date} ${time}`) return null;
  return instant.toISOString();
}

function VietnamDateTimeInput({ id, label, value, onChange, required }: { id: string; label: string; value: string; onChange: (value: string) => void; required?: boolean }) {
  const picker = useRef<HTMLInputElement>(null);
  const instant = toInstant(value);
  return <div className={styles.dateTimeField}>
    <label htmlFor={id}>{label}</label>
    <div className={styles.dateTimeInput}>
      <input id={id} className="admin-input" type="text" aria-required={required || undefined} placeholder="dd/mm/yyyy HH:mm" value={value} onChange={(event) => onChange(event.target.value)} />
      <button type="button" className={styles.calendarButton} aria-label={`Chọn ${label.toLowerCase()}`} title="Mở lịch" onClick={() => {
        try { picker.current?.showPicker(); } catch { window.document.getElementById(id)?.focus(); }
      }}><CalendarBlank size={19} /></button>
      <input className={styles.nativePicker} ref={picker} type="datetime-local" tabIndex={-1} aria-hidden="true"
        value={instant ? inputTime.format(new Date(instant)).replace(" ", "T") : ""}
        onChange={(event) => onChange(event.target.value ? localDateTime(new Date(`${event.target.value}:00+07:00`)) : "")} />
    </div>
  </div>;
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
    time: Date.parse(line.occurredAt) === Date.parse(initial.header.occurredAt) ? "" : localDateTime(line.occurredAt),
    selected: { variantId: line.variantId, sku: line.sku, productName: line.productName, size: line.size, color: line.color,
      productId: "", productType: line.productType, thumbnail: null, stockQuantity: 0, reservedQuantity: 0, availableQuantity: 0, packaging: line.packaging }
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
  const [expandedTimeRows, setExpandedTimeRows] = useState<Set<string>>(new Set());
  const focusLineRef = useRef<string | null>(null);
  const inbound = kind === "IMPORT";
  const resend = kind === "RESEND";
  const posted = document?.header.postedAt;

  useEffect(() => {
    if (!focusLineRef.current) return;
    window.document.getElementById(`inventory-line-product-${focusLineRef.current}`)?.focus();
    focusLineRef.current = null;
  }, [lines.length]);

  function addLine() {
    if (lines.length >= 100) return;
    const key = crypto.randomUUID();
    focusLineRef.current = key;
    setLines((current) => [...current, { key, variantId: "", quantity: 1, time: "" }]);
    setDirty(true);
  }

  function changeLine(key: string, updates: Partial<FormLine>) {
    setDirty(true);
    setLines((current) => current.map((line) => line.key === key ? { ...line, ...updates } : line));
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    const occurredAt = toInstant(time);
    if (!occurredAt) {
      setFailed(true);
      setMessage("Ngày giờ trên phiếu chưa hợp lệ. Nhập theo dd/mm/yyyy HH:mm (giờ Việt Nam).");
      window.document.getElementById("inventory-document-time")?.focus();
      return;
    }
    const lineTimes = lines.map((line) => inbound && line.time.trim() ? toInstant(line.time) : undefined);
    const invalidTimeIndex = lineTimes.findIndex((value) => value === null);
    if (invalidTimeIndex >= 0) {
      setFailed(true);
      setMessage(`Giờ nhận riêng ở dòng ${invalidTimeIndex + 1} chưa hợp lệ. Nhập theo dd/mm/yyyy HH:mm.`);
      setExpandedTimeRows((current) => new Set([...current, lines[invalidTimeIndex].key]));
      return;
    }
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
      const draft = { id, kind, occurredAt, note: note.trim(), title: title.trim(),
        relatedOrderCode: resend ? relatedOrderCode.trim() : "",
        lines: lines.map((line, index) => ({ variantId: line.variantId, quantity: line.quantity,
          unit: line.unit, unitFactor: line.unitFactor, previousLineId: line.previousLineId,
          occurredAt: lineTimes[index] ?? undefined })) };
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
    {posted && message && <p className="action-message" role={failed ? "alert" : "status"}>{message}</p>}
    {posted && document ? <>
      <p>Đã chốt lúc {stockTime.format(new Date(posted))} · {document.header.postedBy}</p>
      <p>{inbound ? "Nhận hàng" : resend ? "Xuất giao lại" : "Bán tại quầy"} lúc {stockTime.format(new Date(document.header.occurredAt))}</p>
      {document.header.title && <p><strong>Tên phiếu</strong> · {document.header.title}</p>}
      {document.header.relatedOrderCode && <p><strong>Mã đơn gốc</strong> · <Link href={`/orders?status=all&keyword=${encodeURIComponent(document.header.relatedOrderCode)}`}>{document.header.relatedOrderCode}</Link></p>}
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
      <fieldset disabled={busy} className={styles.documentFields}>
        <div className={styles.documentMeta}>
          {!inbound && <label>Loại xuất <select className="select" value={kind} disabled={!!document} onChange={(event) => {
            setKind(event.target.value === "RESEND" ? "RESEND" : "STORE_SALE"); setDirty(true);
          }}>
            <option value="STORE_SALE">Bán trực tiếp</option><option value="RESEND">Giao lại đơn online</option>
          </select></label>}
          <label>Tên phiếu <input className="admin-input" maxLength={160} placeholder={resend ? "Ví dụ: Giao lại lần 2 – H01" : "Nhập tên để dễ tra cứu"}
            value={title} onChange={(event) => { setTitle(event.target.value); setDirty(true); }} /></label>
          {resend && <label>Mã đơn gốc <input className="admin-input" required maxLength={100} placeholder="Ví dụ: ORD-A6603660"
            value={relatedOrderCode} onChange={(event) => { setRelatedOrderCode(event.target.value); setDirty(true); }} /></label>}
          <VietnamDateTimeInput id="inventory-document-time" label={inbound ? "Ngày giờ nhập (VN)" : "Ngày giờ xuất (VN)"} required value={time} onChange={(value) => { setTime(value); setDirty(true); }} />
          <label>Ghi chú <input className="admin-input" maxLength={1000} placeholder="Ghi chú (nếu có)" value={note} onChange={(event) => { setNote(event.target.value); setDirty(true); }} /></label>
        </div>
        <div className={styles.documentToolbar}>
          <strong>Mặt hàng ({lines.length})</strong>
          <div className={styles.documentActions}>
            <button type="button" className="admin-btn secondary" disabled={lines.length >= 100} onClick={addLine}>Thêm mặt hàng</button>
            <button className="admin-btn secondary" disabled={!dirty}>Lưu nháp</button>
            <button type="button" className="admin-btn" disabled={!document || dirty} onClick={() => {
              if (document && !busy) void run(() => postInventoryDocument(id, document.header.revision), "Đã chốt phiếu và cập nhật tồn kho.");
            }}>Chốt phiếu</button>
          </div>
          {message && <p className="action-message" role={failed ? "alert" : "status"}>{message}</p>}
        </div>
        <div className={styles.documentLines}>
        {lines.map((line, index) => {
          const packaging = line.selected?.packaging;
          const unit = line.unit ?? "BASE";
          const factor = line.unitFactor ?? 1;
          const timeExpanded = expandedTimeRows.has(line.key);
          return <div className={`${styles.documentLine}${inbound ? "" : ` ${styles.outboundLine}`}`} key={line.key}>
            <span className={styles.lineNumber}>{index + 1}</span>
            <div className={styles.lineProduct}><label htmlFor={`inventory-line-product-${line.key}`}>Mặt hàng</label>
            <VariantCombobox options={line.selected ? [line.selected, ...options] : options} value={line.variantId}
              inputId={`inventory-line-product-${line.key}`} label={`Mặt hàng dòng ${index + 1}`} placeholder="Tìm mã hàng hoặc tên sản phẩm"
              onChange={(item) => changeLine(line.key, {
                variantId: item.variantId, selected: item, unit: undefined, unitFactor: undefined, previousLineId: undefined
              })} />
            </div>
            <label className={styles.lineQuantity}>Số lượng <input className="admin-input" type="number" min={1} max={Math.floor(MAX_STOCK_QUANTITY / factor)} required value={line.quantity || ""}
              onChange={(event) => changeLine(line.key, { quantity: event.target.valueAsNumber || 0 })} /></label>
            {packaging ? <label className={styles.lineUnit}>Đơn vị <select className="select" value={unit} onChange={(event) => {
              const next = event.target.value as InventoryUnit;
              changeLine(line.key, { unit: next, unitFactor: inventoryUnitFactor(next, packaging), previousLineId: undefined });
            }}>
              {units.map((option) => <option key={option} value={option}>{inventoryUnitLabel(option, packaging.baseUnit)}</option>)}
            </select></label> : <div className={styles.lineUnit}><span>Đơn vị</span><span className={styles.unitValue}>{line.selected ? inventoryBaseUnitLabel(line.selected) : "—"}</span></div>}
            {inbound && <div className={styles.lineTime}><span>Giờ nhận</span><button type="button" className="admin-btn secondary" aria-label={`Giờ nhận riêng dòng ${index + 1}`} aria-expanded={timeExpanded} onClick={() => setExpandedTimeRows((current) => {
              const next = new Set(current);
              if (next.has(line.key)) next.delete(line.key); else next.add(line.key);
              return next;
            })}>{line.time || "Theo phiếu"}</button></div>}
            <button type="button" className={`admin-btn secondary ${styles.lineRemove}`} aria-label={`Bỏ dòng ${index + 1}`} disabled={lines.length <= 1} onClick={() => {
              setLines((current) => current.filter((item) => item.key !== line.key)); setDirty(true);
            }}>Bỏ dòng</button>
            {packaging && unit !== "BASE" && <span className={`table-subtle ${styles.lineExtra}`}>
              Ghi sổ {line.quantity * factor} {packaging.baseUnit}
              {factor !== inventoryUnitFactor(unit, packaging) && ` · Quy cách đã lưu: 1 ${inventoryUnitLabel(unit, packaging.baseUnit)} = ${factor} ${packaging.baseUnit}`}
            </span>}
            {inbound && timeExpanded && <div className={styles.lineExtra}>
              <VietnamDateTimeInput id={`inventory-line-time-${line.key}`} label={`Giờ nhận riêng dòng ${index + 1}`} value={line.time} onChange={(value) => changeLine(line.key, { time: value })} />
              <button type="button" className="admin-btn secondary" onClick={() => {
                changeLine(line.key, { time: "" });
                setExpandedTimeRows((current) => { const next = new Set(current); next.delete(line.key); return next; });
              }}>Dùng giờ trên phiếu</button>
            </div>}
          </div>;
        })}
        </div>
      </fieldset>
    </form>}
  </section>;
}
