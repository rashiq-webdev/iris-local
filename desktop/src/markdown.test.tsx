import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { inline } from "./markdown";

const html = (text: string) => renderToStaticMarkup(<p>{inline(text)}</p>);

describe("reply formatting", () => {
  it("renders bold, italic and code", () => {
    expect(html("You have **374 GB free** on `C:` and *that's fine*")).toBe(
      "<p>You have <strong>374 GB free</strong> on <code>C:</code> and <em>that&#x27;s fine</em></p>",
    );
  });

  it("never turns reply text into markup", () => {
    expect(html('<img src=x onerror="alert(1)"> **<b>hi</b>**')).toBe(
      "<p>&lt;img src=x onerror=&quot;alert(1)&quot;&gt; <strong>&lt;b&gt;hi&lt;/b&gt;</strong></p>",
    );
  });

  it("leaves lone asterisks alone", () => {
    expect(html("2 * 3 = 6")).toBe("<p>2 * 3 = 6</p>");
  });
});
