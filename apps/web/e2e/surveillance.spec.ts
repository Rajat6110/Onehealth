import { expect, test } from "@playwright/test";
import { login } from "./helpers";

test.beforeEach(async ({ page }) => login(page));

test("dashboard shows the map with layer controls and simulated-data labelling", async ({ page }) => {
  await expect(page.getByRole("heading", { name: "Surveillance overview" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Surveillance map" })).toBeVisible();
  const firstLayer = page.getByRole("checkbox").first();
  await expect(firstLayer).toBeChecked();
  await firstLayer.uncheck();
  await expect(firstLayer).not.toBeChecked();
  await expect(page.getByText(/Hollow: simulated/)).toBeVisible();
});

test("global filters persist across pages and reloads", async ({ page }) => {
  await page.getByLabel("Date range").selectOption("12w");
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Signals" }).click();
  await expect(page.getByLabel("Date range")).toHaveValue("12w");
  await page.reload();
  await expect(page.getByLabel("Date range")).toHaveValue("12w");
});

test("observation details show provenance", async ({ page }) => {
  await page.goto("/surveillance");
  await page.locator('a[href^="/surveillance/"]').first().click();
  await expect(page).toHaveURL(/\/surveillance\/[0-9a-f-]+/);
  await expect(page.getByRole("main").getByText("SIMULATED", { exact: true }).first()).toBeVisible();
});
