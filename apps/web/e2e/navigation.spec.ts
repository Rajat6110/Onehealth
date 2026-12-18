import { expect, test } from "@playwright/test";
import { login } from "./helpers";

test("landing page explains the product and links to sign in", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: /sign in/i }).first()).toBeVisible();
});

test("protected pages redirect to login when signed out", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login/);
});

test("wrong password shows an error", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("analyst@sentinel.demo");
  await page.getByLabel("Password").fill("not-the-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
});

test("every main page loads from the sidebar", async ({ page }) => {
  await login(page);
  const nav = page.getByRole("navigation", { name: "Main" });
  for (const [label, path] of [
    ["Surveillance explorer", "/surveillance"], ["Signals", "/signals"], ["Alerts", "/alerts"], ["Investigations", "/investigations"],
    ["Agent operations", "/agents"], ["Sampling planner", "/sampling"], ["Reports", "/reports"], ["Data observatory", "/data-sources"],
    ["Research lab", "/research"], ["Settings", "/settings"], ["Dashboard", "/dashboard"],
  ] as const) {
    await nav.getByRole("link", { name: label }).click();
    await expect(page).toHaveURL(new RegExp(path));
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  }
});

test("unknown routes show a not-found page", async ({ page }) => {
  await page.goto("/this-page-does-not-exist");
  await expect(page.getByText("Page not found.")).toBeVisible();
});
