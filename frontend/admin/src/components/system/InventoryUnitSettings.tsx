"use client";

import { useCallback, useState } from "react";
import { VariantCombobox } from "@/components/inventory/VariantCombobox";
import { inventoryError, useInventoryData } from "@/components/inventory/inventory-view";
import { getInventoryUnits, saveInventoryUnits } from "@/modules/inventory/browser-api";
import { MAX_STOCK_QUANTITY } from "@/modules/inventory/quantity";
import type { InventoryUnitSettings as UnitSettings } from "@/modules/inventory/types";
import styles from "./InventoryUnitSettings.module.css";

export function InventoryUnitSettings() {
  const [variantId, setVariantId] = useState("");
  return <section className="card panel" id="quantity-units">
    <div className="panel-header">
      <div>
        <h2>Quy cách đóng gói</h2>
        <p className="panel-copy">Chọn mã hàng cần nhập hoặc xuất theo ống, thùng.</p>
      </div>
    </div>
    <div className={styles.workspace}>
      <fieldset className={styles.sku}>
        <legend>Sản phẩm / mã hàng</legend>
        <VariantCombobox options={[]} value={variantId} onChange={(item) => setVariantId(item.variantId)} />
      </fieldset>
      {variantId && <SelectedUnits key={variantId} variantId={variantId} />}
    </div>
  </section>;
}

function SelectedUnits({ variantId }: { variantId: string }) {
  const [version, setVersion] = useState(0);
  const [addingPackaging, setAddingPackaging] = useState(false);
  const load = useCallback(() => getInventoryUnits(variantId), [variantId]);
  const state = useInventoryData(load, null, version);
  if (state.loading) return <p className={styles.status} role="status">Đang tải quy cách…</p>;
  if (!state.data) return <>
    <p className={styles.status} role="alert">{state.error}</p>
    <div className={styles.actions}>
      <button type="button" className="admin-btn secondary" onClick={() => setVersion(version + 1)}>Tải lại mã hàng</button>
    </div>
  </>;
  if (!state.data.packaging && !addingPackaging) return <div className={styles.stock}>
    <div>
      <p><strong>Đếm theo từng đơn vị</strong></p>
      <p className="table-subtle">Tồn {state.data.stockQuantity} · Đang giữ {state.data.reservedQuantity}</p>
    </div>
    <button type="button" className="admin-btn secondary" onClick={() => setAddingPackaging(true)}>Thiết lập quy cách ống/thùng</button>
  </div>;
  return <UnitEditor initial={state.data} variantId={variantId}
    reload={() => setVersion(version + 1)} cancel={() => setAddingPackaging(false)} />;
}

function UnitEditor({ initial, variantId, reload, cancel }: {
  initial: UnitSettings; variantId: string; reload: () => void; cancel: () => void;
}) {
  const [settings, setSettings] = useState(initial);
  const [baseUnit, setBaseUnit] = useState(initial.packaging?.baseUnit ?? "");
  const [unitsPerTube, setUnitsPerTube] = useState(initial.packaging?.unitsPerTube ?? 0);
  const [tubesPerCase, setTubesPerCase] = useState(initial.packaging?.tubesPerCase ?? 0);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const unitsPerCase = unitsPerTube * tubesPerCase;
  const valid = !!baseUnit.trim() && unitsPerTube > 0 && tubesPerCase > 0 && unitsPerCase <= MAX_STOCK_QUANTITY;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !valid || (!settings.packaging && !confirmed)) return;
    setBusy(true);
    setMessage("");
    setError("");
    try {
      const saved = await saveInventoryUnits(variantId, {
        baseUnit: baseUnit.trim(), unitsPerTube, tubesPerCase,
        expected: settings.packaging, confirmBaseQuantity: confirmed
      });
      setSettings(saved);
      setBaseUnit(saved.packaging?.baseUnit ?? baseUnit);
      setMessage("Đã lưu quy cách cho mã hàng.");
    } catch (failure) {
      setError(inventoryError(failure));
    } finally {
      setBusy(false);
    }
  }

  return <form className={styles.editor} onSubmit={save}>
    <fieldset disabled={busy} className={styles.fields}>
      <div className={styles.quantities}>
        <label>Đơn vị cơ sở <input className="admin-input" required maxLength={24} value={baseUnit}
          readOnly={!!settings.packaging} onChange={(event) => setBaseUnit(event.target.value)} /></label>
        <label>Số đơn vị mỗi ống <input className="admin-input" required type="number" min={1} max={MAX_STOCK_QUANTITY}
          value={unitsPerTube || ""} onChange={(event) => setUnitsPerTube(event.target.valueAsNumber || 0)} /></label>
        <label>Số ống mỗi thùng <input className="admin-input" required type="number" min={1} max={MAX_STOCK_QUANTITY}
          value={tubesPerCase || ""} onChange={(event) => setTubesPerCase(event.target.valueAsNumber || 0)} /></label>
      </div>
      {valid && <p className={styles.conversion}>1 ống = {unitsPerTube} {baseUnit.trim()} · 1 thùng = {tubesPerCase} ống = {unitsPerCase} {baseUnit.trim()}</p>}
      {unitsPerCase > MAX_STOCK_QUANTITY && <p className={styles.status} role="alert">Số lượng quy đổi của một thùng vượt giới hạn.</p>}
      {!settings.packaging && <div className={styles.confirmation}>
        <p className="table-subtle">Tồn đang ghi {settings.stockQuantity} · Đang giữ {settings.reservedQuantity}. Hãy đối chiếu trước khi bật quy đổi.</p>
        <label className="admin-check"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
          Tôi xác nhận số lượng đã ghi của mã hàng được tính theo đơn vị cơ sở.</label>
      </div>}
      <div className={styles.actions}>
        <button className="admin-btn" disabled={!valid || (!settings.packaging && !confirmed)}>Lưu quy cách</button>
        <button type="button" className="admin-btn secondary" onClick={reload}>Tải lại mã hàng</button>
        {!settings.packaging && <button type="button" className="admin-btn secondary" onClick={cancel}>Hủy</button>}
      </div>
    </fieldset>
    {error && <p className="action-message" role="alert">{error}</p>}
    {message && <p className="action-message" role="status">{message}</p>}
  </form>;
}
