"""Retrieval and answer evaluation.

Questions come from two sources, kept apart in every table:
- generated: templates over the documents' stored `facts` (contract lines, contract terms, carrier terms), with
  the gold chunk found by its literal content; a "product only" variant leaves out the supplier code;
- hand-written: paraphrased policy questions and out-of-scope questions in configs/rag_eval_questions.yaml,
  written without looking at retrieval results.
The embedder is fitted on document chunks only, never on these questions.
"""

from __future__ import annotations

import hashlib
import random
import re
import time

import pandas as pd
import yaml
from sqlalchemy import Engine, text

from backend.app.rag.corpus import ROOT
from backend.app.rag.retrieve import search

EVAL_ROLE = "admin"                      # retrieval quality is measured on the whole library


def _chunks(engine: Engine) -> pd.DataFrame:
    with engine.connect() as c:
        return pd.read_sql(text("SELECT chunk_id, doc_id, section, content FROM rag.chunks"), c)


def _docs(engine: Engine) -> pd.DataFrame:
    with engine.connect() as c:
        return pd.read_sql(text("SELECT doc_id, doc_type, facts FROM rag.documents ORDER BY doc_id"), c)


def generated_questions(engine: Engine, cfg: dict) -> pd.DataFrame:
    rng = random.Random(cfg["seed"])
    n = cfg["evaluation"]["questions_per_type"]
    ch, docs = _chunks(engine), _docs(engine)

    def gold_by(doc_id, needle=None, section_prefix=None):
        m = ch["doc_id"] == doc_id
        if needle:
            m &= ch["content"].str.contains(needle, regex=False)
        if section_prefix:
            m &= ch["section"].str.startswith(section_prefix)
        return sorted(ch.loc[m, "chunk_id"].tolist())

    rows = []
    contracts = docs[docs["doc_type"] == "supplier_contract"]
    lines = [(r.doc_id, r.facts["supplier_code"], ln) for r in contracts.itertuples() for ln in r.facts["lines"]]
    fields = [("moq", "What is the minimum order quantity for {p} from supplier {s}?", "moq"),
              ("lead_time", "What lead time has supplier {s} contracted for {p}?", "lead_time_days"),
              ("price", "What unit price does supplier {s} charge for {p}?", "unit_price"),
              ("capacity", "How many units of {p} per month can {s} supply?", "capacity_per_month")]
    for name, tpl, key in fields:
        for doc_id, s, ln in rng.sample(lines, n):
            rows.append(dict(source="generated", qtype=f"contract_line_{name}", doc_id=doc_id,
                             question=tpl.format(p=ln["product"], s=s), expected=str(ln[key]),
                             gold=gold_by(doc_id, ln["contract_ref"] + " |")))
    by_product: dict = {}
    for doc_id, _s, ln in lines:
        by_product.setdefault((ln["product_id"], ln["product"]), []).append((doc_id, ln["contract_ref"]))
    for (_pid, p), refs in rng.sample(sorted(by_product.items()), n):
        gold = sorted(g for d, ref in refs for g in gold_by(d, ref + " |"))
        rows.append(dict(source="generated", qtype="product_only", doc_id=",".join(sorted({d for d, _ in refs})),
                         question=f"Which suppliers have contracts for {p}?", expected="",
                         gold=gold))
    terms = [("late_penalty", "What is the late delivery penalty in the agreement with supplier {s}?",
              "late_penalty_pct_per_day", "4."),
             ("capacity_notice", "How much notice must supplier {s} give before reducing capacity?",
              "capacity_change_notice_days", "6."),
             ("payment", "What are the payment terms with supplier {s}?", "payment_terms_days", "7."),
             ("returns", "Within how many days can defective units from {s} be returned?", "return_window_days", "5."),
             ("termination", "How much notice is needed to terminate the contract with {s}?",
              "termination_notice_days", "8.")]
    for name, tpl, key, sec in terms:
        for r in contracts.sample(n=min(n, len(contracts)), random_state=rng.randint(0, 10**6)).itertuples():
            rows.append(dict(source="generated", qtype=f"contract_term_{name}", doc_id=r.doc_id,
                             question=tpl.format(s=r.facts["supplier_code"]), expected=str(r.facts[key]),
                             gold=gold_by(r.doc_id, section_prefix=sec)))
    carriers = docs[docs["doc_type"] == "carrier_agreement"]
    for r in carriers.itertuples():
        f = r.facts
        rows.append(dict(source="generated", qtype="carrier_claims", doc_id=r.doc_id,
                         question=f"How long do we have to file a claim with {f['carrier_name']}?",
                         expected=str(f["claims_window_days"]), gold=gold_by(r.doc_id, section_prefix="3.")))
        rows.append(dict(source="generated", qtype="carrier_on_time", doc_id=r.doc_id,
                         question=f"What on-time target does {f['carrier_code']} commit to?",
                         expected=str(f["on_time_target_pct"]), gold=gold_by(r.doc_id, section_prefix="2.")))
    return pd.DataFrame(rows)


def handwritten_questions(engine: Engine) -> pd.DataFrame:
    spec = yaml.safe_load((ROOT / "configs" / "rag_eval_questions.yaml").read_text(encoding="utf-8"))
    ch = _chunks(engine)
    rows = []
    for q in spec["questions"]:
        if q.get("out_of_scope"):
            rows.append(dict(source="handwritten", qtype="out_of_scope", doc_id="", question=q["q"],
                             expected="", gold=[]))
            continue
        m = (ch["doc_id"] == q["doc"]) & ch["section"].str.startswith(q["section"])
        rows.append(dict(source="handwritten", qtype="policy", doc_id=q["doc"], question=q["q"],
                         expected=str(q.get("expected", "")), gold=sorted(ch.loc[m, "chunk_id"].tolist())))
    return pd.DataFrame(rows)


def assign_split(q: pd.DataFrame) -> pd.DataFrame:
    """Half the questions (by a hash of their text) are 'dev', used to choose the retrieval mode; the other
    half are 'test' and are only reported."""
    q = q.copy()
    q["split"] = ["dev" if int(hashlib.sha1(x.encode(), usedforsecurity=False).hexdigest(), 16) % 2 == 0 else "test" for x in q["question"]]
    return q


def all_questions(engine: Engine, cfg: dict) -> pd.DataFrame:
    return assign_split(pd.concat([generated_questions(engine, cfg), handwritten_questions(engine)],
                                  ignore_index=True))


def retrieval(engine: Engine, cfg: dict, emb, questions: pd.DataFrame) -> pd.DataFrame:
    """Per question and mode: rank of the first gold chunk, hit@k, and whether the right document came first."""
    ks = cfg["evaluation"]["k_values"]
    out = []
    for mode in ("lexical", "dense", "hybrid"):
        for q in questions[questions["gold"].map(len) > 0].itertuples():
            hits = search(engine, q.question, EVAL_ROLE, cfg, emb, mode=mode, k=max(ks))
            ids = [h.chunk_id for h in hits]
            rank = next((i + 1 for i, c in enumerate(ids) if c in set(q.gold)), None)
            docs = set(q.doc_id.split(","))
            out.append(dict(mode=mode, split=q.split, source=q.source, qtype=q.qtype, question=q.question, first_gold_rank=rank,
                            rr=1 / rank if rank else 0.0, top1_doc_ok=bool(hits) and hits[0].doc_id in docs,
                            **{f"hit@{k}": bool(rank and rank <= k) for k in ks}))
    return pd.DataFrame(out)


def summarize(r: pd.DataFrame, cfg: dict, by: list[str]) -> pd.DataFrame:
    ks = cfg["evaluation"]["k_values"]
    agg = {f"hit@{k}": "mean" for k in ks} | {"rr": "mean", "top1_doc_ok": "mean", "question": "count"}
    s = r.groupby(by).agg(agg).rename(columns={"rr": "mrr", "question": "n"}).reset_index()
    return s.round(3)


def answers(engine: Engine, cfg: dict, emb, questions: pd.DataFrame, n: int, pause_s: float) -> pd.DataFrame:
    """Ask the LLM a sample of questions (needs GROQ_API_KEY). Paced to stay inside the tokens-per-minute limit.

    A generated question counts as correct when its expected value appears in the answer; an out-of-scope
    question counts as correct when the system declines (no_evidence).
    """
    from backend.app.rag.answer import ask, numbers
    from backend.app.rag.llm import GroqClient
    client = GroqClient(cfg)
    if not client.available:
        return pd.DataFrame()
    pool = pd.concat([questions[questions["qtype"] == "out_of_scope"],
                      questions[questions["qtype"] != "out_of_scope"].sample(
                          n=min(n, int((questions["qtype"] != "out_of_scope").sum())), random_state=cfg["seed"])])
    rows = []
    for q in pool.itertuples():
        a = ask(engine, q.question, EVAL_ROLE, cfg, emb, client=client, log=False)
        if q.qtype == "out_of_scope":
            ok = a.status == "no_evidence"
        elif q.expected:
            ok = a.status in ("answered", "extractive") and (
                {re.sub(r'\.0$', '', q.expected)} <= numbers(a.answer) or q.expected.lower() in a.answer.lower())
        else:
            ok = a.status == "answered"
        rows.append(dict(source=q.source, qtype=q.qtype, question=q.question, expected=q.expected, status=a.status,
                         correct=ok, model=a.model, cited=len(a.citations), latency_ms=a.latency_ms,
                         flags="; ".join(a.flags), answer=a.answer))
        time.sleep(pause_s)
    return pd.DataFrame(rows)
