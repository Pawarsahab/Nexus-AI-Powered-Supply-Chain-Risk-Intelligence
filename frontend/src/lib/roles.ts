import type { Role } from "./types";

export const ROLE_LABEL: Record<Role, string> = {
  executive: "Executive",
  logistics_manager: "Logistics manager",
  procurement_manager: "Procurement manager",
  inventory_planner: "Inventory planner",
  analyst: "Analyst",
  data_scientist: "Data scientist",
  admin: "Admin",
};
export const ROLES = Object.keys(ROLE_LABEL) as Role[];

/** The pages each persona works in first (Phase 1, section 2). Everyone can read every page. */
export const PRIMARY: Record<Role, string[]> = {
  executive: ["/", "/analyst", "/approvals"],
  logistics_manager: ["/shipments", "/network", "/alerts"],
  procurement_manager: ["/suppliers", "/optimization", "/scenarios"],
  inventory_planner: ["/forecasting", "/inventory", "/alerts"],
  analyst: ["/analyst", "/", "/shipments"],
  data_scientist: ["/models", "/monitoring", "/forecasting"],
  admin: ["/", "/alerts", "/settings"],
};

/**
 * What to offer each role. The API decides; these lists only avoid showing a button that would be
 * refused. Sources: configs/optimization.yaml, configs/scenarios.yaml and the route declarations.
 */
export const CAN = {
  simulate: ["executive", "logistics_manager", "procurement_manager", "inventory_planner", "analyst", "admin"],
  report: ["executive", "analyst", "admin"],
  decide_purchase_order: ["procurement_manager", "admin"],
  decide_transfer: ["inventory_planner", "logistics_manager", "admin"],
  decide_route: ["logistics_manager", "admin"],
  knowledge_log: ["admin", "analyst", "data_scientist"],
  monitoring: ["admin", "analyst", "data_scientist"],
  admin: ["admin"],
} satisfies Record<string, Role[]>;

export const can = (role: Role | undefined, what: keyof typeof CAN) => !!role && (CAN[what] as Role[]).includes(role);
