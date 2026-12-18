"use client";

import Image from "next/image";
import { Camera, ImagePlus, LoaderCircle, Search, SwitchCamera, X } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { ApiError } from "@/lib/api";
import { getAccessTokenSubject, onSessionChange } from "@/lib/session";
import { mapProductListItem } from "@/modules/product/mappers";
import { ProductCard } from "@/modules/product/components/ProductCard";
import type { VisualSearchResult } from "@/modules/product/types";
import { getVisualSearchStatus, REGION_LABELS, searchProductsByImage, type VisualSearchRegion, type VisualSearchRegionOption } from "@/modules/visual-search/api";

const MAX_FILE_BYTES = 5 * 1024 * 1024;
const MAX_RESULTS = 4;
const INITIAL_ZOOM = 1.35;
const ACCEPTED_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);

type ImageSize = { width: number; height: number };
type CropHandle = "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w";
type CropOperation = CropHandle | "move";
type CropDrag = {
  pointerId: number;
  operation: CropOperation;
  startX: number;
  startY: number;
  width: number;
  height: number;
  region: VisualSearchRegion;
};

const CROP_HANDLES: { direction: CropHandle; position: string; cursor: string }[] = [
  { direction: "nw", position: "left-0 top-0 -translate-x-1/2 -translate-y-1/2", cursor: "cursor-nwse-resize" },
  { direction: "n", position: "left-1/2 top-0 -translate-x-1/2 -translate-y-1/2", cursor: "cursor-ns-resize" },
  { direction: "ne", position: "right-0 top-0 translate-x-1/2 -translate-y-1/2", cursor: "cursor-nesw-resize" },
  { direction: "e", position: "right-0 top-1/2 translate-x-1/2 -translate-y-1/2", cursor: "cursor-ew-resize" },
  { direction: "se", position: "right-0 bottom-0 translate-x-1/2 translate-y-1/2", cursor: "cursor-nwse-resize" },
  { direction: "s", position: "left-1/2 bottom-0 -translate-x-1/2 translate-y-1/2", cursor: "cursor-ns-resize" },
  { direction: "sw", position: "left-0 bottom-0 -translate-x-1/2 translate-y-1/2", cursor: "cursor-nesw-resize" },
  { direction: "w", position: "left-0 top-1/2 -translate-x-1/2 -translate-y-1/2", cursor: "cursor-ew-resize" },
];

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value));
}

function initialCrop({ width, height }: ImageSize): VisualSearchRegion {
  const size = Math.min(width, height) / INITIAL_ZOOM;
  const halfWidth = size / width / 2;
  const halfHeight = size / height / 2;
  return [0.5 - halfWidth, 0.5 - halfHeight, 0.5 + halfWidth, 0.5 + halfHeight];
}

function transformCrop(
  [left, top, right, bottom]: VisualSearchRegion,
  operation: CropOperation,
  dx: number,
  dy: number,
  minimumWidth: number,
  minimumHeight: number,
): VisualSearchRegion {
  if (operation === "move") {
    const horizontal = clamp(dx, -left, 1 - right);
    const vertical = clamp(dy, -top, 1 - bottom);
    return [left + horizontal, top + vertical, right + horizontal, bottom + vertical];
  }
  const minWidth = Math.min(minimumWidth, right - left);
  const minHeight = Math.min(minimumHeight, bottom - top);
  return [
    operation.includes("w") ? clamp(left + dx, 0, right - minWidth) : left,
    operation.includes("n") ? clamp(top + dy, 0, bottom - minHeight) : top,
    operation.includes("e") ? clamp(right + dx, left + minWidth, 1) : right,
    operation.includes("s") ? clamp(bottom + dy, top + minHeight, 1) : bottom,
  ];
}

async function prepareImage(source: string, region: VisualSearchRegion, fullFrame: boolean): Promise<Blob> {
  const image = document.createElement("img");
  image.src = source;
  await image.decode();
  // A compact query image keeps upload and multimodal embedding latency low.
  const canvas = document.createElement("canvas");
  const [left, top, right, bottom] = fullFrame ? [0, 0, 1, 1] : region;
  const sourceWidth = (right - left) * image.naturalWidth;
  const sourceHeight = (bottom - top) * image.naturalHeight;
  const scale = fullFrame
    ? Math.min(1, 1024 / Math.max(sourceWidth, sourceHeight))
    : 768 / Math.max(sourceWidth, sourceHeight);
  canvas.width = Math.max(1, Math.round(sourceWidth * scale));
  canvas.height = Math.max(1, Math.round(sourceHeight * scale));
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Trình duyệt không hỗ trợ xử lý ảnh.");

  context.drawImage(image, left * image.naturalWidth, top * image.naturalHeight,
    sourceWidth, sourceHeight, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) =>
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("Không thể tạo ảnh tìm kiếm."))), "image/jpeg", 0.82),
  );
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return "Bạn đã tìm kiếm quá nhanh. Vui lòng thử lại sau ít phút.";
    if (error.status === 413 || error.status === 422) return "Ảnh không hợp lệ hoặc vượt quá giới hạn cho phép.";
    if (error.status >= 500) return "Dịch vụ tìm kiếm ảnh đang tạm gián đoạn. Vui lòng thử lại sau.";
  }
  return error instanceof Error ? error.message : "Không thể tìm kiếm bằng ảnh.";
}

export function VisualSearchDialog({ trigger }: { trigger?: (open: () => void) => ReactNode } = {}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const cameraInputRef = useRef<HTMLInputElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const requestRef = useRef<AbortController | null>(null);
  const dragRef = useRef<CropDrag | null>(null);
  const [availability, setAvailability] = useState<"checking" | "available" | "unavailable">("checking");
  const [autoRegion, setAutoRegion] = useState(false);
  const [open, setOpen] = useState(false);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [cameraStream, setCameraStream] = useState<MediaStream>();
  const [facingMode, setFacingMode] = useState<"user" | "environment">("environment");
  const [source, setSource] = useState<string>();
  const [loadedImage, setLoadedImage] = useState<(ImageSize & { source: string })>();
  const [automatic, setAutomatic] = useState(true);
  const [manualRegion, setManualRegion] = useState<VisualSearchRegion>();
  const [results, setResults] = useState<VisualSearchResult[]>([]);
  const [detectedRegion, setDetectedRegion] = useState<VisualSearchRegion>();
  const [regionOptions, setRegionOptions] = useState<VisualSearchRegionOption[]>([]);
  const [selectedKind, setSelectedKind] = useState<VisualSearchRegionOption["kind"]>();
  const [hasSearched, setHasSearched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const useAutomaticRegion = autoRegion && automatic;
  const imageSize = loadedImage?.source === source ? loadedImage : undefined;
  const crop = imageSize && (manualRegion ?? initialCrop(imageSize));
  const selectedOption = regionOptions.find((option) => option.kind === selectedKind);
  const activeRegion = selectedOption?.box ?? detectedRegion;
  const visibleResults = selectedOption?.products ?? results;
  const visibleRegion = useAutomaticRegion ? activeRegion : crop;
  const canEditCrop = !!crop && !hasSearched && !useAutomaticRegion && !busy;

  useEffect(() => () => {
    if (source) URL.revokeObjectURL(source);
    streamRef.current?.getTracks().forEach((track) => track.stop());
    requestRef.current?.abort();
  }, [source]);
  useEffect(() => {
    let controller: AbortController;
    let subject = getAccessTokenSubject();
    const refresh = () => {
      controller?.abort();
      const request = new AbortController();
      controller = request;
      setAvailability("checking");
      void getVisualSearchStatus(request.signal)
        .then((status) => {
          if (!request.signal.aborted) {
            setAutoRegion(status.autoRegion === true);
            setAvailability(status.enabled && status.available ? "available" : "unavailable");
          }
        })
        .catch(() => {
          if (!request.signal.aborted) setAvailability("unavailable");
        });
    };
    refresh();
    const unsubscribe = onSessionChange(() => {
      const currentSubject = getAccessTokenSubject();
      if (currentSubject === subject) return;
      subject = currentSubject;
      requestRef.current?.abort();
      requestRef.current = null;
      dragRef.current = null;
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      setOpen(false);
      setSource(undefined);
      setBusy(false);
      setCameraOpen(false);
      setCameraStream(undefined);
      refresh();
    });
    return () => {
      controller.abort();
      unsubscribe();
    };
  }, []);
  useEffect(() => {
    if (videoRef.current && cameraStream) videoRef.current.srcObject = cameraStream;
  }, [cameraOpen, cameraStream]);
  useEffect(() => {
    if (!open) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    const returnFocus = previousFocus ?? openerRef.current;
    const focusable = () => Array.from(dialogRef.current?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ) ?? []);
    requestAnimationFrame(() => focusable()[0]?.focus());
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        requestRef.current?.abort();
        requestRef.current = null;
        dragRef.current = null;
        setBusy(false);
        streamRef.current?.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        setCameraStream(undefined);
        setCameraOpen(false);
        setOpen(false);
      }
      if (event.key !== "Tab") return;
      const items = focusable();
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => { document.removeEventListener("keydown", onKeyDown); returnFocus?.focus(); };
  }, [open]);

  function chooseFile(file?: File) {
    if (!file) return;
    if (!ACCEPTED_TYPES.has(file.type)) return setError("Chỉ hỗ trợ ảnh JPG, PNG hoặc WebP.");
    if (file.size > MAX_FILE_BYTES) return setError("Ảnh phải có dung lượng không quá 5 MB.");
    cancelSearch();
    dragRef.current = null;
    if (source) URL.revokeObjectURL(source);
    setSource(URL.createObjectURL(file));
    setLoadedImage(undefined);
    setAutomatic(true);
    setDetectedRegion(undefined);
    setResults([]);
    setHasSearched(false);
    setManualRegion(undefined);
  }

  function stopCamera() {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setCameraStream(undefined);
    setCameraOpen(false);
  }

  function closeDialog() {
    requestRef.current?.abort();
    requestRef.current = null;
    dragRef.current = null;
    setBusy(false);
    stopCamera();
    setOpen(false);
  }

  function cancelSearch() {
    requestRef.current?.abort();
    requestRef.current = null;
    setBusy(false);
    setError(undefined);
  }

  async function startCamera(mode: "user" | "environment" = facingMode) {
    setError(undefined);
    if (!navigator.mediaDevices?.getUserMedia) {
      // getUserMedia is unavailable on insecure LAN origins (http://<ip>).
      // A capture-enabled file input still opens the native camera on phones
      // and provides a usable file-picker fallback on desktop browsers.
      cameraInputRef.current?.click();
      return;
    }
    stopCamera();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: mode }, width: { ideal: 1280 }, height: { ideal: 720 } },
      });
      streamRef.current = stream;
      setFacingMode(mode);
      setCameraStream(stream);
      setCameraOpen(true);
    } catch (cause) {
      const denied = cause instanceof DOMException && (cause.name === "NotAllowedError" || cause.name === "SecurityError");
      setError(denied
        ? "Bạn chưa cấp quyền camera. Hãy cho phép Camera trong thanh địa chỉ rồi thử lại."
        : "Không mở được camera. Hãy kiểm tra camera có đang được ứng dụng khác sử dụng không.");
    }
  }

  async function capturePhoto() {
    const video = videoRef.current;
    if (!video || video.videoWidth === 0 || video.videoHeight === 0) {
      setError("Camera chưa sẵn sàng. Vui lòng đợi một chút rồi chụp lại.");
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const context = canvas.getContext("2d");
    if (!context) return setError("Trình duyệt không thể chụp ảnh từ camera.");
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
    if (!blob) return setError("Không thể tạo ảnh chụp từ camera.");
    stopCamera();
    chooseFile(new File([blob], `camera-${Date.now()}.jpg`, { type: "image/jpeg" }));
  }

  async function submit() {
    if (!source || !imageSize || !crop) return;
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setBusy(true);
    setDetectedRegion(undefined);
    setHasSearched(false);
    setError(undefined);
    try {
      const image = await prepareImage(source, crop, useAutomaticRegion);
      if (controller.signal.aborted) return;
      const { products, region, regionOptions } = await searchProductsByImage(image, MAX_RESULTS, controller.signal, useAutomaticRegion);
      if (controller.signal.aborted) return;
      // Spring owns the final ranking (including the in-stock-first rule).
      setDetectedRegion(region);
      setRegionOptions(regionOptions);
      setSelectedKind(undefined);
      setResults(products.slice(0, MAX_RESULTS));
      setHasSearched(true);
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorMessage(cause));
    } finally {
      if (requestRef.current === controller) {
        requestRef.current = null;
        setBusy(false);
      }
    }
  }

  function reset() {
    cancelSearch();
    dragRef.current = null;
    if (source) URL.revokeObjectURL(source);
    setSource(undefined);
    setLoadedImage(undefined);
    setManualRegion(undefined);
    setDetectedRegion(undefined);
    setRegionOptions([]);
    setSelectedKind(undefined);
    setResults([]);
    setHasSearched(false);
    setError(undefined);
  }

  function openDialog() {
    reset();
    setOpen(true);
  }

  function moveCrop(event: PointerEvent<HTMLDivElement>) {
    if (!crop || !canEditCrop) return;
    if (event.type === "pointerdown") {
      if (event.button !== 0 || dragRef.current) return;
      const bounds = event.currentTarget.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      const x = (event.clientX - bounds.left) / bounds.width;
      const y = (event.clientY - bounds.top) / bounds.height;
      const handle = (event.target as HTMLElement).closest<HTMLElement>("[data-crop-handle]")?.dataset.cropHandle as CropHandle | undefined;
      const inside = x >= crop[0] && x <= crop[2] && y >= crop[1] && y <= crop[3];
      const startingRegion = handle || inside ? crop : transformCrop(crop, "move",
        x - (crop[0] + crop[2]) / 2, y - (crop[1] + crop[3]) / 2, 0, 0);
      dragRef.current = {
        pointerId: event.pointerId,
        operation: handle ?? "move",
        startX: event.clientX,
        startY: event.clientY,
        width: bounds.width,
        height: bounds.height,
        region: startingRegion,
      };
      event.currentTarget.setPointerCapture(event.pointerId);
      setManualRegion(startingRegion);
      return;
    }
    const drag = dragRef.current;
    if (drag?.pointerId !== event.pointerId) return;
    setManualRegion(transformCrop(drag.region, drag.operation,
      (event.clientX - drag.startX) / drag.width, (event.clientY - drag.startY) / drag.height,
      24 / drag.width, 24 / drag.height));
  }

  function stopMovingCrop(event: PointerEvent<HTMLDivElement>) {
    if (dragRef.current?.pointerId === event.pointerId) dragRef.current = null;
  }

  function handleCropKeys(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (!crop || !canEditCrop) return;
    const directions: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const direction = directions[event.key];
    const bounds = event.currentTarget.parentElement?.getBoundingClientRect();
    if (!direction || !bounds?.width || !bounds.height) return;
    event.preventDefault();
    setManualRegion(transformCrop(crop, event.shiftKey ? "se" : "move",
      direction[0] * 0.01, direction[1] * 0.01, 24 / bounds.width, 24 / bounds.height));
  }

  function adjustRegion() {
    if (useAutomaticRegion && activeRegion) setManualRegion(activeRegion);
    setAutomatic(false);
    setRegionOptions([]);
    setSelectedKind(undefined);
    setHasSearched(false);
  }

  if (availability !== "available") return null;

  return (
    <>
      {trigger ? (
        trigger(openDialog)
      ) : (
        <button ref={openerRef} type="button" onClick={openDialog} className="flex size-8 shrink-0 items-center justify-center rounded-md text-ivy-dark hover:bg-[#f3f3f3]" aria-label="Tìm sản phẩm bằng hình ảnh">
          <Camera className="size-[18px]" />
        </button>
      )}
      {open ? (
        <div className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-black/45 px-3 py-6 md:py-12" role="dialog" aria-modal="true" aria-labelledby="visual-search-title" onMouseDown={(event) => { if (event.target === event.currentTarget) closeDialog(); }}>
          <section ref={dialogRef} aria-busy={busy} className="w-full max-w-6xl rounded-2xl bg-white p-5 shadow-2xl md:p-8">
            <header className="mb-6 flex items-start justify-between gap-4">
              <div>
                <h2 id="visual-search-title" className="text-xl font-semibold text-ivy-dark">Tìm kiếm bằng hình ảnh</h2>
                <p className="mt-1 text-sm font-medium text-ivy-text" aria-live="polite">
                  {cameraOpen || !source
                    ? "Bước 1/3 · Chọn hoặc chụp ảnh"
                    : hasSearched
                      ? "Bước 3/3 · Kết quả tìm kiếm"
                      : busy && useAutomaticRegion
                        ? "Bước 2/3 · Đang xác định vùng sản phẩm…"
                        : "Bước 2/3 · Khoanh vùng sản phẩm"}
                </p>
              </div>
              <button type="button" onClick={closeDialog} className="rounded-full p-2 hover:bg-[#f3f3f3]" aria-label="Đóng"><X className="size-5" /></button>
            </header>

            {cameraOpen ? (
              <div className="mx-auto max-w-3xl">
                <div className="relative aspect-video overflow-hidden rounded-xl bg-black">
                  <video ref={videoRef} autoPlay playsInline muted className={`h-full w-full object-cover ${facingMode === "user" ? "-scale-x-100" : ""}`} />
                </div>
                <div className="mt-4 flex flex-wrap justify-center gap-3">
                  <button type="button" onClick={capturePhoto} className="flex h-11 items-center gap-2 rounded-tl-xl rounded-br-xl bg-ivy-dark px-6 text-sm font-semibold text-white"><Camera className="size-4" />Chụp ảnh</button>
                  <button type="button" onClick={() => startCamera(facingMode === "user" ? "environment" : "user")} className="flex h-11 items-center gap-2 border border-ivy-hairline px-5 text-sm text-ivy-text hover:bg-[#fafafa]"><SwitchCamera className="size-4" />Đổi camera</button>
                  <button type="button" onClick={stopCamera} className="h-11 border border-ivy-hairline px-5 text-sm text-ivy-text hover:bg-[#fafafa]">Hủy</button>
                </div>
              </div>
            ) : !source ? (
              <div className="grid gap-4 sm:grid-cols-2">
                <button type="button" onClick={() => inputRef.current?.click()} className="flex min-h-72 flex-col items-center justify-center rounded-xl border-2 border-dashed border-ivy-hairline bg-[#fafafa] px-6 text-center hover:border-ivy-text-muted">
                  <ImagePlus className="mb-4 size-10 text-ivy-text-muted" />
                  <span className="font-medium text-ivy-dark">Chọn ảnh sản phẩm</span>
                  <span className="mt-2 text-sm text-ivy-text-muted">JPG, PNG hoặc WebP · tối đa 5 MB</span>
                </button>
                <button type="button" onClick={() => startCamera()} className="flex min-h-72 flex-col items-center justify-center rounded-xl border-2 border-dashed border-ivy-hairline bg-[#fafafa] px-6 text-center hover:border-ivy-text-muted">
                  <Camera className="mb-4 size-10 text-ivy-text-muted" />
                  <span className="font-medium text-ivy-dark">Mở camera</span>
                  <span className="mt-2 text-sm text-ivy-text-muted">Chụp trực tiếp bằng camera laptop hoặc điện thoại</span>
                </button>
              </div>
            ) : (
              <div className={`grid gap-7 ${hasSearched ? "md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]" : "md:grid-cols-[minmax(0,1fr)_300px]"}`}>
                <figure className="flex min-w-0 flex-col items-center justify-center gap-3 self-start rounded-xl bg-[#f3f3f3] p-2">
                  <div
                    className={`relative w-full select-none overflow-hidden rounded-lg ${canEditCrop ? "cursor-crosshair touch-none active:cursor-grabbing" : ""}`}
                    style={{
                      aspectRatio: imageSize ? imageSize.width / imageSize.height : 1,
                      maxWidth: imageSize ? Math.min(560, (hasSearched ? 320 : 560) * imageSize.width / imageSize.height) : 560,
                    }}
                    onPointerDown={moveCrop}
                    onPointerMove={moveCrop}
                    onPointerUp={stopMovingCrop}
                    onPointerCancel={stopMovingCrop}
                    onLostPointerCapture={stopMovingCrop}
                  >
                    <Image
                      key={source}
                      src={source}
                      alt="Ảnh xem trước để tìm kiếm"
                      fill
                      unoptimized
                      draggable={false}
                      className="pointer-events-none object-contain"
                      onLoad={({ currentTarget }) => setLoadedImage({
                        source,
                        width: currentTarget.naturalWidth,
                        height: currentTarget.naturalHeight,
                      })}
                      onError={() => setError("Không thể mở ảnh này. Hãy chọn ảnh khác.")}
                    />
                    {busy && useAutomaticRegion && (
                      <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden bg-black/25">
                        <div className="absolute inset-x-0 top-0 h-1/2 border-b-2 border-white bg-linear-to-t from-white/35 to-transparent motion-safe:animate-[visual-search-scan_1.25s_ease-in-out_infinite_alternate]" />
                      </div>
                    )}
                    {visibleRegion && (
                      <div
                        key={useAutomaticRegion ? "automatic" : "manual"}
                        data-crop-region="true"
                        className={`absolute border-2 border-white shadow-[0_0_0_999px_rgba(0,0,0,.60),inset_0_0_0_1px_rgba(0,0,0,.55)] ${canEditCrop ? "cursor-move active:cursor-grabbing touch-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white" : "pointer-events-none motion-safe:animate-in motion-safe:fade-in motion-safe:duration-300"}`}
                        style={{
                          left: `${visibleRegion[0] * 100}%`,
                          top: `${visibleRegion[1] * 100}%`,
                          width: `${(visibleRegion[2] - visibleRegion[0]) * 100}%`,
                          height: `${(visibleRegion[3] - visibleRegion[1]) * 100}%`,
                        }}
                        aria-hidden={!canEditCrop || undefined}
                        role={canEditCrop ? "group" : undefined}
                        aria-label={canEditCrop ? "Khung khoanh vùng, dùng phím mũi tên để di chuyển hoặc Shift và phím mũi tên để đổi kích thước" : undefined}
                        tabIndex={canEditCrop ? 0 : undefined}
                        onKeyDown={handleCropKeys}
                      >
                        {canEditCrop && CROP_HANDLES.map(({ direction, position, cursor }) => (
                          <span key={direction} data-crop-handle={direction} aria-hidden="true"
                            className={`absolute z-10 flex size-6 items-center justify-center ${position} ${cursor}`}>
                            <span className={`pointer-events-none block rounded-sm border border-ivy-dark/60 bg-white ${direction.length === 2 ? "size-2.5" : direction === "n" || direction === "s" ? "h-1.5 w-3" : "h-3 w-1.5"}`} />
                          </span>
                        ))}
                      </div>
                    )}
                    {hasSearched && useAutomaticRegion && regionOptions.map((option, index) => {
                      const [left, top, right, bottom] = option.box;
                      const selected = selectedKind === option.kind;
                      const nearby = regionOptions.slice(0, index).filter(({ box }) =>
                        Math.abs(box[0] - left) < 0.12 && Math.abs(box[1] - top) < 0.08).length;
                      return (
                        <div key={option.kind} className="pointer-events-none absolute border border-dashed border-white/80"
                          style={{ left: `${left * 100}%`, top: `${top * 100}%`, width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%` }}>
                          <button type="button" aria-label={`Chọn vùng ${REGION_LABELS[option.kind]}`} aria-pressed={selected}
                            onClick={() => setSelectedKind(option.kind)}
                            className={`pointer-events-auto absolute top-0.5 flex size-7 items-center justify-center rounded-full border border-white text-xs font-semibold focus-visible:outline-2 focus-visible:outline-white ${selected ? "bg-ivy-dark text-white" : "bg-white text-ivy-dark"}`}
                            style={{ left: 2 + nearby * 29 }}>
                            {index + 1}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                  {hasSearched && <figcaption className="px-2 pb-1 text-center text-sm font-medium text-ivy-text">
                    {useAutomaticRegion ? selectedOption ? `Vùng gợi ý · ${REGION_LABELS[selectedOption.kind]}` : detectedRegion ? "Vùng sản phẩm hệ thống đã chọn" : "Chưa xác định được vùng riêng. Đã tìm bằng toàn ảnh." : "Vùng bạn đã chọn để tìm"}
                  </figcaption>}
                </figure>
                {!hasSearched ? <div className="flex flex-col justify-center gap-5">
                  {autoRegion && (
                    <label className="flex items-center gap-2 text-sm text-ivy-text">
                      <input type="checkbox" checked={useAutomaticRegion} onChange={(e) => setAutomatic(e.target.checked)} disabled={busy} className="size-4 accent-[#221f20]" />
                      Tự động chọn vùng sản phẩm
                    </label>
                  )}
                  <p className="rounded-lg bg-[#f3f3f3] px-3 py-2.5 text-sm text-ivy-text">
                    {useAutomaticRegion
                      ? "Bấm tìm để hệ thống quét ảnh và khoanh vùng sản phẩm."
                      : <><span className="font-semibold text-ivy-dark">Chỉ phần sáng trong khung được dùng để tìm.</span> Kéo bên trong khung để di chuyển, kéo các góc hoặc cạnh để chỉnh kích thước.</>}
                  </p>
                  <button type="button" onClick={submit} disabled={busy || !imageSize} className="flex h-11 items-center justify-center gap-2 rounded-tl-xl rounded-br-xl bg-ivy-dark px-5 text-sm font-semibold text-white disabled:opacity-60">{busy ? <LoaderCircle className="size-4 animate-spin" /> : <Search className="size-4" />}{busy ? useAutomaticRegion ? "Đang quét ảnh…" : "Đang tìm kiếm..." : error ? "Thử lại" : useAutomaticRegion ? "Quét và tìm sản phẩm" : "Tìm trong vùng đã chọn"}</button>
                  {busy ? <button type="button" onClick={cancelSearch} className="h-10 border border-ivy-hairline px-5 text-sm text-ivy-text hover:bg-[#fafafa]">Hủy tìm kiếm</button> : null}
                  <button type="button" onClick={() => startCamera()} disabled={busy} className="flex h-10 items-center justify-center gap-2 border border-ivy-hairline text-sm text-ivy-text hover:bg-[#fafafa] disabled:opacity-60"><Camera className="size-4" />Chụp lại bằng camera</button>
                  <button type="button" onClick={() => inputRef.current?.click()} disabled={busy} className="h-10 border border-ivy-hairline text-sm text-ivy-text hover:bg-[#fafafa]">Chọn ảnh khác</button>
                </div> : <div className="min-w-0">
                <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
                  <p className="text-sm text-ivy-text" aria-live="polite">Tìm thấy <strong>{visibleResults.length}</strong> sản phẩm tương tự</p>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" onClick={adjustRegion} className="border border-ivy-hairline px-4 py-2 text-sm hover:bg-[#fafafa]">Chỉnh vùng tìm kiếm</button>
                    <button type="button" onClick={submit} disabled={busy} className="border border-ivy-hairline px-4 py-2 text-sm hover:bg-[#fafafa] disabled:opacity-60">Thử lại ảnh này</button>
                    <button type="button" onClick={reset} disabled={busy} className="border border-ivy-hairline px-4 py-2 text-sm hover:bg-[#fafafa] disabled:opacity-60">Tìm bằng ảnh khác</button>
                  </div>
                </div>
                {regionOptions.length > 0 && (
                  <div aria-label="Tìm theo vùng" role="group" className="mb-5 flex flex-wrap gap-2">
                    <button type="button" aria-pressed={!selectedKind} onClick={() => setSelectedKind(undefined)} className="rounded-full border border-ivy-hairline px-3 py-1.5 text-sm aria-pressed:bg-ivy-dark aria-pressed:text-white">Nổi bật</button>
                    {regionOptions.map((option, index) => (
                      <button key={option.kind} type="button" aria-pressed={selectedKind === option.kind} onClick={() => setSelectedKind(option.kind)}
                        className="rounded-full border border-ivy-hairline px-3 py-1.5 text-sm aria-pressed:bg-ivy-dark aria-pressed:text-white">
                        {index + 1}. {REGION_LABELS[option.kind]}
                      </button>
                    ))}
                  </div>
                )}
                {visibleResults.length > 0 ? (
                  <div className="grid grid-cols-2 gap-x-5 gap-y-10">
                    {visibleResults.map((result) => {
                      const product = mapProductListItem({ ...result.product, thumbnail: result.matchedImageUrl || result.product.thumbnail });
                      return (
                        <div
                          key={result.product.id}
                          onClickCapture={(event) => {
                            if ((event.target as HTMLElement).closest("a")) closeDialog();
                          }}
                        >
                          <div className="mb-2 text-xs text-ivy-text-muted">Tương đồng {Math.round(result.similarity * 100)}%</div>
                          <ProductCard product={product} />
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="rounded-xl bg-[#fafafa] px-6 py-16 text-center text-sm text-ivy-text-muted">
                    {selectedKind === "uniforms" ? "Chưa tìm thấy sản phẩm bán theo bộ phù hợp với vùng này." : "Không tìm thấy sản phẩm tương tự. Hãy thử ảnh rõ hơn hoặc chỉnh khung sát vào sản phẩm."}
                  </div>
                )}
                </div>}
              </div>
            )}
            {error ? <div role="alert" className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700"><span>{error}</span>{imageSize && !busy ? <button type="button" onClick={submit} className="border border-red-200 bg-white px-3 py-1.5 font-medium hover:bg-red-100">Thử lại</button> : null}</div> : null}
            <input ref={inputRef} type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(event) => { chooseFile(event.target.files?.[0]); event.target.value = ""; }} />
            <input ref={cameraInputRef} type="file" accept="image/*" capture="environment" className="sr-only" onChange={(event) => { chooseFile(event.target.files?.[0]); event.target.value = ""; }} />
          </section>
        </div>
      ) : null}
    </>
  );
}
