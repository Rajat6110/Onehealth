import { expect, test } from "@playwright/test";

test("entry intro plays on request and can be skipped", async ({ page }) => {
  await page.goto("/?intro=1");
  const intro = page.locator(".ohs-intro");
  await expect(intro).toBeVisible();
  await page.getByRole("button", { name: "Skip intro" }).click();
  await expect(intro).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});

test("entry intro never shows with reduced motion", async ({ browser }) => {
  const ctx = await browser.newContext({ reducedMotion: "reduce" });
  const page = await ctx.newPage();
  await page.goto("/?intro=1");
  await expect(page.locator(".ohs-intro")).toBeHidden();
  await ctx.close();
});
