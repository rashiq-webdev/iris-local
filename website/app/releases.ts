import data from "../data/releases.json";

export type PlatformId = "windows" | "android" | "linux";

export interface Asset {
  platform: PlatformId;
  kind: string;          // "EXE installer", "MSI", "APK", "tar.gz"
  name: string;
  url: string;           // a GitHub Release asset URL
  size_bytes: number;
  sha256: string;
  requires: string;      // "Windows 10 22H2 or 11, x64", "Android 8.0+"
  in_checksums_file?: boolean;  // the release's SHA256SUMS.txt lists this file
}

export interface Release {
  version: string;
  date: string;
  channel: string;       // "stable" | "beta" | "nightly"
  notes_url: string;
  checksums_url?: string;
  assets: Asset[];
}

export const RELEASES = (data.releases as Release[]).filter((release) => release.assets?.length);

/** A release can be for one platform only: the newest one that has a build for this platform. */
export const newest = (id: PlatformId) => RELEASES.find((release) => release.assets.some((asset) => asset.platform === id));

/** The newest build of each platform that has one, with its version. */
export const BUILDS = ([["windows", "Windows"], ["android", "Android"], ["linux", "Linux"]] as [PlatformId, string][])
  .flatMap(([id, title]) => {
    const release = newest(id);
    return release ? [{ id, title, version: release.version, date: release.date }] : [];
  });
