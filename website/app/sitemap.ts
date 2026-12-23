import type { MetadataRoute } from "next";
import { BRAND } from "./brand";

export const dynamic = "force-static";

/** Every public page. scripts/check-seo.mjs fails the build when a page is missing here. */
const PAGES = [
  "/", "/download/", "/features/", "/ai-hub/", "/hardware/", "/faq/", "/help/", "/privacy/", "/security/", "/changelog/",
  "/docs/", "/docs/windows/", "/docs/linux/", "/docs/android/", "/docs/ai-hub/", "/docs/privacy-mode/", "/docs/building/", "/docs/upgrade/",
];

export default function sitemap(): MetadataRoute.Sitemap {
  return PAGES.map((page) => ({ url: BRAND.siteUrl + page }));
}
