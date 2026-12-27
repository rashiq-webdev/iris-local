import { Children, isValidElement, type ReactNode } from "react";
import { H2 } from "../../mdx-components";
import OpenLinked from "./OpenLinked";

type Part = { children?: ReactNode };

/** Folds a page of questions: each heading opens its answer. Plain <details>, so it works without JavaScript and with Find. */
export default function Questions({ children }: Part) {
  const items: { question: ReactNode; answer: ReactNode[] }[] = [];
  for (const part of Children.toArray(children)) {
    if (isValidElement<Part>(part) && part.type === H2) items.push({ question: <H2>{part.props.children}</H2>, answer: [] });
    else items.at(-1)?.answer.push(part);
  }
  return (
    <div className="questions">
      <OpenLinked />
      {items.map(({ question, answer }, index) => (
        <details key={index} open={index === 0}>
          <summary>{question}</summary>
          <div>{answer}</div>
        </details>
      ))}
    </div>
  );
}
