export const priorityChannels = {
  PROMOTION: "Khuyến mãi",
  CHATBOT: "Chatbot",
  RECOMMENDATION: "Gợi ý sản phẩm",
  VISUAL_SEARCH: "Tìm bằng ảnh"
} as const;

export type PriorityChannel = keyof typeof priorityChannels;
export type PrioritySelection = { productId: string; name: string; channels: PriorityChannel[] };
export type PriorityConfiguration = { revision: number; selections: PrioritySelection[] };
export type PriorityCandidate = {
  productId: string;
  name: string;
  available: number;
  oldestReceivedAt: string | null;
};
export type PriorityCandidatePage = { items: PriorityCandidate[]; hasMore: boolean };
