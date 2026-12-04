"use client";

import Link from "next/link";
import styles from "./InventoryPrint.module.css";

type PrintLine = {
  id: string;
  sku: string;
  productName: string;
  size: string | null;
  color: string | null;
  quantity: number;
  receivedAt?: string;
};

export function InventoryPrint({ title, code, backHref, lines, fields, note, online = false, inbound = false }: {
  title: string;
  code: string;
  backHref: string;
  lines: PrintLine[];
  fields: { label: string; value: string }[];
  note?: string | null;
  online?: boolean;
  inbound?: boolean;
}) {
  return <main className={`workspace ${styles.layout}`}>
    <div className={styles.actions}>
      <Link className="admin-btn secondary" href={backHref}>Quay lại</Link>
      <button className="admin-btn" onClick={() => window.print()}>In phiếu</button>
    </div>
    <article className={`${styles.sheet} ${online ? styles.online : ""}`}>
      <header>
        <span>{code}</span>
        <h1>{title}</h1>
      </header>
      <dl>{fields.map((field) => <div key={field.label}><dt>{field.label}</dt><dd>{field.value}</dd></div>)}</dl>
      <table>
        <thead><tr><th>SKU</th><th>Sản phẩm</th><th>Size / màu</th><th>Số lượng</th>{inbound && <th>Thực nhận</th>}</tr></thead>
        <tbody>{lines.map((line) => <tr key={line.id}><td>{line.sku}</td><td>{line.productName}</td>
          <td>{line.size ?? "–"} / {line.color ?? "–"}</td><td>{line.quantity}</td>
          {inbound && <td>{line.receivedAt}</td>}
        </tr>)}</tbody>
      </table>
      <footer><strong>Tổng số sản phẩm</strong><strong>{lines.reduce((sum, line) => sum + line.quantity, 0)}</strong></footer>
      {note && <p>Ghi chú · {note}</p>}
    </article>
  </main>;
}
