import type { ReactNode } from "react";

export function AuthPageLayout({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <main className="page-below-header flex-1 border-b border-ivy-hairline">
      <div className="mx-auto max-w-[540px] px-4 py-10 sm:py-14">
        <div className="border border-ivy-hairline px-5 py-8 sm:px-10">
          <h1 className="text-[28px] font-semibold uppercase tracking-[0.04em] text-ivy-dark sm:text-[32px]">{title}</h1>
          <p className="mt-3 mb-7 text-[15px] leading-7 text-ivy-text">{description}</p>
          {children}
        </div>
      </div>
    </main>
  );
}
