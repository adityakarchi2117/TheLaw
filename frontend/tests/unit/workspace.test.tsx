// @vitest-environment jsdom
import { expect, it, vi } from "vitest";
import { render, fireEvent } from "@testing-library/react";
import { Rich } from "../../src/components/shared/Report";
import { Button } from "../../src/components/ui/button";
import { validate } from "../../src/utils/files";
import { api } from "../../src/services/api";
it("checks extension, empty content and size", () => {
  expect(validate(new File(["a"], "a.exe"), 4)).toBeTruthy();
  expect(validate(new File([], "a.txt"), 4)).toBeTruthy();
  expect(validate(new File(["abc"], "a.pdf"), 2)).toBeTruthy();
  expect(validate(new File(["abc"], "a.DOCX"), 3)).toBeUndefined();
});
it("blocks remote images, html and dangerous URLs", () => {
  const { container } = render(
    <Rich
      text={
        "[link](javascript:alert) ![x](https://example.org) <script>bad()</script> [safe](https://example.org)"
      }
    />,
  );
  expect(container.querySelector("script,img")).toBeNull();
  expect(container.querySelectorAll("a")).toHaveLength(1);
  expect(container.querySelector("a")?.rel).toContain("noreferrer");
});
it("blocks disabled clicks", () => {
  const click = vi.fn();
  const { getByRole } = render(
    <Button disabled onClick={click}>
      OK
    </Button>,
  );
  fireEvent.click(getByRole("button"));
  expect(click).not.toHaveBeenCalled();
});
it("handles network failure", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(Error()));
  try {
    await expect(api("workspace")).rejects.toThrow(/reach/);
  } finally {
    vi.unstubAllGlobals();
  }
});
