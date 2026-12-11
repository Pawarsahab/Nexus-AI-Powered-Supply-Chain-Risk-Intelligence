import { execFileSync } from "node:child_process";
import path from "node:path";
import { python } from "../playwright.config";

const script = path.resolve(__dirname, "../../scripts/e2e_users.py");
const run = (...a: string[]) => JSON.parse(execFileSync(python, [script, ...a], { encoding: "utf-8" })) as Record<string, unknown>;

/** Makes temporary users for the run; their passwords exist only in this process. Removes them at the end. */
export default function setup() {
  const made = run("create") as { tag: string; users: unknown };
  process.env.E2E_USERS = JSON.stringify(made.users);
  return () => {
    console.log("temporary users removed:", run("delete", made.tag).deleted);
  };
}
