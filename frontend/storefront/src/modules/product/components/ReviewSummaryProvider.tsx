"use client";

import { createContext, useContext, useState, type ReactNode } from "react";
import type { ReviewSummary } from "@/modules/product/types";

const ReviewSummaryContext = createContext<{
  summary?: ReviewSummary;
  setSummary: (summary: ReviewSummary) => void;
} | null>(null);

export function ReviewSummaryProvider({ initialSummary, children }: {
  initialSummary?: ReviewSummary;
  children: ReactNode;
}) {
  const [liveSummary, setSummary] = useState<ReviewSummary>();
  return (
    <ReviewSummaryContext.Provider value={{ summary: liveSummary ?? initialSummary, setSummary }}>
      {children}
    </ReviewSummaryContext.Provider>
  );
}

export function useReviewSummary() {
  return useContext(ReviewSummaryContext);
}
