import Image from "next/image";
import screenshotData from "../data/screenshots.json";

type Screenshot = {
  file: string;
  alt: string;
  caption: string;
  platform: string;
};

const screenshots: Screenshot[] = screenshotData;

export default function Screenshots() {
  if (screenshots.length === 0) {
    return null;
  }

  return (
    <section aria-labelledby="screenshots" className="mt-10">
      <h2 id="screenshots" className="mb-4 text-2xl font-semibold">Screenshots</h2>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {screenshots.map(({ file, alt, caption, platform }) => {
          const src = `/screens/${file.split("/").map(encodeURIComponent).join("/")}`;
          return (
            <figure key={file} className="rounded-xl border border-line bg-panel">
              <a href={src} className="block rounded-t-xl">
                <Image
                  src={src}
                  alt={alt}
                  width={1280}
                  height={800}
                  loading="lazy"
                  className="aspect-[8/5] h-auto w-full rounded-t-xl bg-panel-2 object-contain"
                />
              </a>
              <figcaption className="px-4 py-3 text-sm">
                <span className="block text-xs text-muted">{platform}</span>
                {caption}
              </figcaption>
            </figure>
          );
        })}
      </div>
    </section>
  );
}
