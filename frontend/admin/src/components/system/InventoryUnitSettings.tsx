"use client";

import { useCallback, useState } from "react";
import { VariantCombobox } from "@/components/inventory/VariantCombobox";
import { inventoryError, useInventoryData } from "@/components/inventory/inventory-view";
import { getInventoryUnits, saveInventoryUnits } from "@/modules/inventory/browser-api";
import { MAX_STOCK_QUANTITY } from "@/modules/inventory/quantity";
import type { InventoryUnitSettings as UnitSettings } from "@/modules/inventory/types";

export function InventoryUnitSettings() {
  const [variantId, setVariantId] = useState("");
  return <section className="card panel" id="quantity-units">
    <div className="panel-header"><h2>Quy đổi số lượng theo SKU</h2></div>
    <p>Đặt số đơn vị mỗi ống và số ống mỗi thùng. Phiếu kho ghi sổ theo đơn vị cơ sở của SKU.</p>
    <fieldset className="admin-inline-form wrap" style={{ border: 0, padding: 0, margin: 0 }}>
      <legend>Chọn SKU</legend>
      <VariantCombobox options={[]} value={variantId} onChange={(item) => setVariantId(item.variantId)} />
    </fieldset>
    {variantId && <SelectedUnits key={variantId} variantId={variantId} />}
  </section>;
}

function SelectedUnits({ variantId }: { variantId: string }) {
  const [version, setVersion] = useState(0);
  const load = useCallback(() => getInventoryUnits(variantId), [variantId]);
  const state = useInventoryData(load, null, version);
  if (state.loading) return <p role="status">Đang tải quy cách…</p>;
  if (!state.data) return <>
    <p role="alert">{state.error}</p>
    <button type="button" className="admin-btn secondary" onClick={() => setVersion(version + 1)}>Tải lại SKU</button>
  </>;
  return <UnitEditor initial={state.data} variantId={variantId} reload={() => setVersion(version + 1)} />;
}

function UnitEditor({ initial, variantId, reload }: { initial: UnitSettings; variantId: string; reload: () => void }) {
  const [settings, setSettings] = useState(initial);
  const [baseUnit, setBaseUnit] = useState(initial.packaging?.baseUnit ?? "quả");
  const [unitsPerTube, setUnitsPerTube] = useState(initial.packaging?.unitsPerTube ?? 0);
  const [tubesPerCase, setTubesPerCase] = useState(initial.packaging?.tubesPerCase ?? 50);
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
      setMessage("Đã lưu quy cách cho SKU.");
    } catch (failure) {
      setError(inventoryError(failure));
    } finally {
      setBusy(false);
    }
  }

  return <form onSubmit={save}>
    <fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0 }}>
      <div className="admin-inline-form wrap">
        <label>Đơn vị cơ sở <input className="admin-input" required maxLength={24} value={baseUnit}
          readOnly={!!settings.packaging} onChange={(event) => setBaseUnit(event.target.value)} /></label>
        <label>Số đơn vị mỗi ống <input className="admin-input" required type="number" min={1} max={MAX_STOCK_QUANTITY}
          value={unitsPerTube || ""} onChange={(event) => setUnitsPerTube(event.target.valueAsNumber || 0)} /></label>
        <label>Số ống mỗi thùng <input className="admin-input" required type="number" min={1} max={MAX_STOCK_QUANTITY}
          value={tubesPerCase || ""} onChange={(event) => setTubesPerCase(event.target.valueAsNumber || 0)} /></label>
      </div>
      {valid && <p>1 ống = {unitsPerTube} {baseUnit.trim()} · 1 thùng = {tubesPerCase} ống = {unitsPerCase} {baseUnit.trim()}</p>}
      {unitsPerCase > MAX_STOCK_QUANTITY && <p role="alert">Số lượng quy đổi của một thùng vượt giới hạn.</p>}
      {!settings.packaging && <>
        <p>Tồn đang ghi {settings.stockQuantity} · Đang giữ {settings.reservedQuantity}. Hãy đối chiếu với số lượng thực tế trước khi bật quy đổi.</p>
        <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
          {" "}Tôi xác nhận số lượng đã ghi của SKU được tính theo đơn vị cơ sở.</label>
      </>}
      <div className="admin-inline-form wrap">
        <button className="admin-btn" disabled={!valid || (!settings.packaging && !confirmed)}>Lưu quy cách</button>
        <button type="button" className="admin-btn secondary" onClick={reload}>Tải lại SKU</button>
      </div>
    </fieldset>
    {error && <p className="action-message" role="alert">{error}</p>}
    {message && <p className="action-message" role="status">{message}</p>}
  </form>;
}
