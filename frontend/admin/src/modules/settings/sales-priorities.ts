export const priorityChannels = {
  PROMOTION: "Khuyến mãi",
  CHATBOT: "Chatbot",
  RECOMMENDATION: "Gợi ý sản phẩm",
  VISUAL_SEARCH: "Tìm bằng ảnh"
} as const;

export const MAX_PRIORITY_SELECTIONS = 60;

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
export type PrioritySearch = { keyword: string; page: number; from?: string; through?: string };
