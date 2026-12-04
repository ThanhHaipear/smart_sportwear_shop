"use client";

import { useEffect, useState } from "react";
import { browserApiRequest } from "@/modules/api/browser-client";
import { ApiRequestError } from "@/modules/api/common";
import { adminEndpoints } from "@/modules/api/endpoints";
import { priorityChannels, type PriorityCandidate, type PriorityCandidatePage, type PriorityChannel,
  type PriorityConfiguration, type PrioritySelection } from "@/modules/settings/sales-priorities";
import styles from "./SalesPrioritySettings.module.css";

const channels = Object.keys(priorityChannels) as PriorityChannel[];
const dayFormat = new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", dateStyle: "short" });

function messageFor(error: unknown, fallback: string) {
  return error instanceof ApiRequestError ? (error.payload as { message?: string } | null)?.message ?? fallback : fallback;
}

export function SalesPrioritySettings({ initial }: { initial: PriorityConfiguration | null }) {
  const [configuration, setConfiguration] = useState(initial);
  const [selected, setSelected] = useState<PrioritySelection[]>(initial?.selections ?? []);
  const [typedKeyword, setTypedKeyword] = useState("");
  const [search, setSearch] = useState({ keyword: "", page: 1 });
  const [results, setResults] = useState<PriorityCandidatePage | null>(null);
  const [loading, setLoading] = useState(true);
  const [searchError, setSearchError] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const dirty = JSON.stringify(selected) !== JSON.stringify(configuration?.selections ?? []);

  useEffect(() => {
    const controller = new AbortController();
    browserApiRequest<PriorityCandidatePage>(adminEndpoints.salesPriorityCandidates, {
      query: search, signal: controller.signal, cache: "no-store"
    }).then((data) => {
      if (controller.signal.aborted) return;
      setResults(data);
      setLoading(false);
      setSearchError("");
    }, (failure: unknown) => {
      if (controller.signal.aborted) return;
      setLoading(false);
      setSearchError(messageFor(failure, "Không tải được sản phẩm trong kho."));
    });
    return () => controller.abort();
  }, [search]);

  function find(keyword: string, page: number) {
    setLoading(true);
    setSearchError("");
    setSearch({ keyword, page });
  }

  function add({ productId, name }: PriorityCandidate) {
    setSelected((current) => current.some((item) => item.productId === productId) || current.length >= 60
      ? current
      : [...current, { productId, name, channels: [] }]);
    setMessage("");
  }

  function toggle(productId: string, channel: PriorityChannel) {
    setSelected((current) => current.map((item) => item.productId !== productId ? item : {
      ...item,
      channels: item.channels.includes(channel) ? item.channels.filter((value) => value !== channel) : [...item.channels, channel]
    }));
    setMessage("");
  }

  async function loadOrSave(save: boolean) {
    if (saving) return;
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const updated = await browserApiRequest<PriorityConfiguration>(adminEndpoints.salesPriorities, save ? {
        method: "PATCH", body: JSON.stringify({ revision: configuration?.revision,
          selections: selected.map(({ productId, channels }) => ({ productId, channels })) })
      } : { cache: "no-store" });
      setConfiguration(updated);
      setSelected(updated.selections);
      if (save) setMessage("Đã lưu ưu tiên bán.");
    } catch (failure) {
      setError(messageFor(failure, save ? "Không lưu được cấu hình ưu tiên bán." : "Không tải được cấu hình ưu tiên bán."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="card panel">
      <div className="panel-header">
        <div>
          <h2>Ưu tiên bán sản phẩm</h2>
          <p className="panel-copy">Chọn sản phẩm còn hàng theo ngày nhập và lưu các kênh dự kiến để kết nối sau.</p>
        </div>
      </div>
      <div className={styles.layout}>
        <section aria-label="Sản phẩm còn hàng">
          <form className={styles.search} onSubmit={(event) => { event.preventDefault(); find(typedKeyword.trim(), 1); }}>
            <input className="admin-input" aria-label="Tên sản phẩm hoặc SKU" placeholder="Tìm tên sản phẩm hoặc SKU"
              value={typedKeyword} onChange={(event) => setTypedKeyword(event.target.value)} />
            <button className="admin-btn secondary">Tìm</button>
          </form>
          {loading && <p role="status">Đang tải sản phẩm…</p>}
          {searchError && <p role="alert">{searchError}</p>}
          {!loading && !searchError && results?.items.length === 0 && <p>Không tìm thấy sản phẩm còn hàng.</p>}
          {!loading && !searchError && results && <ul className={styles.candidates}>
            {results.items.map((item) => {
              const checked = selected.some((selection) => selection.productId === item.productId);
              return <li key={item.productId}>
                <div>
                  <strong>{item.name}</strong>
                  <p className="table-subtle">{item.available} khả dụng · {item.oldestReceivedAt
                    ? `Nhập từ ${dayFormat.format(new Date(item.oldestReceivedAt))}` : "Chưa rõ ngày nhập"}</p>
                </div>
                <button type="button" className="admin-btn secondary" disabled={checked || saving || !configuration || selected.length >= 60}
                  aria-label={`Chọn ${item.name}`} onClick={() => add(item)}>{checked ? "Đã chọn" : "Chọn"}</button>
              </li>;
            })}
          </ul>}
          {!loading && !searchError && (search.page > 1 || results?.hasMore) && <div className={styles.buttons}>
            <button type="button" className="admin-btn secondary" disabled={search.page <= 1} onClick={() => find(search.keyword, search.page - 1)}>Trước</button>
            <button type="button" className="admin-btn secondary" disabled={!results?.hasMore} onClick={() => find(search.keyword, search.page + 1)}>Sau</button>
          </div>}
        </section>
        <section className={styles.selection} aria-label="Kênh ưu tiên">
          <h3>Sản phẩm đã chọn</h3>
          {configuration && selected.length === 0 && <p className="table-subtle">Chọn sản phẩm rồi đánh dấu ít nhất một kênh.</p>}
          {!configuration && <p>Không tải được cấu hình ưu tiên bán.</p>}
          <ul className={styles.selected}>
            {selected.map((item) => <li key={item.productId}>
              <div className={styles.selectionHead}>
                <strong>{item.name}</strong>
                <button type="button" className="admin-btn secondary" disabled={saving} aria-label={`Bỏ chọn ${item.name}`}
                  onClick={() => { setSelected((current) => current.filter((row) => row.productId !== item.productId)); setMessage(""); }}>Bỏ</button>
              </div>
              <div className={styles.channels}>
                {channels.map((channel) => <label className="admin-check" key={channel}>
                  <input type="checkbox" checked={item.channels.includes(channel)} disabled={saving} onChange={() => toggle(item.productId, channel)} />
                  {priorityChannels[channel]}
                </label>)}
              </div>
            </li>)}
          </ul>
          <div className={styles.buttons}>
            <button type="button" className="admin-btn secondary" disabled={saving} onClick={() => void loadOrSave(false)}>Tải lại</button>
            <button type="button" className="admin-btn" disabled={!configuration || !dirty || saving || selected.some((item) => !item.channels.length)}
              onClick={() => void loadOrSave(true)}>{saving ? "Đang xử lý…" : "Lưu ưu tiên"}</button>
          </div>
          {error && <p role="alert">{error}</p>}
          {message && <p role="status">{message}</p>}
        </section>
      </div>
    </section>
  );
}
