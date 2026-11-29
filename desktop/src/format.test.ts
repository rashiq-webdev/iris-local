import { expect, it } from "vitest";
import { formatFileSize } from "./format";

it.each([
  [0, "0 B"],
  [1023, "1023 B"],
  [1024, "1.0 KB"],
  [1536, "1.5 KB"],
  [1048576, "1.0 MB"],
  [1073741824, "1.0 GB"],
])("formats %i bytes as %s", (bytes, expected) => {
  expect(formatFileSize(bytes)).toBe(expected);
});
