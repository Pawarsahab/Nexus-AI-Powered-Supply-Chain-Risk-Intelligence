import { expect, test } from "@playwright/test";
import { login, settled, user } from "./helpers";

test("login, protected pages and logout", async ({ page, context }) => {
  await page.goto("/alerts?alert=1");
  await expect(page).toHaveURL(/\/login\?next=%2Falerts/);
  await page.getByLabel("Email").fill(user("analyst").email);
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toBeVisible();
  await page.getByLabel("Password").fill(user("analyst").password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL(/\/alerts\?alert=1/);

  const cookies = (await context.cookies()).filter((c) => c.name.startsWith("nexus_"));
  expect(cookies.map((c) => [c.name, c.httpOnly, c.sameSite]).sort()).toEqual([["nexus_at", true, "Strict"], ["nexus_rt", true, "Strict"]]);
  expect(await page.evaluate(() => document.cookie + JSON.stringify(localStorage))).not.toMatch(/nexus_at|nexus_rt|eyJ/);
  expect((await page.request.post("/api/nexus/auth/refresh", { data: {} })).status()).toBe(404);

  await expect(page.getByRole("dialog")).toBeVisible(); // the address opens an alert; closing it before it is open does nothing
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/suppliers");
  await expect(page).toHaveURL(/\/login\?next=/);
});

test("an expired access token is renewed without the user noticing", async ({ page, context }) => {
  await login(page, "analyst");
  await context.clearCookies({ name: "nexus_at" });
  await page.goto("/suppliers");
  await settled(page);
  await expect(page.getByRole("cell", { name: "S-115 Golf, fictional" })).toBeVisible();
  expect((await context.cookies()).some((c) => c.name === "nexus_at")).toBe(true);
});

test("filters change the numbers and follow the user to other pages", async ({ page }) => {
  await login(page, "analyst");
  const total = page.getByTestId("kpi-total_shipments");
  await expect(total).toContainText("65,752");
  await page.getByLabel("Market").selectOption("Europe");
  await expect(total).not.toContainText("65,752");
  await page.getByRole("link", { name: "Shipments", exact: true }).click();
  await expect(page).toHaveURL(/shipments\?market=Europe/);
  await page.getByRole("link", { name: "Inventory", exact: true }).click();
  await expect(page.getByText("Kept from another page but not used here: market.")).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(page).toHaveURL(/inventory$/);
});

test("a KPI explains itself, a chart has a table, and a table exports CSV", async ({ page }) => {
  await login(page, "analyst");
  await page.getByTestId("kpi-otd_pct").click();
  await expect(page.getByRole("dialog")).toContainText("How it is worked out");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Show the numbers: On-time delivery" }).click();
  await expect(page.getByRole("table", { name: "On-time delivery" }).getByRole("row")).toHaveCount(38);
  await page.goto("/suppliers");
  await settled(page);
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export CSV" }).click()]);
  expect(file.suggestedFilename()).toMatch(/suppliers.*\.csv/);
});

test("compare suppliers and find alternatives", async ({ page }) => {
  await login(page, "procurement_manager");
  await page.goto("/suppliers");
  await page.getByRole("checkbox", { name: "Compare S-115" }).check();
  await page.getByRole("checkbox", { name: "Compare S-128" }).check();
  await page.getByRole("button", { name: "Compare (2)" }).click();
  await expect(page.getByRole("columnheader", { name: /S-128/ })).toBeVisible();
  await page.getByRole("button", { name: "Alternatives" }).click();
  await page.getByRole("combobox", { name: "Product", exact: true }).last().selectOption("1361");
  await expect(page.getByText(/single source/)).toBeVisible();
});

test("the network shows a place's lanes and simulates its loss", async ({ page }) => {
  await login(page, "logistics_manager");
  await page.goto("/network");
  await settled(page);
  await page.getByTestId("network").getByText("DC-RTM").click();
  await expect(page.getByRole("heading", { name: "DC-RTM" })).toBeVisible();
  await page.getByRole("button", { name: "Simulate its failure" }).click();
  await expect(page.getByText("33.3%")).toBeVisible();
  await page.getByRole("button", { name: "Routes between places" }).click();
  await page.getByLabel(/^From/).selectOption({ label: "S-115 (India)" });
  await page.getByLabel(/^To/).selectOption({ label: "Western Europe" });
  await expect(page.getByText(/days, best/)).toBeVisible();
});

test("a stored scenario is reused and can be sent to someone else for approval", async ({ page, browser }) => {
  await login(page, "procurement_manager");
  await page.goto("/scenarios");
  await settled(page);
  await page.getByLabel("Start from").selectOption({ label: "Demand +20%" });
  await page.getByRole("button", { name: "Run scenario" }).click();
  await expect(page.getByText("Won back by replanning")).toBeVisible({ timeout: 120_000 });
  await page.getByLabel("Note for the approver").fill("browser test");
  await page.getByRole("button", { name: "Send for approval" }).click();
  await page.getByRole("link", { name: "Open the request" }).click();
  await expect(page.getByText("You made this request, so someone else has to decide it.")).toBeVisible();
  const url = page.url();
  const other = await (await browser.newContext()).newPage();
  await login(other, "logistics_manager");
  await other.goto(url);
  await other.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(other.getByRole("dialog").getByText("Rejected")).toBeVisible();
});

test("the analyst answers with evidence, and works without the language model", async ({ page }) => {
  await login(page, "analyst");
  await page.goto("/analyst");
  await page.getByLabel("Use the language model").uncheck();
  await page.getByRole("textbox").fill("Which products may run out of stock soon? (browser test)");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible({ timeout: 60_000 });
  await page.locator("summary").first().click();
  await expect(page.locator("details table").first()).toBeVisible();
  await page.getByRole("button", { name: "Executive report" }).click();
  await page.getByRole("button", { name: "Build the report" }).click();
  await expect(page.getByRole("button", { name: "Download Markdown" })).toBeVisible({ timeout: 60_000 });
  const [pdf] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download PDF" }).click()]);
  expect(pdf.suggestedFilename()).toBe("nexus_executive_risk_report.pdf");
});

test("read-only users are not offered actions, and the API refuses them anyway", async ({ page }) => {
  await login(page, "analyst");
  await page.goto("/optimization");
  await settled(page);
  for (const box of await page.getByRole("checkbox").all()) await expect(box).toBeDisabled();
  await page.goto("/settings?tab=users");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("button", { name: "Users" })).toHaveCount(0);
  const status = await page.evaluate(async () => (await fetch("/api/nexus/users")).status);
  expect(status).toBe(403);
  await page.goto("/alerts");
  await page.getByRole("row").nth(1).click();
  await expect(page.getByText("Your role can read this alert but not act on it.")).toBeVisible();
});

test("an admin changes and resets a threshold", async ({ page }) => {
  await login(page, "admin");
  await page.goto("/settings?tab=thresholds");
  const box = page.getByRole("spinbutton", { name: "Min risk increase" });
  await expect(box).toHaveValue("10");
  await box.fill("12");
  await page.getByRole("button", { name: "Save Min risk increase" }).click();
  await page.getByRole("button", { name: "Reset Min risk increase to 10" }).click();
  await expect(box).toHaveValue("10");
});

test("a page says so when the API is down, and recovers", async ({ page }) => {
  await login(page, "analyst");
  await page.route("**/api/nexus/suppliers?**", (r) => r.fulfill({ status: 502, json: { error: { code: "api_unreachable", message: "The NEXUS API did not answer." } } }));
  await page.goto("/suppliers");
  await expect(page.getByText("The NEXUS API did not answer.")).toBeVisible();
  await page.unroute("**/api/nexus/suppliers?**");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("cell", { name: "S-115 Golf, fictional" })).toBeVisible();
});

test("an answer shows its progress while it is being worked out", async ({ page }) => {
  await login(page, "analyst");
  await page.goto("/analyst");
  const step = (o: object) => JSON.stringify({ event: "progress", elapsed_ms: 1, lookups_done: 0, lookups_planned: 1, ...o });
  let finish = () => {};
  const held = new Promise<void>((r) => { finish = r; });
  await page.route("**/api/nexus/agents/ask/stream", async (r) => {
    await held;
    await r.fulfill({ contentType: "application/x-ndjson", body: `${step({ step: "orchestrator", tools: ["supplier_risk"] })}\n${JSON.stringify({ event: "error", request_id: "e2e-request", error: { code: "internal_error", message: "The question could not be answered." } })}\n` });
  });
  await page.getByRole("textbox").fill("Which suppliers are riskiest?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("status", { name: "Progress" })).toContainText("Reading the question");
  finish();
  await expect(page.getByText("The question could not be answered.")).toBeVisible();
  await expect(page.getByText("Request e2e-request")).toBeVisible();
});

test("monitoring shows model health, a forecast warning, and is kept from other roles", async ({ page }) => {
  await login(page, "admin");
  await page.goto("/models");
  await expect(page.getByRole("heading", { name: "Delay model month by month" })).toBeVisible();
  await page.getByRole("button", { name: "Demand forecast" }).click();
  await expect(page.getByRole("heading", { name: "Forecast error after October 2017" })).toBeVisible();
  for (const path of ["/forecasting", "/inventory", "/optimization"]) {
    await page.goto(path);
    await expect(page.getByText("Do not rely on the demand forecast for decisions.")).toBeVisible();
  }
  await page.goto("/monitoring");
  await expect(page.getByRole("heading", { name: "Questions to the analyst" })).toBeVisible();
  await page.getByRole("button", { name: "API", exact: true }).click();
  await expect(page.getByRole("cell", { name: "GET /monitoring/ai" })).toBeVisible();
  await page.getByRole("button", { name: "Log out" }).click();
  await page.waitForURL(/\/login/);
  await login(page, "logistics_manager");
  await expect(page.getByRole("link", { name: "Monitoring" })).toHaveCount(0);
  await page.goto("/monitoring");
  await expect(page.getByText("Monitoring is for analysts, data scientists and admins.")).toBeVisible();
});
