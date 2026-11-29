import createMDX from "@next/mdx";

// A static site (GitHub Pages / Cloudflare Pages): `next build` writes plain files to out/.
const withMDX = createMDX({});

export default withMDX({
  output: "export",
  pageExtensions: ["ts", "tsx", "mdx"],
  images: { unoptimized: true },
  trailingSlash: true,
});
