"use client";

import { formatVariantSize } from "@/modules/ui/variant-size";
import Link from "@/components/ui/OperationsNavigation";
import { formatDocumentQuantity, formatStockQuantity } from "@/modules/inventory/quantity";
import type { EnteredInventoryQuantity } from "@/modules/inventory/types";
import styles from "./InventoryPrint.module.css";

type PrintLine = {
  id: string;
  sku: string;
  productName: string;
  size: string | null;
  color: string | null;
  quantity: number;
  entered?: EnteredInventoryQuantity | null;
  receivedAt?: string;
};

export function InventoryPrint({ title, code, backHref, lines, fields, note, inbound = false }: {
  title: string;
  code: string;
  backHref: string;
  lines: PrintLine[];
  fields: { label: string; value: string }[];
  note?: string | null;
  inbound?: boolean;
}) {
  const totals = new Map<string, number>();
  for (const line of lines) {
    const unit = line.entered?.baseUnit ?? "";
    totals.set(unit, (totals.get(unit) ?? 0) + line.quantity);
  }
  return <main className={`workspace ${styles.layout}`}>
    <div className={styles.actions}>
      <Link className="admin-btn secondary" href={backHref}>Quay lại</Link>
      <button className="admin-btn" onClick={() => window.print()}>In phiếu</button>
    </div>
    <article className={styles.sheet}>
      <header>
        <span>{code}</span>
        <h1>{title}</h1>
      </header>
      <dl>{fields.map((field) => <div key={field.label}><dt>{field.label}</dt><dd>{field.value}</dd></div>)}</dl>
      <table>
        <thead><tr><th title="Mã riêng của từng phiên bản màu sắc và kích cỡ">Mã hàng (SKU)</th><th>Sản phẩm</th><th>Kích cỡ / màu</th><th>Số lượng</th>{inbound && <th>Thực nhận</th>}</tr></thead>
        <tbody>{lines.map((line) => <tr key={line.id}><td>{line.sku}</td><td>{line.productName}</td>
          <td>{formatVariantSize(line.size) || "–"} / {line.color ?? "–"}</td><td>{formatDocumentQuantity(line.quantity, line.entered)}</td>
          {inbound && <td>{line.receivedAt}</td>}
        </tr>)}</tbody>
      </table>
      <footer><strong>Tổng theo đơn vị cơ sở</strong>
        <strong>{Array.from(totals, ([unit, quantity]) => formatStockQuantity(quantity, unit || (totals.size > 1 ? "đơn vị" : ""))).join(" · ")}</strong>
      </footer>
      {note && <p>Ghi chú · {note}</p>}
    </article>
  </main>;
}
