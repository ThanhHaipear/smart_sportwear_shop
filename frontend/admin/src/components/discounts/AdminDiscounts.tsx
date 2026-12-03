"use client";

import { useEffect, useState } from "react";
import { browserApiRequest } from "@/modules/api/browser-client";

type Target = { id: string; name: string };
type Scope = "PRODUCT" | "CATEGORY";
type Kind = "PERCENT" | "AMOUNT" | "FIXED_PRICE";
type Status = "DRAFT" | "SCHEDULED" | "RUNNING" | "ENDED" | "PAUSED";
type Schedule = "NOW" | "DAY" | "RANGE";
type Discount = {
  id: string; name: string; scope: Scope; type: Kind; value: number; startsAt: string; endsAt: string;
  status: Status; version: number; flashSale: boolean; includeChildren: boolean; targetIds: string[];
};
type Form = {
  name: string; scope: Scope; type: Kind; value: string; targetIds: string[];
  includeChildren: boolean; flashSale: boolean; schedule: Schedule; day: string; start: string; end: string;
};
type Preview = {
  productCount: number; variantCount: number; invalidCount: number; conflicts: Target[];
  rows: { productId: string; productName: string; sku: string; basePrice: number; proposedPrice: number }[];
};

const root = "/api/v1/admin/discounts";
const labels: Record<Status, string> = {
  DRAFT: "Nháp", SCHEDULED: "Đã lên lịch", RUNNING: "Đang chạy", ENDED: "Đã kết thúc", PAUSED: "Tạm dừng",
};
const money = new Intl.NumberFormat("vi-VN", { style: "currency", currency: "VND" });
const timestamp = new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", dateStyle: "short", timeStyle: "short" });
const localDateTime = (date: Date) => new Date(date.getTime() + 7 * 3_600_000).toISOString().slice(0, 16);
const emptyForm = (): Form => ({
  name: "", scope: "CATEGORY", type: "PERCENT", value: "", targetIds: [], includeChildren: false,
  flashSale: false, schedule: "RANGE", day: localDateTime(new Date()).slice(0, 10),
  start: localDateTime(new Date()), end: localDateTime(new Date(Date.now() + 86_400_000)),
});

export function AdminDiscounts({ categories, products }: { categories: Target[]; products: Target[] }) {
  const [discounts, setDiscounts] = useState<Discount[]>([]);
  const [selected, setSelected] = useState<Discount | null>(null);
  const [form, setForm] = useState<Form>(emptyForm);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [statusFilter, setStatusFilter] = useState<Status | "">("");
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const locked = selected?.status === "RUNNING" || selected?.status === "SCHEDULED" || selected?.status === "ENDED";

  const refresh = async () => setDiscounts(await browserApiRequest<Discount[]>(root));
  useEffect(() => {
    let mounted = true;
    browserApiRequest<Discount[]>(root).then((data) => {
      if (mounted) setDiscounts(data);
    }).catch((reason: unknown) => {
      if (mounted) setError(reason instanceof Error ? reason.message : "Không tải được chương trình.");
    });
    return () => { mounted = false; };
  }, []);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Không thể thực hiện thao tác.");
    } finally {
      setBusy(false);
    }
  };

  const edit = (discount: Discount | null) => {
    setSelected(discount);
    setPreview(null);
    setSearch("");
    setForm(discount ? {
      name: discount.name, scope: discount.scope, type: discount.type, value: String(discount.value),
      targetIds: discount.targetIds, includeChildren: discount.includeChildren, flashSale: discount.flashSale,
      schedule: "RANGE", day: localDateTime(new Date(discount.startsAt)).slice(0, 10),
      start: localDateTime(new Date(discount.startsAt)), end: localDateTime(new Date(discount.endsAt)),
    } : emptyForm());
  };

  const update = (values: Partial<Form>) => {
    setForm((current) => ({ ...current, ...values }));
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
      includeChildren: form.includeChildren, flashSale: form.flashSale, startsAt: startsAt.toISOString(),
      endsAt: endsAt.toISOString(), version: selected?.version,
    };
  };

  const targets = (form.scope === "CATEGORY" ? categories : products)
    .filter((target) => target.name.toLocaleLowerCase("vi").includes(search.toLocaleLowerCase("vi")));

  return (
    <>
      {error && <p role="alert" className="card panel">{error}</p>}
      {notice && <p role="status" className="card panel">{notice}</p>}
      <section className="card panel">
        <div className="page-title">
          <h2>Chương trình</h2>
          <select aria-label="Lọc theo trạng thái" className="admin-input" value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value as Status | "")}>
            <option value="">Tất cả trạng thái</option>
            {Object.entries(labels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
          <button type="button" className="admin-btn" disabled={busy} onClick={() => edit(null)}>Tạo chương trình</button>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table className="data-table">
            <thead><tr><th>Tên</th><th>Phạm vi</th><th>Mức giảm</th><th>Giờ chạy (UTC+7)</th><th>Trạng thái</th><th>Thao tác</th></tr></thead>
            <tbody>{discounts.filter((item) => !statusFilter || item.status === statusFilter).map((item) => (
              <tr key={item.id}><td>{item.name}</td><td>{item.scope === "CATEGORY" ? "Danh mục" : "Sản phẩm"}</td>
                <td>{item.type === "PERCENT" ? `Giảm ${item.value}%` : `${item.type === "AMOUNT" ? "Giảm" : "Giá"} ${money.format(item.value)}`}</td>
                <td>{timestamp.format(new Date(item.startsAt))} – {timestamp.format(new Date(item.endsAt))}</td>
                <td>{labels[item.status]}</td>
                <td><button type="button" className="admin-btn" disabled={busy}
                  onClick={() => void run(async () => edit(await browserApiRequest<Discount>(`${root}/${item.id}`)))}>Chi tiết</button></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </section>
      <section className="card panel">
        <h2>{selected ? selected.name : "Tạo chương trình"}</h2>
        <form onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            const saved = await browserApiRequest<Discount>(selected ? `${root}/${selected.id}` : root, {
              method: selected ? "PATCH" : "POST", body: JSON.stringify(payload()),
            });
            edit(saved);
            await refresh();
            setNotice("Đã lưu chương trình.");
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
            <label>Cách giảm <select className="admin-input" value={form.type} onChange={(e) => update({ type: e.target.value as Kind })}>
              <option value="PERCENT">Giảm theo phần trăm</option><option value="AMOUNT">Trừ tiền trên mỗi sản phẩm</option>
              <option value="FIXED_PRICE">Đặt giá bán cố định</option>
            </select></label>
            <label>Giá trị ({form.type === "PERCENT" ? "%" : "₫"}) <input className="admin-input" type="number" required
              min={form.type === "PERCENT" ? 0.01 : 1} step={form.type === "PERCENT" ? 0.01 : 1}
              value={form.value} onChange={(e) => update({ value: e.target.value })} /></label>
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
              })}>Xem trước</button>{" "}
              <button type="submit" className="admin-btn">{selected ? "Lưu thay đổi" : "Lưu nháp"}</button>
            </div>
          </fieldset>
        </form>
        {selected && selected.status !== "ENDED" && <button type="button" className="admin-btn" disabled={busy}
          onClick={() => void run(async () => {
            const updated = await browserApiRequest<Discount>(`${root}/${selected.id}/status`, {
              method: "POST", body: JSON.stringify({ version: selected.version, enabled: !locked }),
            });
            edit(updated);
            await refresh();
            setNotice(locked ? "Đã tạm dừng chương trình." : "Đã bật chương trình.");
          })}>{locked ? "Tạm dừng" : "Bật chương trình đã lưu"}</button>}
      </section>
      {preview && <section className="card panel" aria-live="polite">
        <h2>Xem trước</h2>
        <p>{preview.productCount} sản phẩm · {preview.variantCount} SKU giảm giá · {preview.invalidCount} SKU có giá dưới 1 ₫</p>
        {preview.conflicts.length > 0 && <p>Chương trình trùng lịch và phạm vi gồm {preview.conflicts.map((item) => item.name).join(", ")}.</p>}
        <div style={{ overflowX: "auto" }}><table className="data-table">
          <thead><tr><th>Sản phẩm</th><th>SKU</th><th>Giá trước</th><th>Giá dự kiến</th></tr></thead>
          <tbody>{preview.rows.map((row) => <tr key={`${row.productId}-${row.sku}`}>
            <td>{row.productName}</td><td>{row.sku}</td><td>{money.format(row.basePrice)}</td>
            <td>{row.proposedPrice < 1 ? "Mức giảm không hợp lệ" : row.proposedPrice >= row.basePrice ? "Giữ giá hiện tại" : money.format(row.proposedPrice)}</td>
          </tr>)}</tbody>
        </table></div>
      </section>}
    </>
  );
}
