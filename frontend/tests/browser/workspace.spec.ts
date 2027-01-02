import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
const url = process.env.TEST_URL || "http://127.0.0.1:4187";
test("performance, accessibility, mobile navigation and themes", async ({
  page,
}) => {
  await page.addInitScript({
    content:
      readFileSync("node_modules/web-vitals/dist/web-vitals.iife.js", "utf8") +
      "\n" +
      `window.metrics={CLS:0};for(const n of ['LCP','CLS','INP'])webVitals['on'+n](m=>window.metrics[n]=m.value,{reportAllChanges:true})`,
  });
  await page.goto(url);
  await page.getByText("Browse files").waitFor();
  await page.waitForTimeout(650);
  const sample = page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        let frames = 0;
        let start = 0;
        function step(t: number) {
          if (!frames) start = t;
          if (++frames === 61) resolve(60000 / (t - start));
          else requestAnimationFrame(step);
        }
        requestAnimationFrame(step);
      }),
  );
  await page.getByText("Paste text").click();
  await page.getByLabel("Document text").fill("Example");
  await page.keyboard.press("Control+k");
  await page.getByLabel("Search tools").waitFor();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(600);
  console.log("Desktop", await page.evaluate("metrics"), await sample);
  await page.getByText("Upload file").click();
  const issues: string[] = [];
  for (const [width, theme] of [
    [1280, "Light"],
    [375, "Dark"],
    [768, "System"],
  ] as const) {
    await page.setViewportSize({ width, height: 850 });
    await page.getByLabel("Theme").selectOption(theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBe(width);
    await page.waitForTimeout(300);
    for (const v of (await new AxeBuilder({ page }).analyze()).violations)
      issues.push(
        theme + " " + v.id + " " + v.nodes.map((n) => n.target).join(","),
      );
  }
  await page.getByLabel("Toggle navigation").click();
  await page.locator("nav").getByText("Case Research").click();
  await expect(page.getByLabel("Describe your case")).toBeVisible();
  expect(issues).toEqual([]);
});
test("signed in workflows on an isolated mock server", async ({
  page,
  context,
}) => {
  test.setTimeout(180000);
  page.setDefaultTimeout(10000);
  const errors: string[] = [];
  page.on("pageerror", (e) => {
    console.log(e.message);
    errors.push(e.message);
  });
  page.on("response", (r) => {
    if (r.url().includes("/api/")) console.log(r.url(), r.status());
  });
  await page.goto(url);
  await expect(page.getByText("Mock LLM")).toBeAttached();
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  const nav = (s: string) => page.locator("nav").getByText(s).click();
  await page.locator(".account").click();
  await btn("Create account").click();
  const email = crypto.randomUUID() + "@example.org",
    password = crypto.randomUUID() + "Ab1!";
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("combobox", { name: "Role" }).selectOption("admin");
  await btn("Create account").click();
  await page.locator("nav").getByText("Security Admin").waitFor();
  const text =
    "This contract agreement between the parties shall govern termination, indemnification, liability, damages, confidentiality and breach. The tenant shall pay monthly rent to the landlord. " +
    crypto.randomUUID();
  await page
    .locator("input[type=file]")
    .setInputFiles({
      name: "lease.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(text),
    });
  const analysis = page.waitForResponse((r) =>
    r.url().endsWith("/workspace/document"),
  );
  await btn("Analyze document").click();
  await btn("Q&A").waitFor({ timeout: 90000 });
  const report = page.waitForEvent("download");
  await btn("PDF").click();
  const pdf = await (await report).path();
  await btn("Clauses").click();
  await btn("Plain English · first 15").click();
  await expect(btn("Plain English · first 15")).toBeEnabled({ timeout: 60000 });
  await btn("Q&A").click();
  await page
    .getByLabel("Question", { exact: true })
    .fill("What are my obligations?");
  await btn("Ask question").click();
  await page.locator("article").waitFor();
  await btn("Clear document").click();
  await page
    .locator("input[type=file]")
    .setInputFiles({
      name: "report.pdf",
      mimeType: "application/pdf",
      buffer: readFileSync(pdf),
    });
  await page.locator("canvas").waitFor();
  await nav("Case Research");
  await btn("Robbery & assault").click();
  await btn("Research case").click();
  await page.getByText(/Applicable sections/).waitFor();
  await nav("Compare Contracts");
  await page.getByLabel("Original", { exact: true }).fill(text);
  await page.getByLabel("Revision").fill(text.replace("monthly", "annual"));
  await btn("Compare versions").click();
  await page.getByText(/new high-risk/).waitFor();
  await page.route("**/api/v1/documents", (r) => r.abort(), { times: 1 });
  await nav("My Documents");
  await page.getByText(/Unable to load/).click();
  await page.getByText("lease.txt").waitFor();
  const download = page.waitForEvent("download");
  await btn("Download").click();
  expect((await download).suggestedFilename()).toBe("lease.txt");
  await nav("Security Admin");
  await page.getByText(/records ·/).waitFor();
  await page.getByLabel("Search records").waitFor();
  await page.locator(".account").click();
  await btn("Sign out").click();
  await page.getByRole("button", { name: /Sign in/ }).waitFor();
  expect(errors).toEqual([]);
  if (process.env.STREAMLIT_URL) {
    const old = await context.newPage();
    await old.goto(process.env.STREAMLIT_URL);
    await old.getByRole("textbox", { name: "Email", exact: true }).fill(email);
    await old.locator("input[type=password]:visible").fill(password);
    await old.getByRole("button", { name: "Sign In", exact: true }).click();
    await old.getByPlaceholder(/Paste your contract/).fill(text);
    await old.getByRole("button", { name: /Analyze Document/ }).click();
    const result = await (await analysis).json();
    await expect(old.getByText("Chunks Indexed", { exact: true })).toBeVisible({
      timeout: 60000,
    });
    await expect(old.locator("body")).toContainText(
      Math.trunc(result.legal_confidence * 100) + "%",
    );
    await expect(old.locator("body")).toContainText(result.legal_explanation);
    await expect(page.locator(".account")).toBeVisible();
  }
});
