import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { login, PAGES, settled } from "./helpers";

for (const theme of ["light", "dark"] as const) {
  test(`every page works in the ${theme} theme`, async ({ page }) => {
    test.setTimeout(400_000);
    const problems: string[] = [];
    let at = "";
    page.on("pageerror", (e) => problems.push(`${at}: ${e.message}`));
    page.on("console", (m) => m.type() === "error" && problems.push(`${at}: ${m.text()}`));
    page.on("response", (r) => r.status() >= 400 && problems.push(`${at}: ${r.status()} ${r.url()}`));
    await page.addInitScript((t) => localStorage.setItem("nexus-theme", t), theme);
    await login(page, "admin");
    // the number of a stored scenario differs between installations
    const stored = (await (await page.request.get("/api/nexus/scenarios?page_size=1")).json()) as { data: { scenario_id: number }[] };
    const scenario = stored.data[0].scenario_id;
    for (const [template, title] of PAGES) {
      const path = template.replace("{scenario}", String(scenario));
      at = path;
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toContainText(title);
      await settled(page);
      await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveCount(0);
      if (!["/settings", "/analyst"].includes(path)) await expect(page.getByTestId("origin").first()).toBeVisible();
      const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).exclude(".react-flow__attribution").analyze();
      for (const v of axe.violations) problems.push(`${at}: axe ${v.id} (${v.impact}) ${v.nodes.slice(0, 3).map((n) => `${n.target.join(" ")} :: ${n.any[0]?.message ?? ""}`).join(" | ")}`);
      if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${theme}-${title.replace(/\W+/g, "_")}.png`, fullPage: true });
    }
    expect(problems).toEqual([]);
  });
}

for (const [name, width] of [["desktop", 1280], ["tablet", 820]] as const) {
  test(`no page scrolls sideways on a ${name}`, async ({ page }) => {
    test.setTimeout(300_000);
    await page.setViewportSize({ width, height: 900 });
    await login(page, "admin");
    const wide: string[] = [];
    for (const [path, title] of PAGES) {
      await page.goto(path);
      await settled(page);
      const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (over > 0) wide.push(`${path}: ${over}px`);
      if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}-${title.replace(/\W+/g, "_")}.png` });
    }
    expect(wide).toEqual([]);
  });
}
