"use client";

import { GearSix, Package, Tag } from "@phosphor-icons/react";
import { useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import styles from "./SystemConfigSections.module.css";

const sections = [
  { id: "quantity", label: "Quy đổi số lượng", icon: Package },
  { id: "priority", label: "Ưu tiên bán", icon: Tag },
  { id: "settings", label: "Tham số hệ thống", icon: GearSix }
] as const;

type Section = (typeof sections)[number]["id"];

export function SystemConfigSections({ quantity, priority, settings }: Record<Section, ReactNode>) {
  const [active, setActive] = useState<Section>("quantity");
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const panels = { quantity, priority, settings };

  function moveTab(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number;
    switch (event.key) {
      case "ArrowRight": next = (index + 1) % sections.length; break;
      case "ArrowLeft": next = (index + sections.length - 1) % sections.length; break;
      case "Home": next = 0; break;
      case "End": next = sections.length - 1; break;
      default: return;
    }
    event.preventDefault();
    setActive(sections[next].id);
    tabs.current[next]?.focus();
  }

  return <div className={styles.workspace}>
    <div className={styles.tabList} role="tablist" aria-label="Nhóm cấu hình">
      {sections.map(({ id, label, icon: Icon }, index) => (
        <button key={id} id={`config-tab-${id}`} type="button" role="tab"
          ref={(node) => { tabs.current[index] = node; }}
          aria-selected={active === id} aria-controls={`config-panel-${id}`}
          tabIndex={active === id ? 0 : -1} className={styles.tab}
          onClick={() => setActive(id)} onKeyDown={(event) => moveTab(event, index)}>
          <Icon size={18} aria-hidden />
          {label}
        </button>
      ))}
    </div>
    {sections.map(({ id }) => (
      <div key={id} className={styles.panel} id={`config-panel-${id}`} role="tabpanel"
        aria-labelledby={`config-tab-${id}`} hidden={active !== id}>
        {panels[id]}
      </div>
    ))}
  </div>;
}
