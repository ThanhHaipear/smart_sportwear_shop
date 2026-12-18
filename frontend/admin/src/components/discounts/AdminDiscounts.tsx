"use client";

import { useEffect, useRef, useState } from "react";
import { browserApiRequest } from "@/modules/api/browser-client";
import { ApiRequestError } from "@/modules/api/common";

type Target = { id: string; name: string };
type Scope = "PRODUCT" | "CATEGORY";
type Kind = "PERCENT" | "AMOUNT" | "FIXED_PRICE";
type Status = "DRAFT" | "SCHEDULED" | "RUNNING" | "ENDED" | "PAUSED" | "DELETED";
type Schedule = "NOW" | "DAY" | "RANGE";
type Discount = {
  id: string; name: string; scope: Scope; type: Kind; value: number; startsAt: string; endsAt: string;
  status: Status; version: number; flashSale: boolean; stackable: boolean; includeChildren: boolean; targetIds: string[];
};
type Form = {
  name: string; scope: Scope; type: Kind; value: string; targetIds: string[];
  includeChildren: boolean; flashSale: boolean; stackable: boolean; schedule: Schedule; day: string; start: string; end: string;
};
type Preview = {
  productCount: number; variantCount: number; invalidCount: number; previewAt: string;
  conflicts: (Target & { canStack: boolean })[];
  rows: { productId: string; productName: string; sku: string; basePrice: number; proposedPrice: number;
    effectivePrice: number; draftApplied: boolean; appliedCount: number }[];
};
type HistoryEntry = { version: number; occurredAt: string; action: string };

const root = "/api/v1/admin/discounts";
const labels: Record<Status, string> = {
  DRAFT: "Nháp", SCHEDULED: "Đã lên lịch", RUNNING: "Đang chạy", ENDED: "Đã kết thúc",
  PAUSED: "Tạm dừng", DELETED: "Đã xóa",
};
const actionLabels: Record<string, string> = {
  CREATE: "Tạo bản nháp", UPDATE: "Lưu chỉnh sửa", ENABLE: "Bật chương trình", PAUSE: "Tạm dừng", DELETE: "Xóa",
};
const money = new Intl.NumberFormat("vi-VN", { style: "currency", currency: "VND" });
const timestamp = new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", dateStyle: "short", timeStyle: "short" });
const localDateTime = (date: Date) => new Date(date.getTime() + 7 * 3_600_000).toISOString().slice(0, 16);
const emptyForm = (): Form => ({
  name: "", scope: "CATEGORY", type: "PERCENT", value: "", targetIds: [], includeChildren: false,
  flashSale: false, stackable: false, schedule: "RANGE", day: localDateTime(new Date()).slice(0, 10),
  start: localDateTime(new Date()), end: localDateTime(new Date(Date.now() + 86_400_000)),
});
const isActive = (status?: Status) => status === "RUNNING" || status === "SCHEDULED";
const isArchived = (status?: Status) => status === "ENDED" || status === "DELETED";

function errorMessage(reason: unknown) {
  if (!(reason instanceof ApiRequestError)) {
    return reason instanceof Error ? reason.message : "Không thể thực hiện thao tác.";
  }
  const messages: Record<number, string> = {
    400: "Thông tin chương trình chưa hợp lệ. Kiểm tra mức giảm, đối tượng và lịch áp dụng.",
    401: "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.",
    403: "Tài khoản này không có quyền quản lý chương trình giảm giá.",
    404: "Không tìm thấy chương trình. Hãy tải lại danh sách.",
    409: "Chương trình đã thay đổi, lịch đã hết hạn hoặc giá giảm không hợp lệ. Hãy mở lại chương trình và kiểm tra lịch, mức giảm.",
    408: "Máy chủ phản hồi chậm. Hãy kiểm tra danh sách trước khi thử lại.",
  };
  return messages[reason.status] ?? "Không thể xử lý chương trình lúc này. Vui lòng thử lại.";
}

export function AdminDiscounts({ categories, products }: { categories: Target[]; products: Target[] }) {
  const [discounts, setDiscounts] = useState<Discount[]>([]);
  const [selected, setSelected] = useState<Discount | null>(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<Form>(emptyForm);
  const [dirty, setDirty] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [history, setHistory] = useState<HistoryEntry[] | null>(null);
  const [statusFilter, setStatusFilter] = useState<Status | "">("");
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [listState, setListState] = useState<"loading" | "ready" | "error">("loading");
  const [reload, setReload] = useState(0);
  const editorRef = useRef<HTMLElement>(null);
  const listRef = useRef<HTMLElement>(null);
  const previewRef = useRef<HTMLElement>(null);
  const active = isActive(selected?.status);
  const archived = isArchived(selected?.status);
  const locked = active || archived;

  useEffect(() => {
    const controller = new AbortController();
    browserApiRequest<Discount[]>(root, { signal: controller.signal, cache: "no-store" }).then((data) => {
      if (controller.signal.aborted) return;
      setDiscounts(data);
      setListState("ready");
    }).catch((reason: unknown) => {
      if (controller.signal.aborted) return;
      setListState("error");
      setError(errorMessage(reason));
    });
    return () => controller.abort();
  }, [reload]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  };

  const edit = (discount: Discount | null, copy = false) => {
    setEditing(true);
    setSelected(copy ? null : discount);
    setDirty(false);
    setPreview(null);
    setHistory(null);
    setSearch("");
    const newSchedule = emptyForm();
    setForm(discount ? {
      name: discount.name, scope: discount.scope, type: discount.type, value: String(discount.value),
      targetIds: discount.targetIds, includeChildren: discount.includeChildren, flashSale: discount.flashSale, stackable: discount.stackable,
      schedule: copy ? "NOW" : "RANGE",
      day: copy ? newSchedule.day : localDateTime(new Date(discount.startsAt)).slice(0, 10),
      start: copy ? newSchedule.start : localDateTime(new Date(discount.startsAt)),
      end: copy ? newSchedule.end : localDateTime(new Date(discount.endsAt)),
    } : newSchedule);
  };

  const openEditor = (discount: Discount | null, copy = false) => {
    setNotice("");
    edit(discount, copy);
    requestAnimationFrame(() => editorRef.current?.scrollIntoView({ block: "start" }));
  };

  const remember = (discount: Discount) => {
    setDiscounts((current) => current.some((item) => item.id === discount.id)
      ? current.map((item) => item.id === discount.id ? discount : item)
      : [discount, ...current]);
  };

  const update = (values: Partial<Form>) => {
    setForm((current) => ({ ...current, ...values }));
    setDirty(true);
    setPreview(null);
  };

  const payload = () => {
    const startsAt = form.schedule === "NOW" ? new Date() : new Date(
      (form.schedule === "DAY" ? form.day + "T00:00" : form.start) + ":00+07:00",
    );
    const endsAt = form.schedule === "DAY" ? new Date(startsAt.getTime() + 86_400_000) : new Date(form.end + ":00+07:00");
    if (!form.name.trim() || !form.targetIds.length || !Number.isFinite(Number(form.value)) || Number(form.value) <= 0) {
      throw new Error("Nhập tên, giá trị giảm và chọn ít nhất một danh mục hoặc sản phẩm.");
    }
    if (!Number.isFinite(startsAt.getTime()) || !Number.isFinite(endsAt.getTime()) || endsAt <= startsAt) {
      throw new Error("Thời gian kết thúc phải sau thời gian bắt đầu.");
    }
    return {
      name: form.name, scope: form.scope, type: form.type, value: Number(form.value), targetIds: form.targetIds,
      includeChildren: form.includeChildren, flashSale: form.flashSale, stackable: form.stackable, startsAt: startsAt.toISOString(),
      endsAt: endsAt.toISOString(), version: selected?.version,
    };
  };

  const targets = (form.scope === "CATEGORY" ? categories : products)
    .filter((target) => target.name.toLocaleLowerCase("vi").includes(search.toLocaleLowerCase("vi")));
  const visibleDiscounts = discounts.filter((item) => statusFilter ? item.status === statusFilter : item.status !== "DELETED");
  const feedback = <>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </>;

  return (
    <>
      <section ref={listRef} className="card panel">
        <div className="page-title">
          <h2>Lịch sử chương trình</h2>
          <select aria-label="Lọc theo trạng thái" className="admin-input" value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value as Status | "")}>
            <option value="">Chương trình chưa xóa</option>
            {Object.entries(labels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
          <button type="button" className="admin-btn" disabled={busy || listState === "loading"} onClick={() => {
            setError("");
            openEditor(null);
          }}>Tạo chương trình</button>
        </div>
        {!editing && feedback}
        {listState === "loading" && <p role="status">Đang tải chương trình…</p>}
        {listState === "error" && <button type="button" className="admin-btn secondary" disabled={busy}
          onClick={() => { setError(""); setListState("loading"); setReload((value) => value + 1); }}>Tải lại danh sách</button>}
        {listState === "ready" && visibleDiscounts.length === 0 && <p>
          {statusFilter ? "Chưa có chương trình ở trạng thái này." : "Chưa có chương trình. Chọn Tạo chương trình để bắt đầu."}
        </p>}
        {visibleDiscounts.length > 0 &&
        <div style={{ overflowX: "auto" }}>
          <table className="data-table">
            <thead><tr><th>Tên</th><th>Phạm vi</th><th>Mức giảm</th><th>Giờ chạy (UTC+7)</th><th>Trạng thái</th><th>Thao tác</th></tr></thead>
            <tbody>{visibleDiscounts.map((item) => (
              <tr key={item.id}><td>{item.name}</td><td>{item.scope === "CATEGORY" ? "Danh mục" : "Sản phẩm"}</td>
                <td>{item.type === "PERCENT" ? `Giảm ${item.value}%` : `${item.type === "AMOUNT" ? "Giảm" : "Giá"} ${money.format(item.value)}`}
                  {item.stackable && <div className="table-subtle">Cho phép cộng dồn</div>}</td>
                <td>{timestamp.format(new Date(item.startsAt))} – {timestamp.format(new Date(item.endsAt))}</td>
                <td>{labels[item.status]}</td>
                <td><button type="button" className="admin-btn secondary" disabled={busy}
                  onClick={() => void run(async () => openEditor(await browserApiRequest<Discount>(`${root}/${item.id}`, { cache: "no-store" })))}>
                  {isActive(item.status) || isArchived(item.status) ? "Chi tiết" : "Chỉnh sửa"}
                </button></td>
              </tr>
            ))}</tbody>
          </table>
        </div>}
      </section>
      {editing && <section ref={editorRef} className="card panel" style={{ scrollMarginTop: "5rem" }}>
        <div className="page-title">
          <h2>{selected ? selected.name : "Tạo chương trình"}</h2>
          <button type="button" className="admin-btn secondary" disabled={busy} onClick={() => {
            setEditing(false);
            setError("");
            setNotice("");
            listRef.current?.scrollIntoView({ block: "start" });
          }}>Quay về lịch sử</button>
        </div>
        {selected && <p>Trạng thái: <strong>{labels[selected.status]}</strong></p>}
        {active && <p>Tạm dừng chương trình để chỉnh sửa.</p>}
        <form onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            const saved = await browserApiRequest<Discount>(selected ? `${root}/${selected.id}` : root, {
              method: selected ? "PATCH" : "POST", body: JSON.stringify(payload()),
            });
            const created = !selected;
            remember(saved);
            edit(saved);
            setStatusFilter("");
            setNotice(created ? "Đã lưu nháp. Chọn Bật chương trình để áp dụng theo lịch." : "Đã lưu thay đổi.");
          });
        }}>
          <fieldset disabled={busy || locked} style={{ border: 0, padding: 0, display: "grid", gap: "0.8rem" }}>
            <label>Tên chương trình <input className="admin-input" value={form.name} maxLength={200} required onChange={(e) => update({ name: e.target.value })} /></label>
            <label>Phạm vi <select className="admin-input" value={form.scope} onChange={(e) => update({ scope: e.target.value as Scope, targetIds: [] })}>
              <option value="CATEGORY">Danh mục</option><option value="PRODUCT">Sản phẩm</option>
            </select></label>
            {form.scope === "CATEGORY" && <label><input type="checkbox" checked={form.includeChildren}
              onChange={(e) => update({ includeChildren: e.target.checked })} /> Bao gồm danh mục con</label>}
            <label>Tìm mục áp dụng <input className="admin-input" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
            <div style={{ maxHeight: "12rem", overflowY: "auto", display: "grid" }} aria-label="Mục áp dụng">
              {targets.map((target) => <label key={target.id}>
                <input type="checkbox" checked={form.targetIds.includes(target.id)} onChange={(e) => update({
                  targetIds: e.target.checked ? [...form.targetIds, target.id] : form.targetIds.filter((id) => id !== target.id),
                })} /> {target.name}
              </label>)}
            </div>
            <span>Đã chọn {form.targetIds.length} mục</span>
            <label>Cách giảm <select className="admin-input" value={form.type} onChange={(e) => {
              const type = e.target.value as Kind;
              update({ type, stackable: type === "FIXED_PRICE" ? false : form.stackable });
            }}>
              <option value="PERCENT">Giảm theo phần trăm</option><option value="AMOUNT">Trừ tiền trên mỗi sản phẩm</option>
              <option value="FIXED_PRICE">Đặt giá bán cố định</option>
            </select></label>
            <label>Giá trị ({form.type === "PERCENT" ? "%" : "₫"}) <input className="admin-input" type="number" required
              min={form.type === "PERCENT" ? 0.01 : 1} max={form.type === "PERCENT" ? 99.99 : 999999999999}
              step={form.type === "PERCENT" ? 0.01 : 1}
              value={form.value} onChange={(e) => update({ value: e.target.value })} /></label>
            <div>
              <label><input type="checkbox" checked={form.stackable} disabled={form.type === "FIXED_PRICE"}
                onChange={(e) => update({ stackable: e.target.checked })} /> Cho phép cộng dồn</label>
              <p className="table-subtle">Bật ở mỗi chương trình muốn kết hợp. Hệ thống giảm theo phần trăm trước, rồi trừ tiền. Giá bán cố định áp dụng riêng.</p>
            </div>
            <label>Lịch theo giờ Việt Nam (UTC+7) <select className="admin-input" value={form.schedule} onChange={(e) => update({ schedule: e.target.value as Schedule })}>
              <option value="RANGE">Khoảng ngày giờ</option><option value="DAY">Cả ngày</option><option value="NOW">Bắt đầu ngay</option>
            </select></label>
            {form.schedule === "DAY" ? <label>Ngày áp dụng <input className="admin-input" type="date" required
              value={form.day} onChange={(e) => update({ day: e.target.value })} /></label> : <>
              {form.schedule === "RANGE" && <label>Bắt đầu <input className="admin-input" type="datetime-local" required
                value={form.start} onChange={(e) => update({ start: e.target.value })} /></label>}
              <label>Kết thúc <input className="admin-input" type="datetime-local" required
                value={form.end} onChange={(e) => update({ end: e.target.value })} /></label>
            </>}
            <label><input type="checkbox" checked={form.flashSale} onChange={(e) => update({ flashSale: e.target.checked })} /> Hiển thị trong khu Flash Sale</label>
            <div>
              <button type="button" className="admin-btn" onClick={() => void run(async () => {
                setPreview(await browserApiRequest<Preview>(`${root}/preview${selected ? `?id=${selected.id}` : ""}`, {
                  method: "POST", body: JSON.stringify(payload()),
                }));
                requestAnimationFrame(() => previewRef.current?.scrollIntoView({ block: "start" }));
              })}>Xem trước</button>{" "}
              <button type="submit" className="admin-btn">{selected ? "Lưu thay đổi" : "Lưu nháp"}</button>
            </div>
          </fieldset>
        </form>
        {selected && <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "1rem" }}>
          {!archived && <button type="button" className="admin-btn" disabled={busy || dirty}
            onClick={() => void run(async () => {
              const updated = await browserApiRequest<Discount>(`${root}/${selected.id}/status`, {
                method: "POST", body: JSON.stringify({ version: selected.version, enabled: !active }),
              });
              remember(updated);
              edit(updated);
              setStatusFilter("");
              setNotice(active ? "Đã tạm dừng chương trình."
                : updated.status === "SCHEDULED" ? "Đã lên lịch. Chương trình sẽ tự chạy vào giờ bắt đầu."
                : "Chương trình đang chạy.");
            })}>{active ? "Tạm dừng" : selected.status === "PAUSED" ? "Bật lại" : "Bật chương trình"}</button>}
          {selected.status === "ENDED" && <button type="button" className="admin-btn" disabled={busy}
            onClick={() => openEditor(selected, true)}>Áp dụng lại với lịch mới</button>}
          {selected.status !== "DELETED" && <button type="button" className="admin-btn secondary" disabled={busy}
            onClick={() => {
              const effect = active ? " Ưu đãi đang chạy hoặc đã lên lịch sẽ bị hủy." : "";
              if (!window.confirm(`Xóa chương trình “${selected.name}”?${effect}`)) return;
              void run(async () => {
                const removed = await browserApiRequest<Discount>(`${root}/${selected.id}`, {
                  method: "DELETE", query: { version: selected.version },
                });
                remember(removed);
                setEditing(false);
                setSelected(null);
                setPreview(null);
                setStatusFilter("");
                setNotice("Đã xóa chương trình. Bạn có thể xem lại trong bộ lọc Đã xóa.");
                listRef.current?.scrollIntoView({ block: "start" });
              });
            }}>Xóa chương trình</button>}
          <button type="button" className="admin-btn secondary" disabled={busy} aria-expanded={history !== null}
            onClick={() => {
              if (history !== null) {
                setHistory(null);
                return;
              }
              void run(async () => setHistory(await browserApiRequest<HistoryEntry[]>(
                `${root}/${selected.id}/history`, { cache: "no-store" },
              )));
            }}>{history !== null ? "Ẩn nhật ký thay đổi" : "Xem nhật ký thay đổi"}</button>
        </div>}
        {selected && dirty && <p>Lưu thay đổi trước khi bật chương trình.</p>}
        {feedback}
        {history !== null && <section aria-label="Nhật ký thay đổi">
          <h3>Nhật ký thay đổi</h3>
          {history.length ? <ul>{history.map((entry) => (
            <li key={entry.version}>{timestamp.format(new Date(entry.occurredAt))} · {actionLabels[entry.action] ?? entry.action}</li>
          ))}</ul> : <p>Chưa có thao tác nào được ghi lại.</p>}
        </section>}
        </section>}
      {editing && preview && <section ref={previewRef} className="card panel" aria-live="polite" style={{ scrollMarginTop: "5rem" }}>
        <h2>Xem trước</h2>
        <p>{preview.productCount} sản phẩm · {preview.variantCount} mã hàng giảm giá · {preview.invalidCount} mã hàng có giá dưới 1 ₫</p>
        <p>Giá hiệu lực dự kiến lúc {timestamp.format(new Date(preview.previewAt))} (UTC+7).</p>
        {preview.conflicts.length > 0 && <p>Trùng lịch và phạm vi với {preview.conflicts.map((item) =>
          item.canStack ? `${item.name} (có thể cộng dồn)` : item.name).join(", ")}.</p>}
        <div style={{ overflowX: "auto" }}><table className="data-table">
          <thead><tr><th>Sản phẩm</th><th title="Mã riêng của từng phiên bản màu sắc và kích cỡ">Mã hàng (SKU)</th><th>Giá trước</th><th>Giá nếu áp dụng riêng</th><th>Giá hiệu lực dự kiến</th></tr></thead>
          <tbody>{preview.rows.map((row) => <tr key={`${row.productId}-${row.sku}`}>
            <td>{row.productName}</td><td>{row.sku}</td><td>{money.format(row.basePrice)}</td>
            <td>{row.proposedPrice < 1 ? "Mức giảm không hợp lệ" : row.proposedPrice >= row.basePrice ? "Giữ giá hiện tại" : money.format(row.proposedPrice)}</td>
            <td>{money.format(row.effectivePrice)}{row.appliedCount > 1 && ` · Cộng dồn ${row.appliedCount} chương trình`}
              {!row.draftApplied && row.appliedCount > 0 && " · Ưu đãi hiện có tốt hơn hoặc bằng"}</td>
          </tr>)}</tbody>
        </table></div>
      </section>}
    </>
  );
}
