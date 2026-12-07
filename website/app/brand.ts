import brand from "../brand.json";

/** The one place the website reads its names, tagline and repository link from (website/brand.json). */
export const BRAND = brand;
export const REPO = brand.repo;
export const RELEASES = `${brand.repo}/releases`;
