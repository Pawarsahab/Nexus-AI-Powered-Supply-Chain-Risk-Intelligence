"""Ask a language model to write evaluation questions in the voice of each NEXUS role (Phase 15).

The writer sees only what a new user would know about the product: no tool names, no table names and none of
the earlier evaluation questions. Every question it returns is kept, good or bad, so the set is not chosen to
suit the agents. Expected answers are added afterwards by hand, as SQL (configs/agent_eval_independent.yaml).

    python scripts/write_eval_questions.py            # prints YAML; needs GROQ_API_KEY
    python scripts/write_eval_questions.py --names    # second round: 2 questions per role, with real names to ask about
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml

from backend.app.rag.corpus import load_yaml
from backend.app.rag.llm import GroqClient

PRODUCT = """NEXUS is an internal website of a retailer. It holds customer orders and shipments from January 2015 to
January 2018 (today is 29 January 2018), suppliers (codes like S-115), purchase orders, warehouses, carriers, stock
levels, demand forecasts, risk alerts, proposals for purchase orders and stock transfers, results of what-if
scenarios, and a library of company policies and supplier contracts. It has a chat box where staff ask questions."""
NAMES = """
Things that exist: suppliers S-101 to S-137; warehouses Shanghai (WH-SHA), Sydney (WH-SYD), Mexico City (WH-MEX), Rotterdam
(DC-RTM), Los Angeles (WH-LAX); carriers BlueWave Ocean Lines, Swift Parcel, GlobeExpress, Terra Freight; products Toys, Smart
watch, Lawn mower, Summer dresses, Fighting video games; shipments 1 to 65752; markets Europe, LATAM, Pacific Asia, USCA, Africa."""
ROLES = {
    "executive": "an executive who wants the big picture and the few things that matter",
    "logistics_manager": "a logistics manager responsible for shipments, carriers and warehouses",
    "procurement_manager": "a procurement manager responsible for suppliers, purchase orders and contracts",
    "inventory_planner": "an inventory planner responsible for stock and reordering",
    "analyst": "a supply chain analyst who looks for patterns and causes",
    "data_scientist": "a data scientist who looks after the prediction models",
    "admin": "an administrator who looks after alerts and approvals",
}
MODEL = "openai/gpt-oss-120b"       # not the model that answers the questions


def main() -> None:
    client, out = GroqClient(load_yaml("rag.yaml")), []
    names = "--names" in sys.argv
    n = 2 if names else 4
    for role, who in ROLES.items():
        c = client.chat([{"role": "system", "content": PRODUCT + (NAMES if names else "")}, {"role": "user", "content":
            f"You are {who}. Write {n} different questions you would really type into the chat box this week, in your own "
            "words, some short and some sloppy. Ask about one thing at a time. Include one that needs a specific number and one "
            'that needs a reason or a comparison. Answer with JSON: {"questions": ["...", ...]}'}],
            model=MODEL, max_tokens=1500, response_format={"type": "json_object"}, reasoning_effort="low")
        out += [{"q": q, "role": role} for q in json.loads(c.text)["questions"]]
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"# written by {MODEL}, all kept")
    print(yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=200))


if __name__ == "__main__":
    main()
