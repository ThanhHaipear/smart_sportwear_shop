"use client";

import { useRef, useState } from "react";
import { loadAllPriorityCandidates, loadPriorityCandidates, loadPriorityConfiguration, savePriorityConfiguration } from "@/app/system-config/sales-priority-actions";
import { MAX_PRIORITY_SELECTIONS, priorityChannels, type PriorityCandidate, type PriorityCandidatePage, type PriorityChannel,
  type PriorityConfiguration, type PrioritySearch, type PrioritySelection } from "@/modules/settings/sales-priorities";
import styles from "./SalesPrioritySettings.module.css";

const channels = Object.keys(priorityChannels) as PriorityChannel[];
const dayFormat = new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", dateStyle: "short" });

type DateMode = "all" | "day" | "range";
const defaultSearch: PrioritySearch = { keyword: "", page: 1 };

export function SalesPrioritySettings({ initial, initialCandidates, initialSearchError }: {
  initial: PriorityConfiguration | null;
  initialCandidates: PriorityCandidatePage | null;
  initialSearchError: string;
}) {
  const [configuration, setConfiguration] = useState(initial);
  const [selected, setSelected] = useState<PrioritySelection[]>(initial?.selections ?? []);
  const [typedKeyword, setTypedKeyword] = useState("");
  const [dateMode, setDateMode] = useState<DateMode>("all");
  const [fromDate, setFromDate] = useState("");
  const [throughDate, setThroughDate] = useState("");
  const [search, setSearch] = useState(defaultSearch);
  const [results, setResults] = useState(initialCandidates);
  const [loading, setLoading] = useState(false);
  const [searchError, setSearchError] = useState(initialSearchError);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [selectingAll, setSelectingAll] = useState(false);
  const request = useRef(0);
  const dirty = JSON.stringify(selected) !== JSON.stringify(configuration?.selections ?? []);
  const selectionBusy = saving || selectingAll;

  async function find(query: PrioritySearch) {
    const attempt = ++request.current;
    setLoading(true);
    setSearchError("");
    setSearch(query);
    try {
      const result = await loadPriorityCandidates(query);
      if (attempt !== request.current) return;
      setResults(result.data ?? null);
      setSearchError(result.error ?? "");
    } catch {
      if (attempt === request.current) setSearchError("Không tải được sản phẩm trong kho.");
    } finally {
      if (attempt === request.current) setLoading(false);
    }
  }

  function applyFilters(event: React.FormEvent) {
    event.preventDefault();
    const query = { keyword: typedKeyword.trim(), page: 1 };
    if (dateMode === "range" && fromDate > throughDate) {
      setSearchError("Ngày kết thúc phải từ ngày bắt đầu trở đi.");
      return;
    }
    void find(dateMode === "all" ? query : {
      ...query, from: fromDate, through: dateMode === "day" ? fromDate : throughDate
    });
  }

  function clearFilters() {
    setTypedKeyword("");
    setDateMode("all");
    setFromDate("");
    setThroughDate("");
    void find(defaultSearch);
  }

  function add({ productId, name }: PriorityCandidate) {
    setSelected((current) => current.some((item) => item.productId === productId) || current.length >= MAX_PRIORITY_SELECTIONS
      ? current
      : [...current, { productId, name, channels: [] }]);
    setMessage("");
  }

  async function selectAll() {
    if (loading || selectionBusy || !configuration) return;
    setSelectingAll(true);
    setError("");
    setMessage("");
    try {
      const { keyword, from, through } = search;
      const result = await loadAllPriorityCandidates({ keyword, from, through }, selected.map((item) => item.productId));
      if (!result.data) {
        setError(result.error);
        return;
      }
      const additions = result.data;
      setSelected((current) => [...current, ...additions]);
      setMessage(additions.length ? `Đã chọn thêm ${additions.length} sản phẩm. Hãy chọn kênh cho các sản phẩm mới.`
        : "Đã chọn mọi sản phẩm khớp bộ lọc.");
    } catch {
      setError("Không chọn được tất cả sản phẩm. Vui lòng thử lại.");
    } finally {
      setSelectingAll(false);
    }
  }

  function toggle(productId: string, channel: PriorityChannel) {
    setSelected((current) => current.map((item) => item.productId !== productId ? item : {
      ...item,
      channels: item.channels.includes(channel) ? item.channels.filter((value) => value !== channel) : [...item.channels, channel]
    }));
    setMessage("");
  }

  async function loadOrSave(save: boolean) {
    if (selectionBusy) return;
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const result = save && configuration
        ? await savePriorityConfiguration(configuration.revision, selected.map(({ productId, channels }) => ({ productId, channels })))
        : await loadPriorityConfiguration();
      if (!result.data) {
        setError(result.error ?? "Không xử lý được cấu hình ưu tiên bán.");
        return;
      }
      const updated = result.data;
      setConfiguration(updated);
      setSelected(updated.selections);
      if (save) setMessage("Đã lưu ưu tiên bán.");
    } catch {
      setError(save ? "Không lưu được cấu hình ưu tiên bán." : "Không tải được cấu hình ưu tiên bán.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="card panel">
      <div className="panel-header">
        <div>
          <h2>Ưu tiên theo kênh bán</h2>
          <p className="panel-copy">Lọc sản phẩm còn hàng, rồi chọn kênh ưu tiên cho từng sản phẩm.</p>
        </div>
      </div>
      <div className={styles.layout}>
        <section aria-label="Sản phẩm còn hàng">
          <form className={styles.filters} onSubmit={applyFilters}>
            <div className={styles.search}>
              <label className={styles.keyword}>Tìm sản phẩm
                <input className="admin-input" placeholder="Tên sản phẩm hoặc SKU"
                  value={typedKeyword} onChange={(event) => setTypedKeyword(event.target.value)} />
              </label>
              <label>Ngày nhập
                <select className="select" value={dateMode} onChange={(event) => setDateMode(event.target.value as DateMode)}>
                  <option value="all">Tất cả ngày</option>
                  <option value="day">Một ngày cụ thể</option>
                  <option value="range">Khoảng ngày</option>
                </select>
              </label>
              {dateMode !== "all" && <label>{dateMode === "day" ? "Chọn ngày" : "Từ ngày"}
                <input className="admin-input" type="date" value={fromDate} required onChange={(event) => setFromDate(event.target.value)} />
              </label>}
              {dateMode === "range" && <label>Đến ngày
                <input className="admin-input" type="date" min={fromDate || undefined} value={throughDate} required
                  onChange={(event) => setThroughDate(event.target.value)} />
              </label>}
            </div>
            <div className={styles.buttons}>
              <button className="admin-btn secondary" disabled={loading || selectingAll}>Lọc sản phẩm</button>
              {(typedKeyword || dateMode !== "all" || search.keyword || search.from) &&
                <button type="button" className="admin-btn secondary" disabled={loading || selectingAll} onClick={clearFilters}>Bỏ lọc</button>}
              <button type="button" className="admin-btn secondary" disabled={loading || selectionBusy || !configuration || !!searchError || !results?.items.length}
                title="Chọn toàn bộ kết quả của bộ lọc đang áp dụng" onClick={() => void selectAll()}>
                {selectingAll ? "Đang chọn…" : "Chọn tất cả"}
              </button>
            </div>
          </form>
          {loading && <p role="status">Đang tải sản phẩm…</p>}
          {searchError && <p role="alert">{searchError}</p>}
          {!loading && !searchError && results?.items.length === 0 && <p>Không có sản phẩm còn hàng khớp bộ lọc.</p>}
          {!loading && !searchError && results && <ul className={styles.candidates}>
            {results.items.map((item) => {
              const checked = selected.some((selection) => selection.productId === item.productId);
              return <li key={item.productId}>
                <div>
                  <strong>{item.name}</strong>
                  <p className="table-subtle">{item.available} khả dụng · {item.oldestReceivedAt
                    ? `${search.from || search.through ? "Đợt nhập khớp" : "Nhập từ"} ${dayFormat.format(new Date(item.oldestReceivedAt))}`
                    : "Chưa rõ ngày nhập"}</p>
                </div>
                <button type="button" className="admin-btn secondary" disabled={checked || selectionBusy || !configuration || selected.length >= MAX_PRIORITY_SELECTIONS}
                  aria-label={`Chọn ${item.name}`} onClick={() => add(item)}>{checked ? "Đã chọn" : "Chọn"}</button>
              </li>;
            })}
          </ul>}
          {!loading && !searchError && (search.page > 1 || results?.hasMore) && <div className={styles.buttons}>
            <button type="button" className="admin-btn secondary" disabled={selectingAll || search.page <= 1} onClick={() => void find({ ...search, page: search.page - 1 })}>Trước</button>
            <button type="button" className="admin-btn secondary" disabled={selectingAll || !results?.hasMore} onClick={() => void find({ ...search, page: search.page + 1 })}>Sau</button>
          </div>}
        </section>
        <section className={styles.selection} aria-label="Kênh ưu tiên">
          <h3>Sản phẩm đã chọn{selected.length > 0 ? ` (${selected.length})` : ""}</h3>
          {configuration && selected.length === 0 && <p className="table-subtle">Chọn sản phẩm rồi đánh dấu ít nhất một kênh.</p>}
          {!configuration && <p>Không tải được cấu hình ưu tiên bán.</p>}
          <ul className={styles.selected}>
            {selected.map((item) => <li key={item.productId}>
              <div className={styles.selectionHead}>
                <strong>{item.name}</strong>
                <button type="button" className="admin-btn secondary" disabled={selectionBusy} aria-label={`Bỏ chọn ${item.name}`}
                  onClick={() => { setSelected((current) => current.filter((row) => row.productId !== item.productId)); setMessage(""); }}>Bỏ</button>
              </div>
              <div className={styles.channels}>
                {channels.map((channel) => <label className="admin-check" key={channel}>
                  <input type="checkbox" checked={item.channels.includes(channel)} disabled={selectionBusy} onChange={() => toggle(item.productId, channel)} />
                  {priorityChannels[channel]}
                </label>)}
              </div>
            </li>)}
          </ul>
          <div className={styles.buttons}>
            <button type="button" className="admin-btn secondary" disabled={selectionBusy} onClick={() => void loadOrSave(false)}>Tải lại</button>
            <button type="button" className="admin-btn" disabled={!configuration || !dirty || selectionBusy || selected.some((item) => !item.channels.length)}
              onClick={() => void loadOrSave(true)}>{saving ? "Đang xử lý…" : "Lưu ưu tiên"}</button>
          </div>
          {error && <p role="alert">{error}</p>}
          {message && <p role="status">{message}</p>}
        </section>
      </div>
    </section>
  );
}
