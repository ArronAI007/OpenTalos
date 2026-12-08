"use client";

import { PageSkeleton } from "@/components/ui/PageSkeleton";
import { shouldShowStartupAnimation } from "@/lib/desktop-preferences";
import { readCachedSettings } from "@/lib/settings-cache";

export default function Loading() {
  const settings = readCachedSettings();
  if (!shouldShowStartupAnimation(settings ?? undefined)) {
    return null;
  }
  return <PageSkeleton />;
}
