import { describe, expect, test } from "vitest";

import { buildDocx, crc32 } from "./docx";

function entryNames(zip: Uint8Array): string[] {
  const view = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
  const names: string[] = [];
  // 从 EOCD 之前读取 central directory entries 的简化解析（测试用）。
  let offset = 0;
  while (offset + 30 <= zip.length && view.getUint32(offset, true) === 0x02014b50) {
    const nameLength = view.getUint16(offset + 28, true);
    names.push(new TextDecoder().decode(zip.slice(offset + 46, offset + 46 + nameLength)));
    const extra = view.getUint16(offset + 30, true);
    const comment = view.getUint16(offset + 32, true);
    offset += 46 + nameLength + extra + comment;
  }
  return names;
}

function centralDirectoryOffset(zip: Uint8Array): number {
  const view = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
  const eocdOffset = zip.length - 22;
  expect(view.getUint32(eocdOffset, true)).toBe(0x06054b50);
  return view.getUint32(eocdOffset + 16, true);
}

describe("buildDocx", () => {
  test("creates a stored zip docx with content types, rels and document xml", () => {
    const bytes = buildDocx("周报", "# 标题\n- 事项一\n\n普通段落 & <tag>");
    expect(Array.from(bytes.slice(0, 4))).toEqual([0x50, 0x4b, 0x03, 0x04]);
    const raw = new TextDecoder().decode(bytes);
    expect(raw).toContain("[Content_Types].xml");
    expect(raw).toContain("word/document.xml");
    expect(raw).toContain("普通段落 &amp; &lt;tag&gt;");
    expect(raw).toContain("• 事项一");
    expect(crc32(new TextEncoder().encode("abc"))).toBe(0x352441c2);
  });

  test("places central directory entries for all docx parts", () => {
    const bytes = buildDocx("T", "hello");
    const cd = centralDirectoryOffset(bytes);
    expect(entryNames(bytes.slice(cd))).toEqual([
      "[Content_Types].xml",
      "_rels/.rels",
      "word/document.xml",
    ]);
  });
});
