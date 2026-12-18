"use client";

import { formatVariantSize, normalizeVariantSize } from "@/modules/ui/variant-size";
import Image from "next/image";
import { useDeferredValue, useEffect, useRef, useState } from "react";
import { listInventoryPage } from "@/modules/inventory/browser-api";
import { formatStockQuantity, inventoryBaseUnitLabel } from "@/modules/inventory/quantity";
import { catalogImageSrc } from "@/modules/ui/image-url";
import type { InventoryItemResponse } from "@/modules/inventory/types";
import { NO_IMAGE } from "@/modules/ui/placeholder";

function variantLabel(item: InventoryItemResponse) {
  const variant = item.size || item.color ? ` · ${formatVariantSize(item.size) || "-"}/${item.color ?? "-"}` : "";
  return `${item.sku} · ${item.productName}${variant}`;
}

// Single search box that doubles as the dropdown trigger: typing filters the
// option list shown right below the input instead of relying on a separate
// search field next to a plain <select>.
export function VariantCombobox({
  options,
  value,
  onChange,
  inputId,
  label = "Chọn mã hàng",
  placeholder = "Tìm mã hàng, tên sản phẩm, kích cỡ, màu"
}: {
  options: InventoryItemResponse[];
  value: string;
  onChange: (item: InventoryItemResponse) => void;
  inputId?: string;
  label?: string;
  placeholder?: string;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState(options);
  const [selectedItem, setSelectedItem] = useState<InventoryItemResponse | null>(options.find((item) => item.variantId === value) ?? null);
  const [loading, setLoading] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const deferredQuery = useDeferredValue(query);

  const selected = selectedItem?.variantId === value
    ? selectedItem
    : options.find((item) => item.variantId === value) ?? null;

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const page = await listInventoryPage(1, 20, normalizeVariantSize(deferredQuery.trim()) || undefined);
        if (!cancelled) setResults(page.items);
      } catch {
        if (!cancelled) setResults([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [deferredQuery, open]);

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }

    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  function selectItem(item: InventoryItemResponse) {
    setSelectedItem(item);
    onChange(item);
    setQuery("");
    setOpen(false);
  }

  return (
    <div className="combobox" ref={containerRef}>
      <input
        id={inputId}
        className="admin-input combobox-input"
        aria-label={label}
        placeholder={placeholder}
        title={selected ? variantLabel(selected) : undefined}
        value={open ? query : (selected ? variantLabel(selected) : "")}
        onFocus={() => {
          setQuery("");
          setOpen(true);
        }}
        onChange={(event) => {
          setQuery(event.target.value);
          setOpen(true);
        }}
      />
      {open ? (
        <div className="combobox-list">
          {loading ? (
            <div className="combobox-empty">Đang tìm...</div>
          ) : results.length === 0 ? (
            <div className="combobox-empty">Không tìm thấy biến thể phù hợp</div>
          ) : (
            results.map((item) => (
              <button
                type="button"
                key={item.variantId}
                className={`combobox-option${item.variantId === value ? " active" : ""}`}
                onClick={() => selectItem(item)}
              >
                <Image
                  className="combobox-thumb"
                  src={catalogImageSrc(item.thumbnail, NO_IMAGE)}
                  alt={item.productName}
                  width={40}
                  height={40}
                  unoptimized
                  onError={(event) => {
                    const img = event.currentTarget as HTMLImageElement;
                    if (img.src !== NO_IMAGE) {
                      img.src = NO_IMAGE;
                    }
                  }}
                />
                <span className="combobox-option-text">
                  <strong>{item.productName}</strong>
                  <span className="table-subtle">
                    {item.sku}
                    {item.size || item.color ? ` · ${formatVariantSize(item.size) || "-"}/${item.color ?? "-"}` : ""}
                  </span>
                </span>
                <span className={`combobox-stock${item.availableQuantity <= 0 ? " empty" : ""}`}>
                  <strong>{formatStockQuantity(item.availableQuantity, inventoryBaseUnitLabel(item))}</strong>
                  <small>khả dụng</small>
                </span>
              </button>
            ))
          )}
        </div>
      ) : null}
    </div>
  );
}
