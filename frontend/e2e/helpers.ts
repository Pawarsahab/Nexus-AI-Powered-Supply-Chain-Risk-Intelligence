import { expect, type Page } from "@playwright/test";

export type TestRole = "admin" | "analyst" | "procurement_manager" | "logistics_manager";
export const user = (r: TestRole) => (JSON.parse(process.env.E2E_USERS ?? "{}") as Record<TestRole, { email: string; password: string }>)[r];

export async function login(page: Page, role: TestRole) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(user(role).email);
  await page.getByLabel("Password").fill(user(role).password);
  const home = page.getByRole("heading", { level: 1, name: "Overview" });
  const limited = page.getByText("Too many requests");
  // The API allows 10 logins a minute from one address. The limit stays on in tests, so wait for it.
  for (let i = 0; i < 8; i++) {
    const [answer] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith("/api/session") && r.request().method() === "POST"),
      page.getByRole("button", { name: "Log in" }).click(),
    ]);
    if (answer.status() !== 429) break;
    await expect(limited).toBeVisible();
    await page.waitForTimeout(10_000);
  }
  await expect(home).toBeVisible();
}

/** Everything on the page has loaded: no skeletons left. */
export async function settled(page: Page) {
  await page.waitForLoadState("networkidle");
  await expect(page.locator(".pulse")).toHaveCount(0, { timeout: 45_000 });
}

export const PAGES: [path: string, title: string][] = [
  ["/", "Overview"], ["/shipments", "Shipments"], ["/shipments/77204", "Shipment 77204"], ["/suppliers", "Suppliers"], ["/suppliers/15", "S-115"],
  ["/network", "Network"], ["/forecasting", "Forecasting"], ["/inventory", "Inventory"], ["/optimization", "Optimization"], ["/scenarios?scenario={scenario}", "Scenarios"],
  ["/analyst", "AI analyst"], ["/alerts", "Alerts"], ["/approvals", "Approvals"], ["/models", "Models"], ["/monitoring", "Monitoring"], ["/settings", "Settings"],
];
