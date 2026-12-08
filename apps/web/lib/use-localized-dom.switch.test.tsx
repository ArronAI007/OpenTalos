// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, test } from "vitest";

import { useLocalizedDom, type Language } from "@/lib/use-localized-dom";

function Demo({ language }: { language: Language }) {
  useLocalizedDom(null, language);
  return <p>界面语言</p>;
}

function Harness() {
  const [language, setLanguage] = useState<Language>("zh");
  return (
    <div>
      <button onClick={() => setLanguage(language === "zh" ? "en" : "zh")}>switch</button>
      <Demo language={language} />
    </div>
  );
}

describe("language switching", () => {
  test("restores Chinese after English", async () => {
    const { getByText } = render(<Harness />);
    expect(screen.getByText("界面语言")).toBeTruthy();
    getByText("switch").click();
    await new Promise((r) => setTimeout(r, 50));
    getByText("switch").click();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.getByText("界面语言")).toBeTruthy();
  });
});
