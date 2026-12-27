import type { Metadata } from "next";
import Link from "next/link";
import { DOCS } from "../components/nav";

export const metadata: Metadata = {
  title: "Documentation: install and set up Iris",
  description: "Step-by-step guides to install Iris on Windows, Ubuntu Linux and Android, pair your phone with your PC, and choose a local AI model.",
};

export default function Docs() {
  return (
    <>
      <h1>Documentation</h1>
      <div className="not-prose mt-6 grid gap-4 sm:grid-cols-2">
        {DOCS.map((doc) => (
          <Link key={doc.href} href={doc.href} className="card card-link block no-underline">
            <h2 className="m-0! text-lg! font-semibold text-text">{doc.title}</h2>
            <p className="mt-1! text-muted!">{doc.text}</p>
          </Link>
        ))}
      </div>
    </>
  );
}
