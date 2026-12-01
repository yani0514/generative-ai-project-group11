"""Measure local model usage with and without synthetic resident memory.

Run from the root with python labs/week06/starter/memory_experiments.py.
Use --output with a new filename to keep repeated runs separate.
"""

import argparse
import json
import platform
import tempfile
import timeit
from pathlib import Path
from statistics import median

from memory import MemoryStore
from project.models import BASE_URL, LARGE, client_for
from project.trace import repo_root, utc_now


SUBJECT = "Synthetic resident A"
QUERY = "appointment counter weekday time"
K = 3
FACTS = [
    ("counter", "The appointment counter is Juniper."),
    ("weekday", "The appointment weekday is Thursday."),
    ("time", "The appointment time is 14:35."),
    ("receipt", "The appointment includes a paper receipt."),
]
TASK = "Please prepare my appointment confirmation using the details I supplied earlier."
SYSTEM = (
    "You prepare a resident's appointment confirmation. Use only facts supplied "
    "by the resident or in the remembered facts. The required fields are counter, "
    "weekday and time. If any are missing, ask the resident for the missing details "
    "in one question. When all are known, reply with only this line, replacing the "
    "placeholders with their actual values and omitting any trailing punctuation:\n"
    "CONFIRMED | <counter> | <weekday> | <24-hour time>"
)
CLARIFICATION = "My appointment is at the Juniper counter on Thursday at 14:35."
EXPECTED = "CONFIRMED | Juniper | Thursday | 14:35"
SETTINGS = {"temperature": 0.0, "max_tokens": 128}


def ask(client, messages):
    reply = client.chat.completions.create(model=LARGE.name, messages=messages, **SETTINGS)
    if reply.usage is None:
        raise RuntimeError("The provider did not return token usage.")
    choice = reply.choices[0]
    return {
        "output": choice.message.content or "",
        "finish_reason": choice.finish_reason,
        "input_tokens": reply.usage.prompt_tokens,
        "output_tokens": reply.usage.completion_tokens,
        "total_tokens": reply.usage.total_tokens,
    }


def first_messages(facts):
    context = "\n\nRemembered facts:\n" + "\n".join(f"- {fact}" for fact in facts) if facts else ""
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": TASK + context}]


def measure_store(client, store):
    # Reload exactly what was persisted, but exclude disk I/O and model calls from the search timer.
    store = MemoryStore.load(store.path)
    times = timeit.repeat(lambda: store.search(SUBJECT, QUERY, K), number=100, repeat=5)
    row = {
        "stored_facts": len(store.facts),
        "subject_facts": sum(fact.subject == SUBJECT for fact in store.facts),
        "json_bytes": store.path.stat().st_size,
        "search_us_per_call": [duration * 1_000_000 / 100 for duration in times],
        "contexts": [],
    }
    row["median_search_us"] = median(row["search_us_per_call"])
    for k in (0, K):
        hits = store.search(SUBJECT, QUERY, k)
        expected = {text for _, text in FACTS[:k]}
        if len(hits) != k or set(hits) != expected:
            raise RuntimeError(f"Unexpected synthetic recall for k={k}: {hits!r}")
        first = ask(client, first_messages(hits))
        row["contexts"].append({"k": k, "retrieved": hits, "returned": len(hits), "first_call": first})
    off, on = row["contexts"]
    row["added_input_tokens"] = on["first_call"]["input_tokens"] - off["first_call"]["input_tokens"]
    return row


def finish_dialogue(client, context):
    # The measured 400-fact first call is turn one of this same dialogue.
    first = context["first_call"]
    calls = [first]
    clarified = False
    if first["output"].strip() != EXPECTED and "?" in first["output"]:
        messages = first_messages(context["retrieved"])
        messages.extend([{"role": "assistant", "content": first["output"]},
                         {"role": "user", "content": CLARIFICATION}])
        calls.append(ask(client, messages))
        clarified = True
    completed = calls[-1]["output"].strip() == EXPECTED
    return {
        "memory": "on" if context["k"] else "off",
        "clarification_sent": clarified,
        "calls": calls,
        "total_tokens": sum(call["total_tokens"] for call in calls),
        "turns_observed": len(calls),
        "turns_to_finish": len(calls) if completed else None,
        "completed": completed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=repo_root() / "artifacts/week06/memory_experiments.json")
    output = parser.parse_args().output
    if output.exists():
        parser.error(f"{output} already exists. Supply a new --output path for a new run.")
    evidence = {
        "source": "live local inference with synthetic data",
        "started_at_utc": utc_now(), "model": LARGE.name, "endpoint": BASE_URL,
        "python": platform.python_version(), "system": platform.platform(), "settings": SETTINGS,
        "query": QUERY, "subject": SUBJECT, "system_prompt": SYSTEM, "task": TASK,
        "scripted_clarification": CLARIFICATION, "exact_completion_after_strip": EXPECTED,
        "turn_definition": "One assistant response. Send the fixed resident clarification once if the first response asks a question.",
        "search_timing": "Five batches of 100 searches on a loaded store; microseconds per search.",
    }
    with client_for(LARGE) as client, tempfile.TemporaryDirectory() as tmp:
        store = MemoryStore(path=Path(tmp) / "memory.json")
        for kind, text in FACTS:
            store.write(SUBJECT, kind, text)
        small = measure_store(client, store)
        for i in range(198):
            store.write(SUBJECT, f"supply-{i}", f"Synthetic supply note number {i}.")
            store.write("Synthetic resident B", f"visit-{i}", f"Other appointment counter weekday time {i}.")
        large = measure_store(client, store)
        evidence["stores"] = [small, large]
        evidence["dialogues_using_large_store_first_calls"] = [
            finish_dialogue(client, context) for context in large["contexts"]
        ]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as file:
        json.dump(evidence, file, indent=2, ensure_ascii=False)
        file.write("\n")
    for row in evidence["stores"]:
        print(f"{row['stored_facts']} facts, {row['json_bytes']} bytes, "
              f"median search {row['median_search_us']:.2f} us, k={K} adds {row['added_input_tokens']} input tokens")
    for row in evidence["dialogues_using_large_store_first_calls"]:
        print(f"Memory {row['memory']}: {row['total_tokens']} tokens, "
              f"{row['turns_to_finish']} turns to finish (completed={row['completed']})")
    print(output)


if __name__ == "__main__":
    main()
