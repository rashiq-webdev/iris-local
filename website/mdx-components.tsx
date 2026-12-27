import type { MDXComponents } from "mdx/types";
import { Children, isValidElement, type ReactNode } from "react";
import Code from "./app/components/Code";

function words(node: ReactNode): string {
  return Children.toArray(node).map((part) =>
    typeof part === "string" || typeof part === "number" ? part : isValidElement<{ children?: ReactNode }>(part) ? words(part.props.children) : "").join("");
}
const slug = (node: ReactNode) => words(node).toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "");

/** Headings get an address (#...) from their own words, so a link can point at any part of a guide. */
export function H2({ children, id }: { children?: ReactNode; id?: string }) {
  return <h2 id={id ?? slug(children)}>{children}</h2>;
}

export function useMDXComponents(components: MDXComponents): MDXComponents {
  return {
    ...components,
    h2: H2,
    h3: ({ children }) => <h3 id={slug(children)}>{children}</h3>,
    pre: ({ children }) => <Code text={words(children).trimEnd()} />,
  };
}
