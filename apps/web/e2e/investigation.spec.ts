import { expect, test } from "@playwright/test";
import { login } from "./helpers";

test("demo investigation shows hypotheses and evidence, and a reviewer can record a decision", async ({ page }) => {
  await login(page, "reviewer@sentinel.demo");
  await page.goto("/investigations");
  await page.getByRole("link", { name: "INV-2026-0001" }).click();
  await expect(page).toHaveURL(/INV-2026-0001/);
  await expect(page.getByText(/hypothes/i).first()).toBeVisible();
  await page.getByRole("tab", { name: "Review" }).click();
  await page.getByLabel("Reviewer note").fill("Evidence supports more sampling before any conclusion.");
  await page.getByRole("button", { name: "Request further sampling" }).click();
  await expect(page.getByText(/Sampling requested/i).first()).toBeVisible();
});

test("viewer cannot see review actions", async ({ page }) => {
  await login(page, "viewer@sentinel.demo");
  await page.goto("/investigations/INV-2026-0002");
  await page.getByRole("tab", { name: "Review" }).click();
  await expect(page.getByRole("button", { name: "Approve summary" })).toHaveCount(0);
});

test("an unknown investigation shows an error state", async ({ page }) => {
  await login(page);
  await page.goto("/investigations/INV-1999-9999");
  await expect(page.getByText(/not found|could not/i).first()).toBeVisible();
});
