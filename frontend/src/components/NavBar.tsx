"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { User } from "@/lib/types";

export function BrandMark() {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <rect x="1" y="1" width="18" height="18" rx="3" stroke="#111111" strokeWidth="1.5" />
      <path d="M5.5 13.5L9.5 6.5L12.5 11L14.5 7.5" stroke="#111111" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function NavBar({
  user,
  onLogout,
}: {
  user: User;
  onLogout: () => void;
}) {
  const pathname = usePathname();
  const isConsole = pathname === "/" || pathname.startsWith("/conversations");
  const isBrands = pathname.startsWith("/brands");

  return (
    <header className="sticky top-0 z-20 border-b border-[#E5E5E5] bg-white">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-6 sm:gap-8">
          <Link
            href="/"
            className="flex shrink-0 items-center gap-2.5 text-sm font-semibold tracking-tight text-[#111111]"
          >
            <BrandMark />
            <span className="hidden sm:inline">Dellivery NDR Rescue</span>
            <span className="sm:hidden">NDR Rescue</span>
          </Link>
          <nav aria-label="Primary" className="flex h-16 items-center gap-5 text-sm">
            <Link
              href="/"
              aria-current={isConsole ? "page" : undefined}
              className={`relative flex h-full items-center font-medium transition-colors ${
                isConsole ? "text-[#111111]" : "text-[#666666] hover:text-[#111111]"
              }`}
            >
              Conversations
              {isConsole && (
                <span
                  aria-hidden="true"
                  className="absolute inset-x-0 bottom-0 h-[2px] bg-[#111111]"
                />
              )}
            </Link>
            <Link
              href="/brands"
              aria-current={isBrands ? "page" : undefined}
              className={`relative flex h-full items-center font-medium transition-colors ${
                isBrands ? "text-[#111111]" : "text-[#666666] hover:text-[#111111]"
              }`}
            >
              Brands
              {isBrands && (
                <span
                  aria-hidden="true"
                  className="absolute inset-x-0 bottom-0 h-[2px] bg-[#111111]"
                />
              )}
            </Link>
          </nav>
        </div>
        <div className="flex shrink-0 items-center gap-3 text-sm">
          <span className="hidden font-mono text-xs text-[#666666] md:inline">{user.email}</span>
          <span className="rounded border border-[#E5E5E5] bg-[#FAFAFA] px-2 py-0.5 font-mono text-[11px] font-medium uppercase text-[#111111]">
            {user.role}
          </span>
          <button
            type="button"
            onClick={onLogout}
            className="min-h-[36px] rounded-md border border-[#D4D4D4] bg-white px-3 py-1.5 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111] hover:bg-[#FAFAFA]"
          >
            Sign out
          </button>
        </div>
      </div>
    </header>
  );
}
